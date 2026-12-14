import streamDeck, {
	type DidReceiveSettingsEvent,
	type KeyAction,
	type KeyDownEvent,
	type KeyUpEvent,
	type SendToPluginEvent,
	SingletonAction,
	type WillAppearEvent,
	type WillDisappearEvent,
} from "@elgato/streamdeck";
import type { JsonObject, JsonValue } from "@elgato/utils";
import type { LiveKeyInfo } from "../types/contracts.js";
import type { ScriptSecurityEngine } from "../security/executor.js";
import type { AuthenticatedIpcServer } from "../bridge/ipc-server.js";

export type RunScriptActionSettings = {
	scriptId?: string;
	customTitle?: string;
	page?: number;
};

export class RunScriptAction extends SingletonAction<RunScriptActionSettings> {
	override readonly manifestId = "com.scriptdeck.runner.run-script";
	private readonly visibleKeys = new Map<string, KeyAction<RunScriptActionSettings>>();
	private readonly pressedKeys = new Set<string>();
	private ipcServer: AuthenticatedIpcServer | null = null;

	constructor(private readonly engine: ScriptSecurityEngine) {
		super();
	}

	attachIpcServer(ipc: AuthenticatedIpcServer): void {
		this.ipcServer = ipc;
		this.engine.on("registryChanged", () => {
			void this.refreshAllVisibleKeys();
		});
	}

	getLiveKeys(): LiveKeyInfo[] {
		const list: LiveKeyInfo[] = [];
		for (const key of this.visibleKeys.values()) {
			const coords = key.coordinates;
			if (!coords) {
				continue;
			}
			const slot = this.engine.resolveSlotForCoordinates(key.device.id, coords.column, coords.row, 0);
			list.push({
				context: key.id,
				deviceId: key.device.id,
				deviceName: key.device.name,
				col: coords.column,
				row: coords.row,
				scriptId: slot?.scriptId,
				title: slot?.title,
				isPressed: this.pressedKeys.has(key.id),
			});
		}
		return list;
	}

	async syncKeyDisplay(context: string, title?: string, scriptId?: string): Promise<void> {
		const key = this.visibleKeys.get(context);
		if (!key) {
			return;
		}
		if (scriptId !== undefined) {
			const current = await key.getSettings();
			await key.setSettings({ ...current, scriptId });
		}
		if (title !== undefined) {
			await key.setTitle(title);
		}
	}

	private async refreshAllVisibleKeys(): Promise<void> {
		for (const key of this.visibleKeys.values()) {
			const settings = await key.getSettings();
			await this.applyKeyAppearance(key, settings);
		}
		this.broadcastKeys();
	}

	private broadcastKeys(): void {
		this.ipcServer?.broadcastEvent("liveKeysChanged", this.getLiveKeys());
	}

	private resolveTargetScriptId(key: KeyAction<RunScriptActionSettings>, settings: RunScriptActionSettings): string | undefined {
		if (settings.scriptId && settings.scriptId.trim().length > 0) {
			return settings.scriptId.trim();
		}
		const coords = key.coordinates;
		if (!coords) {
			return undefined;
		}
		const page = typeof settings.page === "number" ? settings.page : 0;
		const slot = this.engine.resolveSlotForCoordinates(key.device.id, coords.column, coords.row, page);
		return slot?.scriptId;
	}

	private async applyKeyAppearance(key: KeyAction<RunScriptActionSettings>, settings: RunScriptActionSettings): Promise<void> {
		const scriptId = this.resolveTargetScriptId(key, settings);
		if (!scriptId) {
			await key.setTitle(settings.customTitle || "Unassigned");
			return;
		}
		const script = this.engine.getScripts()[scriptId];
		if (!script) {
			await key.setTitle("Missing\nScript");
			return;
		}
		const displayTitle = settings.customTitle || script.title || script.name;
		await key.setTitle(displayTitle);
	}

	override async onWillAppear(ev: WillAppearEvent<RunScriptActionSettings>): Promise<void> {
		if (!ev.action.isKey()) {
			return;
		}
		this.visibleKeys.set(ev.action.id, ev.action);
		await this.applyKeyAppearance(ev.action, ev.payload.settings);
		this.broadcastKeys();
	}

	override onWillDisappear(ev: WillDisappearEvent<RunScriptActionSettings>): void {
		this.visibleKeys.delete(ev.action.id);
		this.pressedKeys.delete(ev.action.id);
		this.broadcastKeys();
	}

	override async onDidReceiveSettings(ev: DidReceiveSettingsEvent<RunScriptActionSettings>): Promise<void> {
		if (!ev.action.isKey()) {
			return;
		}
		await this.applyKeyAppearance(ev.action, ev.payload.settings);
		this.broadcastKeys();
	}

	override async onPropertyInspectorDidAppear(ev: { action: { id: string } }): Promise<void> {
		await this.pushScriptListToInspector();
		streamDeck.logger.debug(`Property inspector opened for ${ev.action.id}`);
	}

	override async onSendToPlugin(ev: SendToPluginEvent<JsonValue, RunScriptActionSettings>): Promise<void> {
		const payload = ev.payload as JsonObject | null;
		if (payload && payload.command === "listScripts") {
			await this.pushScriptListToInspector();
		}
	}

	private async pushScriptListToInspector(): Promise<void> {
		const scripts = Object.values(this.engine.getScripts()).map((s) => ({
			id: s.id,
			name: s.name,
			runner: s.runner,
			enabled: s.enabled,
		}));
		await streamDeck.ui.sendToPropertyInspector({
			event: "scriptCatalog",
			scripts,
		});
	}

	override async onKeyDown(ev: KeyDownEvent<RunScriptActionSettings>): Promise<void> {
		if (!ev.action.isKey()) {
			return;
		}
		const key = ev.action;
		const coords = key.coordinates;
		this.pressedKeys.add(key.id);
		this.ipcServer?.broadcastEvent("keyPressed", {
			context: key.id,
			deviceId: key.device.id,
			col: coords?.column ?? -1,
			row: coords?.row ?? -1,
		});

		const scriptId = this.resolveTargetScriptId(key, ev.payload.settings);
		if (!scriptId) {
			await key.showAlert();
			this.ipcServer?.broadcastEvent("securityAlert", {
				scriptId: "",
				name: "Unassigned Key",
				reason: `Hardware key (${coords?.column ?? "?"},${coords?.row ?? "?"}) has no approved script assigned.`,
			});
			return;
		}

		const script = this.engine.getScripts()[scriptId];
		const baseTitle = ev.payload.settings.customTitle || script?.title || script?.name || "Script";
		await key.setTitle("Running...");

		const result = await this.engine.executeScript(scriptId, {
			triggerSource: "streamdeck-hardware",
		});

		if (result.status === "confirm_required") {
			await key.setTitle("CONFIRM?\nPress Again");
			setTimeout(() => {
				void key.setTitle(baseTitle);
			}, this.engine.getPolicy().confirmWindowMs);
			return;
		}

		await key.setTitle(baseTitle);
		if (result.ok) {
			await key.showOk();
		} else {
			await key.showAlert();
		}
	}

	override onKeyUp(ev: KeyUpEvent<RunScriptActionSettings>): void {
		if (!ev.action.isKey()) {
			return;
		}
		this.pressedKeys.delete(ev.action.id);
		const coords = ev.action.coordinates;
		this.ipcServer?.broadcastEvent("keyReleased", {
			context: ev.action.id,
			deviceId: ev.action.device.id,
			col: coords?.column ?? -1,
			row: coords?.row ?? -1,
		});
	}
}
