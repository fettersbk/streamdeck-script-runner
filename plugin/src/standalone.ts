import { AuthenticatedIpcServer } from "./bridge/ipc-server.js";
import { ScriptSecurityEngine } from "./security/executor.js";

/**
 * Standalone daemon entry point launched automatically by the ScriptDeck Studio GUI
 * when the Elgato Stream Deck desktop application is not running.
 * Runs the exact same security policy engine and authenticated loopback IPC server.
 */
async function main(): Promise<void> {
	const engine = new ScriptSecurityEngine();
	await engine.init();

	const ipcServer = new AuthenticatedIpcServer(engine, "standalone", {
		getDevices: () => [],
		getLiveKeys: () => [],
		syncKeyDisplay: async () => {},
	});

	const port = await ipcServer.start(0);
	// Machine-readable readiness line for parent GUI process (no secrets printed).
	process.stdout.write(JSON.stringify({ status: "ready", port, mode: "standalone" }) + "\n");

	const shutdown = async () => {
		await ipcServer.stop();
		process.exit(0);
	};
	process.on("SIGINT", () => void shutdown());
	process.on("SIGTERM", () => void shutdown());
}

void main();
