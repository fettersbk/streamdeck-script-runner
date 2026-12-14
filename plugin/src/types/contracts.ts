export type RunnerKind = "powershell" | "python" | "node" | "executable" | "batch";

export interface SecurityPolicy {
	version: number;
	strictHashVerification: boolean;
	requireHmacIntegrity: boolean;
	allowUncPaths: boolean;
	allowRelativePaths: boolean;
	allowBatchScripts: boolean;
	allowShellExecution: false;
	defaultTimeoutMs: number;
	maxOutputBytes: number;
	debounceMs: number;
	confirmWindowMs: number;
	blockedDirectoryPatterns: string[];
	allowedInterpreters: Record<RunnerKind, string | null>;
	preservedEnvKeys: string[];
}

export interface ScriptBinding {
	id: string;
	name: string;
	runner: RunnerKind;
	targetPath: string;
	args: string[];
	workingDir: string | null;
	timeoutMs: number;
	requireConfirm: boolean;
	allowConcurrent: boolean;
	extraEnv: Record<string, string>;
	sha256: string;
	approvedAt: string;
	enabled: boolean;
	title?: string;
	color?: string;
	icon?: string;
}

export interface ScriptBindingInput {
	id?: string;
	name: string;
	runner: RunnerKind;
	targetPath: string;
	args?: string[];
	workingDir?: string | null;
	timeoutMs?: number;
	requireConfirm?: boolean;
	allowConcurrent?: boolean;
	extraEnv?: Record<string, string>;
	enabled?: boolean;
	title?: string;
	color?: string;
	icon?: string;
}

export interface SlotAssignment {
	slotKey: string;
	deviceId: string;
	page: number;
	col: number;
	row: number;
	moduleId: string;
	actionType: string;
	scriptId?: string;
	title?: string;
	color?: string;
	icon?: string;
	moduleConfig?: Record<string, unknown>;
}

export interface RegistryData {
	version: number;
	scripts: Record<string, ScriptBinding>;
	slots: Record<string, SlotAssignment>;
	policy: SecurityPolicy;
	updatedAt: string;
}

export interface SealedRegistryFile extends RegistryData {
	hmacSha256: string;
}

export type TriggerSource = "streamdeck-hardware" | "gui-test" | "system";

export type AuditDecision =
	| "ALLOWED"
	| "EXECUTED"
	| "FAILED"
	| "STOPPED"
	| "BLOCKED_HASH_MISMATCH"
	| "BLOCKED_POLICY"
	| "BLOCKED_HMAC"
	| "BLOCKED_CONCURRENCY"
	| "CONFIRM_REQUIRED"
	| "APPROVED"
	| "REVOKED"
	| "POLICY_UPDATED"
	| "AUTH_FAILURE";

export interface AuditEvent {
	timestamp: string;
	eventId: string;
	decision: AuditDecision;
	triggerSource: TriggerSource;
	scriptId?: string;
	scriptName?: string;
	targetPath?: string;
	sha256Expected?: string;
	sha256Actual?: string;
	exitCode?: number | null;
	durationMs?: number;
	details: string;
}

export interface ExecutionResult {
	ok: boolean;
	status:
		| "executed"
		| "failed"
		| "blocked"
		| "confirm_required"
		| "concurrency_rejected"
		| "stopped";
	runId?: string;
	scriptId: string;
	exitCode: number | null;
	timedOut: boolean;
	stdout: string;
	stderr: string;
	durationMs: number;
	error?: string;
	sha256Expected?: string;
	sha256Actual?: string;
}

export interface LiveDeviceInfo {
	id: string;
	name: string;
	type: number;
	columns: number;
	rows: number;
	isConnected: boolean;
}

export interface LiveKeyInfo {
	context: string;
	deviceId: string;
	deviceName: string;
	col: number;
	row: number;
	scriptId?: string;
	title?: string;
	isPressed: boolean;
}

export interface BridgeInfoFile {
	port: number;
	pid: number;
	mode: "streamdeck-plugin" | "standalone";
	startedAt: string;
	protocolVersion: number;
}
