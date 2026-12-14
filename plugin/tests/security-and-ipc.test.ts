import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it } from "vitest";
import { WebSocket } from "ws";
import { AuthenticatedIpcServer } from "../src/bridge/ipc-server.js";
import { ScriptSecurityEngine } from "../src/security/executor.js";
import { canonicalJson, signRegistry, verifyRegistrySeal } from "../src/security/integrity.js";
import {
	buildSanitizedEnv,
	buildSpawnSpec,
	createDefaultPolicy,
	validateAndCanonicalizePath,
	validateArgs,
	validateExtraEnv,
} from "../src/security/policy.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const fixtureBase = path.join(__dirname, ".fixtures");

const createdDirs: string[] = [];

function makeFixtureDir(name: string): string {
	fs.mkdirSync(fixtureBase, { recursive: true });
	const dir = fs.mkdtempSync(path.join(fixtureBase, `${name}-`));
	createdDirs.push(dir);
	return dir;
}

afterEach(() => {
	while (createdDirs.length > 0) {
		const dir = createdDirs.pop()!;
		fs.rmSync(dir, { recursive: true, force: true });
	}
	if (fs.existsSync(fixtureBase) && fs.readdirSync(fixtureBase).length === 0) {
		fs.rmdirSync(fixtureBase);
	}
});

describe("Security Policy & Integrity", () => {
	it("seals registry with HMAC-SHA256 and detects tampering", () => {
		const key = Buffer.from("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef", "hex");
		const data = {
			version: 1,
			scripts: {},
			slots: {},
			policy: createDefaultPolicy(),
			updatedAt: "2026-12-01T00:00:00.000Z",
		};
		const sealed = signRegistry(data, key);
		expect(verifyRegistrySeal(sealed, key)).toBe(true);

		// Canonical order invariance
		expect(canonicalJson({ b: 2, a: 1 })).toBe('{"a":1,"b":2}');

		// Tamper with a policy flag
		const tampered = structuredClone(sealed);
		tampered.policy.strictHashVerification = false;
		expect(verifyRegistrySeal(tampered, key)).toBe(false);
	});

	it("blocks relative paths, UNC paths, NTFS ADS, and untrusted Temp/Downloads directories", () => {
		const policy = createDefaultPolicy();
		expect(() => validateAndCanonicalizePath("relative\\script.ps1", policy, false)).toThrow(/Relative paths/);
		expect(() => validateAndCanonicalizePath("\\\\attacker\\share\\evil.ps1", policy, false)).toThrow(/UNC/);
		expect(() => validateAndCanonicalizePath("C:\\safe\\file.txt:evil.exe", policy, false)).toThrow(
			/alternate data streams/i,
		);
		expect(() =>
			validateAndCanonicalizePath("C:\\Users\\owner\\AppData\\Local\\Temp\\dropper.ps1", policy, false),
		).toThrow(/blocked untrusted directory/i);
		expect(() =>
			validateAndCanonicalizePath("C:\\Users\\owner\\Downloads\\payload.exe", policy, false),
		).toThrow(/blocked untrusted directory/i);
	});

	it("prevents shell metacharacter injection and dangerous env overrides", () => {
		const policy = createDefaultPolicy();
		expect(() => validateArgs(["ok", "bad\nline"], "node")).toThrow(/control characters/i);
		expect(() => validateArgs(["foo & calc.exe"], "batch")).toThrow(/metacharacters/i);
		expect(() => validateExtraEnv({ NODE_OPTIONS: "--require evil.js" })).toThrow(/forbidden/i);
		expect(() => validateExtraEnv({ PATH: "C:\\evil" })).toThrow(/forbidden/i);

		process.env.TEST_SENSITIVE_PARENT_SECRET = "do-not-leak";
		const env = buildSanitizedEnv(policy, { CUSTOM_OK: "1" });
		expect(env.TEST_SENSITIVE_PARENT_SECRET).toBeUndefined();
		expect(env.CUSTOM_OK).toBe("1");
		delete process.env.TEST_SENSITIVE_PARENT_SECRET;

		const spec = buildSpawnSpec(
			{
				id: "s1",
				name: "ps",
				runner: "powershell",
				targetPath: "C:\\Scripts\\ok.ps1",
				args: ["-Name", "Deck;calc"],
				workingDir: null,
				timeoutMs: 5000,
				requireConfirm: false,
				allowConcurrent: false,
				extraEnv: {},
				sha256: "a".repeat(64),
				approvedAt: new Date().toISOString(),
				enabled: true,
			},
			"C:\\Scripts\\ok.ps1",
			policy,
		);
		expect(spec.argv).toContain("-File");
		expect(spec.argv).not.toContain("-Command");
	});
});

describe("ScriptSecurityEngine", () => {
	it("approves, runs with sanitized env, detects file tampering via SHA-256, and enforces confirmation & timeout", async () => {
		const dir = makeFixtureDir("engine");
		const stateDir = path.join(dir, "state");
		const scriptPath = path.join(dir, "echo.mjs");
		fs.writeFileSync(
			scriptPath,
			`console.log(JSON.stringify({ argv: process.argv.slice(2), secret: process.env.PARENT_SECRET ?? null }));`,
			"utf8",
		);

		const engine = new ScriptSecurityEngine(stateDir);
		await engine.init();
		await engine.updatePolicy({ debounceMs: 0 });

		const approved = await engine.approveScript({
			name: "Node Echo",
			runner: "node",
			targetPath: scriptPath,
			args: ["hello", "world"],
		});

		process.env.PARENT_SECRET = "top-secret-value";
		const res = await engine.executeScript(approved.id, { triggerSource: "gui-test" });
		delete process.env.PARENT_SECRET;

		expect(res.ok).toBe(true);
		expect(res.exitCode).toBe(0);
		const parsedOut = JSON.parse(res.stdout.trim());
		expect(parsedOut.argv).toEqual(["hello", "world"]);
		expect(parsedOut.secret).toBeNull();

		// Modify script on disk by 1 byte -> SHA-256 mismatch must BLOCK execution
		fs.appendFileSync(scriptPath, "\n// modified externally\n");
		const blocked = await engine.executeScript(approved.id, { triggerSource: "streamdeck-hardware" });
		expect(blocked.ok).toBe(false);
		expect(blocked.status).toBe("blocked");
		expect(blocked.error).toMatch(/SHA-256 mismatch/i);

		// Re-trust and test two-press hardware confirmation
		const retrusted = await engine.retrustScript(approved.id);
		await engine.approveScript({
			...retrusted,
			requireConfirm: true,
		});
		const firstPress = await engine.executeScript(approved.id, { triggerSource: "streamdeck-hardware" });
		expect(firstPress.status).toBe("confirm_required");
		const secondPress = await engine.executeScript(approved.id, { triggerSource: "streamdeck-hardware" });
		expect(secondPress.ok).toBe(true);

		// Tamper with registry.json HMAC -> lockdown mode
		const rawReg = JSON.parse(fs.readFileSync(engine.registryPath, "utf8"));
		rawReg.policy.strictHashVerification = false;
		fs.writeFileSync(engine.registryPath, JSON.stringify(rawReg));

		const lockedEngine = new ScriptSecurityEngine(stateDir);
		await lockedEngine.init();
		expect(lockedEngine.getIntegrityError()).toMatch(/HMAC/i);
		const lockedRun = await lockedEngine.executeScript(approved.id, { triggerSource: "streamdeck-hardware" });
		expect(lockedRun.ok).toBe(false);
		expect(lockedRun.status).toBe("blocked");
	});

	it("enforces execution timeout and button debounce protection", async () => {
		const dir = makeFixtureDir("limits");
		const stateDir = path.join(dir, "state");
		const slowScript = path.join(dir, "slow.mjs");
		fs.writeFileSync(slowScript, `setTimeout(() => console.log("done"), 5000);`, "utf8");

		const engine = new ScriptSecurityEngine(stateDir);
		await engine.init();
		await engine.updatePolicy({ debounceMs: 500 });

		const approved = await engine.approveScript({
			name: "Slow Script",
			runner: "node",
			targetPath: slowScript,
			timeoutMs: 600,
		});

		const p1 = engine.executeScript(approved.id, { triggerSource: "streamdeck-hardware" });
		const p2 = await engine.executeScript(approved.id, { triggerSource: "streamdeck-hardware" });
		expect(p2.ok).toBe(false);
		expect(p2.status).toBe("concurrency_rejected");

		const res1 = await p1;
		expect(res1.ok).toBe(false);
		expect(res1.timedOut).toBe(true);
	});
});

describe("AuthenticatedIpcServer", () => {
	it("rejects browser Origin headers and missing Bearer tokens, and accepts authenticated RPC", async () => {
		const dir = makeFixtureDir("ipc");
		const stateDir = path.join(dir, "state");
		const scriptPath = path.join(dir, "ok.mjs");
		fs.writeFileSync(scriptPath, `console.log("ipc-ok");`, "utf8");

		const engine = new ScriptSecurityEngine(stateDir);
		await engine.init();

		const server = new AuthenticatedIpcServer(engine, "standalone", {
			getDevices: () => [],
			getLiveKeys: () => [],
			syncKeyDisplay: async () => {},
		});
		const port = await server.start(0);

		try {
			// 1. Browser Origin header must be rejected (CSWSH protection)
			const token = fs.readFileSync(server.authKeyPath, "utf8").trim();
			await expect(
				new Promise<void>((resolve, reject) => {
					const ws = new WebSocket(`ws://127.0.0.1:${port}`, {
						headers: {
							Origin: "https://evil.example",
							Authorization: `Bearer ${token}`,
						},
					});
					ws.on("open", () => reject(new Error("Should not open with Origin header")));
					ws.on("unexpected-response", (_req, res) => {
						expect(res.statusCode).toBe(403);
						resolve();
					});
					ws.on("error", reject);
				}),
			).resolves.toBeUndefined();

			// 2. Missing Bearer token must be rejected with 401
			await expect(
				new Promise<void>((resolve, reject) => {
					const ws = new WebSocket(`ws://127.0.0.1:${port}`);
					ws.on("open", () => reject(new Error("Should not open without token")));
					ws.on("unexpected-response", (_req, res) => {
						expect(res.statusCode).toBe(401);
						resolve();
					});
					ws.on("error", reject);
				}),
			).resolves.toBeUndefined();

			// 3. Valid Bearer token connects and executes approved script
			await new Promise<void>((resolve, reject) => {
				const ws = new WebSocket(`ws://127.0.0.1:${port}`, {
					headers: { Authorization: `Bearer ${token}` },
				});
				let stage = 0;
				ws.on("message", (raw) => {
					const msg = JSON.parse(raw.toString("utf8"));
					if (msg.type === "event" && msg.event === "hello" && stage === 0) {
						stage = 1;
						ws.send(
							JSON.stringify({
								id: "r1",
								method: "approve_script",
								params: {
									script: {
										name: "IPC Test",
										runner: "node",
										targetPath: scriptPath,
									},
								},
							}),
						);
					} else if (msg.type === "response" && msg.id === "r1") {
						expect(msg.ok).toBe(true);
						ws.send(
							JSON.stringify({
								id: "r2",
								method: "test_run_script",
								params: { scriptId: msg.result.id },
							}),
						);
					} else if (msg.type === "response" && msg.id === "r2") {
						expect(msg.ok).toBe(true);
						expect(msg.result.stdout.trim()).toBe("ipc-ok");
						ws.close();
						resolve();
					}
				});
				ws.on("error", reject);
			});
		} finally {
			await server.stop();
		}
	});
});
