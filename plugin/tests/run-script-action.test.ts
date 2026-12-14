import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RunScriptAction } from "../src/actions/run-script-action.js";
import { ScriptSecurityEngine } from "../src/security/executor.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const fixtureBase = path.join(__dirname, ".action_fixtures");
const createdDirs: string[] = [];

function makeFixtureDir(name: string): string {
	fs.mkdirSync(fixtureBase, { recursive: true });
	const dir = fs.mkdtempSync(path.join(fixtureBase, `${name}-`));
	createdDirs.push(dir);
	return dir;
}

function makeMockKeyAction(deviceId: string, col: number, row: number, initialSettings: Record<string, unknown> = {}) {
	let settings = { ...initialSettings };
	return {
		id: `ctx-${deviceId}-${col}-${row}`,
		device: { id: deviceId, name: "Stream Deck MK.2" },
		coordinates: { column: col, row },
		isKey: () => true,
		setTitle: vi.fn(async () => {}),
		showOk: vi.fn(async () => {}),
		showAlert: vi.fn(async () => {}),
		getSettings: vi.fn(async () => settings),
		setSettings: vi.fn(async (next: Record<string, unknown>) => {
			settings = { ...next };
		}),
	};
}

afterEach(() => {
	while (createdDirs.length > 0) {
		fs.rmSync(createdDirs.pop()!, { recursive: true, force: true });
	}
	if (fs.existsSync(fixtureBase) && fs.readdirSync(fixtureBase).length === 0) {
		fs.rmdirSync(fixtureBase);
	}
});

describe("RunScriptAction (@elgato/streamdeck SDK handler)", () => {
	it("resolves slot-synced script on hardware keyDown, calls showOk, and calls showAlert when tampered", async () => {
		const dir = makeFixtureDir("sd-action");
		const stateDir = path.join(dir, "state");
		const scriptPath = path.join(dir, "hello.mjs");
		fs.writeFileSync(scriptPath, `console.log("hello-deck");`, "utf8");

		const engine = new ScriptSecurityEngine(stateDir);
		await engine.init();
		await engine.updatePolicy({ debounceMs: 0 });

		const approved = await engine.approveScript({
			name: "Hello Deck",
			runner: "node",
			targetPath: scriptPath,
			title: "Hello",
		});

		await engine.setSlot({
			slotKey: "dev-mk2:0:2,1",
			deviceId: "dev-mk2",
			page: 0,
			col: 2,
			row: 1,
			moduleId: "script_runner",
			actionType: "script.node",
			scriptId: approved.id,
			title: "Hello",
		});

		const actionHandler = new RunScriptAction(engine);
		const mockKey = makeMockKeyAction("dev-mk2", 2, 1, {});

		// Simulate Stream Deck willAppear event
		await actionHandler.onWillAppear({
			action: mockKey,
			payload: { settings: {} },
		} as never);
		expect(mockKey.setTitle).toHaveBeenCalledWith("Hello");
		expect(actionHandler.getLiveKeys()).toHaveLength(1);

		// Simulate Stream Deck hardware keyDown event
		await actionHandler.onKeyDown({
			action: mockKey,
			payload: { settings: {} },
		} as never);
		expect(mockKey.showOk).toHaveBeenCalledTimes(1);
		expect(mockKey.showAlert).not.toHaveBeenCalled();

		// Tamper file on disk -> hardware keyDown must trigger showAlert() and NOT showOk()
		fs.appendFileSync(scriptPath, "\n// tampered");
		await actionHandler.onKeyDown({
			action: mockKey,
			payload: { settings: {} },
		} as never);
		expect(mockKey.showAlert).toHaveBeenCalledTimes(1);
		expect(mockKey.showOk).toHaveBeenCalledTimes(1);
	});
});
