import streamDeck from "@elgato/streamdeck";
import { RunScriptAction } from "./actions/run-script-action.js";
import { AuthenticatedIpcServer } from "./bridge/ipc-server.js";
import { ScriptSecurityEngine } from "./security/executor.js";
import type { LiveDeviceInfo } from "./types/contracts.js";

function mapConnectedDevices(): LiveDeviceInfo[] {
	const devices: LiveDeviceInfo[] = [];
	for (const dev of streamDeck.devices) {
		devices.push({
			id: dev.id,
			name: dev.name,
			type: dev.type,
			columns: dev.size.columns,
			rows: dev.size.rows,
			isConnected: dev.isConnected,
		});
	}
	return devices;
}

async function main(): Promise<void> {
	streamDeck.logger.setLevel("info");

	const engine = new ScriptSecurityEngine();
	await engine.init();

	const runScriptAction = new RunScriptAction(engine);

	const ipcServer = new AuthenticatedIpcServer(engine, "streamdeck-plugin", {
		getDevices: mapConnectedDevices,
		getLiveKeys: () => runScriptAction.getLiveKeys(),
		syncKeyDisplay: (context, title, scriptId) => runScriptAction.syncKeyDisplay(context, title, scriptId),
		openSafeUrl: (url) => streamDeck.system.openUrl(url),
	});
	runScriptAction.attachIpcServer(ipcServer);

	await ipcServer.start(0);
	streamDeck.logger.info(`ScriptDeck IPC bridge listening on 127.0.0.1:${ipcServer.getPort()}`);

	streamDeck.devices.onDeviceDidConnect(() => {
		ipcServer.broadcastEvent("devicesChanged", mapConnectedDevices());
	});
	streamDeck.devices.onDeviceDidDisconnect(() => {
		ipcServer.broadcastEvent("devicesChanged", mapConnectedDevices());
	});
	streamDeck.devices.onDeviceDidChange(() => {
		ipcServer.broadcastEvent("devicesChanged", mapConnectedDevices());
	});

	streamDeck.actions.registerAction(runScriptAction);
	await streamDeck.connect();

	const shutdown = async () => {
		await ipcServer.stop();
		process.exit(0);
	};
	process.on("SIGINT", () => void shutdown());
	process.on("SIGTERM", () => void shutdown());
}

void main();
