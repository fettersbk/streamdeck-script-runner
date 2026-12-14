import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { WebSocket, WebSocketServer } from "ws";
import type {
	BridgeInfoFile,
	LiveDeviceInfo,
	LiveKeyInfo,
	ScriptBindingInput,
	SecurityPolicy,
	SlotAssignment,
} from "../types/contracts.js";
import type { ScriptSecurityEngine } from "../security/executor.js";
import { loadOrCreateSecretKey, writeFileAtomic } from "../security/storage.js";

export interface StreamDeckHostHooks {
	getDevices(): LiveDeviceInfo[];
	getLiveKeys(): LiveKeyInfo[];
	syncKeyDisplay(context: string, title?: string, scriptId?: string): Promise<void>;
	openSafeUrl?(url: string): Promise<void>;
	onStateUpdated?(cb: () => void): void;
}

interface RpcRequest {
	id: string;
	method: string;
	params?: Record<string, unknown>;
}

interface RpcResponse {
	type: "response";
	id: string;
	ok: boolean;
	result?: unknown;
	error?: string;
}

export class AuthenticatedIpcServer {
	readonly mode: "streamdeck-plugin" | "standalone";
	readonly authKeyPath: string;
	readonly bridgeInfoPath: string;

	private authToken!: Buffer;
	private httpServer: http.Server | null = null;
	private wss: WebSocketServer | null = null;
	private readonly authenticatedClients = new Set<WebSocket>();
	private port = 0;

	constructor(
		private readonly engine: ScriptSecurityEngine,
		mode: "streamdeck-plugin" | "standalone",
		private readonly hooks: StreamDeckHostHooks,
	) {
		this.mode = mode;
		this.authKeyPath = path.join(this.engine.stateDir, "ipc-auth.key");
		this.bridgeInfoPath = path.join(this.engine.stateDir, "bridge.json");
	}

	getPort(): number {
		return this.port;
	}

	async start(preferredPort = 0): Promise<number> {
		this.authToken = await loadOrCreateSecretKey(this.authKeyPath);

		this.httpServer = http.createServer((_req, res) => {
			res.writeHead(404, { "Content-Type": "text/plain" });
			res.end("ScriptDeck IPC accepts authenticated WebSocket connections only.");
		});

		this.wss = new WebSocketServer({
			noServer: true,
			maxPayload: 1_048_576,
		});

		this.httpServer.on("upgrade", (req, socket, head) => {
			// Block browser-based Cross-Site WebSocket Hijacking (CSWSH) unconditionally.
			if (req.headers.origin !== undefined) {
				void this.engine.audit.record({
					decision: "AUTH_FAILURE",
					triggerSource: "system",
					details: `Rejected WebSocket upgrade carrying unexpected Origin header: ${String(req.headers.origin)}`,
				});
				socket.write("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n");
				socket.destroy();
				return;
			}

			const authHeader = req.headers.authorization;
			if (!this.verifyBearerHeader(authHeader)) {
				void this.engine.audit.record({
					decision: "AUTH_FAILURE",
					triggerSource: "system",
					details: "Rejected unauthenticated WebSocket upgrade attempt on loopback IPC.",
				});
				socket.write("HTTP/1.1 401 Unauthorized\r\nConnection: close\r\n\r\n");
				socket.destroy();
				return;
			}

			this.wss!.handleUpgrade(req, socket, head, (ws) => {
				this.wss!.emit("connection", ws, req);
			});
		});

		this.wss.on("connection", (ws) => {
			this.authenticatedClients.add(ws);
			this.sendEvent(ws, "hello", {
				mode: this.mode,
				protocolVersion: 1,
				state: this.buildFullState(),
			});

			ws.on("message", (raw) => {
				void this.handleMessage(ws, raw.toString("utf8"));
			});
			ws.on("close", () => {
				this.authenticatedClients.delete(ws);
			});
		});

		this.bindEngineEvents();

		await new Promise<void>((resolve, reject) => {
			this.httpServer!.once("error", reject);
			this.httpServer!.listen(preferredPort, "127.0.0.1", () => {
				this.httpServer!.off("error", reject);
				const addr = this.httpServer!.address();
				this.port = typeof addr === "object" && addr ? addr.port : 0;
				resolve();
			});
		});

		const info: BridgeInfoFile = {
			port: this.port,
			pid: process.pid,
			mode: this.mode,
			startedAt: new Date().toISOString(),
			protocolVersion: 1,
		};
		await writeFileAtomic(this.bridgeInfoPath, JSON.stringify(info, null, 2) + "\n", true);
		return this.port;
	}

	async stop(): Promise<void> {
		for (const client of this.authenticatedClients) {
			client.close(1001, "Server shutting down");
		}
		this.authenticatedClients.clear();
		if (this.wss) {
			await new Promise<void>((resolve) => this.wss!.close(() => resolve()));
			this.wss = null;
		}
		if (this.httpServer) {
			await new Promise<void>((resolve) => this.httpServer!.close(() => resolve()));
			this.httpServer = null;
		}
		try {
			if (fs.existsSync(this.bridgeInfoPath)) {
				const parsed = JSON.parse(fs.readFileSync(this.bridgeInfoPath, "utf8")) as BridgeInfoFile;
				if (parsed.pid === process.pid) {
					fs.unlinkSync(this.bridgeInfoPath);
				}
			}
		} catch {
			// Best effort cleanup.
		}
	}

	broadcastEvent(event: string, payload: unknown): void {
		for (const client of this.authenticatedClients) {
			if (client.readyState === WebSocket.OPEN) {
				this.sendEvent(client, event, payload);
			}
		}
	}

	private sendEvent(ws: WebSocket, event: string, payload: unknown): void {
		ws.send(JSON.stringify({ type: "event", event, payload }));
	}

	private verifyBearerHeader(header: string | undefined): boolean {
		if (!header || !header.startsWith("Bearer ")) {
			return false;
		}
		const tokenHex = header.slice("Bearer ".length).trim();
		if (!/^[0-9a-fA-F]{64}$/.test(tokenHex)) {
			return false;
		}
		const provided = Buffer.from(tokenHex.toLowerCase(), "hex");
		if (provided.length !== this.authToken.length) {
			return false;
		}
		return crypto.timingSafeEqual(provided, this.authToken);
	}

	private bindEngineEvents(): void {
		this.engine.on("registryChanged", () => {
			this.broadcastEvent("stateChanged", this.buildFullState());
		});
		this.engine.on("auditEvent", (evt) => {
			this.broadcastEvent("auditEvent", evt);
		});
		this.engine.on("executionStarted", (evt) => {
			this.broadcastEvent("executionStarted", evt);
		});
		this.engine.on("executionOutput", (evt) => {
			this.broadcastEvent("executionOutput", evt);
		});
		this.engine.on("executionFinished", (evt) => {
			this.broadcastEvent("executionFinished", evt);
		});
		this.engine.on("securityAlert", (evt) => {
			this.broadcastEvent("securityAlert", evt);
		});
	}

	buildFullState() {
		return {
			mode: this.mode,
			...this.engine.getSnapshot(),
			devices: this.hooks.getDevices(),
			liveKeys: this.hooks.getLiveKeys(),
			auditLog: this.engine.audit.readRecent(150),
		};
	}

	private async handleMessage(ws: WebSocket, raw: string): Promise<void> {
		let req: RpcRequest;
		try {
			req = JSON.parse(raw) as RpcRequest;
		} catch {
			return;
		}
		if (!req || typeof req.id !== "string" || typeof req.method !== "string") {
			return;
		}

		const respond = (ok: boolean, result?: unknown, error?: string) => {
			const msg: RpcResponse = { type: "response", id: req.id, ok, result, error };
			if (ws.readyState === WebSocket.OPEN) {
				ws.send(JSON.stringify(msg));
			}
		};

		try {
			const params = req.params ?? {};
			switch (req.method) {
				case "get_state": {
					respond(true, this.buildFullState());
					return;
				}
				case "approve_script": {
					const input = params.script as ScriptBindingInput;
					const saved = await this.engine.approveScript(input);
					respond(true, saved);
					return;
				}
				case "retrust_script": {
					const scriptId = String(params.scriptId ?? "");
					const saved = await this.engine.retrustScript(scriptId);
					respond(true, saved);
					return;
				}
				case "delete_script": {
					const scriptId = String(params.scriptId ?? "");
					await this.engine.deleteScript(scriptId);
					respond(true, { deleted: true });
					return;
				}
				case "verify_script": {
					const scriptId = String(params.scriptId ?? "");
					const status = await this.engine.verifyScript(scriptId);
					respond(true, status);
					return;
				}
				case "set_slot": {
					const slot = params.slot as SlotAssignment;
					const saved = await this.engine.setSlot(slot);
					if (typeof params.context === "string" && params.context) {
						await this.hooks.syncKeyDisplay(params.context, saved.title, saved.scriptId);
					}
					respond(true, saved);
					return;
				}
				case "clear_slot": {
					const slotKey = String(params.slotKey ?? "");
					await this.engine.clearSlot(slotKey);
					respond(true, { cleared: true });
					return;
				}
				case "update_policy": {
					const patch = (params.policy ?? {}) as Partial<SecurityPolicy>;
					const policy = await this.engine.updatePolicy(patch);
					respond(true, policy);
					return;
				}
				case "reset_tamper_lockdown": {
					await this.engine.resetTamperLockdown();
					respond(true, this.buildFullState());
					return;
				}
				case "test_run_script": {
					const scriptId = String(params.scriptId ?? "");
					const confirmed = Boolean(params.confirmed);
					const res = await this.engine.executeScript(scriptId, {
						triggerSource: "gui-test",
						confirmed,
					});
					respond(true, res);
					return;
				}
				case "stop_run": {
					const target = String(params.runId ?? params.scriptId ?? "");
					const stopped = this.engine.stopRun(target);
					respond(true, { stopped });
					return;
				}
				case "sync_sd_key": {
					const context = String(params.context ?? "");
					const title = typeof params.title === "string" ? params.title : undefined;
					const scriptId = typeof params.scriptId === "string" ? params.scriptId : undefined;
					await this.hooks.syncKeyDisplay(context, title, scriptId);
					respond(true, { synced: true });
					return;
				}
				case "open_safe_url": {
					const rawUrl = String(params.url ?? "");
					const parsed = new URL(rawUrl);
					if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
						throw new Error("Only http:// and https:// URLs are allowed.");
					}
					if (this.hooks.openSafeUrl) {
						await this.hooks.openSafeUrl(parsed.toString());
						respond(true, { opened: true });
					} else {
						respond(false, undefined, "openSafeUrl is only handled inside Stream Deck host mode.");
					}
					return;
				}
				case "get_audit_log": {
					const limit = Number(params.limit ?? 200);
					respond(true, this.engine.audit.readRecent(Math.min(Math.max(limit, 1), 1000)));
					return;
				}
				default: {
					respond(false, undefined, `Unknown RPC method: ${req.method}`);
					return;
				}
			}
		} catch (err) {
			respond(false, undefined, (err as Error).message);
		}
	}
}
