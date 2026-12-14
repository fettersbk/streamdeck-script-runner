import { execFile, spawn, type ChildProcess } from "node:child_process";
import crypto from "node:crypto";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import path from "node:path";
import type {
	AuditEvent,
	ExecutionResult,
	RegistryData,
	ScriptBinding,
	ScriptBindingInput,
	SealedRegistryFile,
	SecurityPolicy,
	SlotAssignment,
	TriggerSource,
} from "../types/contracts.js";
import { AuditLogger } from "./audit.js";
import { computeFileSha256, signRegistry, verifyRegistrySeal } from "./integrity.js";
import {
	buildSanitizedEnv,
	buildSpawnSpec,
	createDefaultPolicy,
	validateAndCanonicalizePath,
	validateArgs,
	validateExtraEnv,
	validateRunnerAndExtension,
	validateWorkingDir,
} from "./policy.js";
import { ensureSecureDir, loadOrCreateSecretKey, resolveStateDir, writeFileAtomic } from "./storage.js";

export interface ScriptVerificationStatus {
	scriptId: string;
	status: "trusted" | "hash_mismatch" | "missing" | "policy_blocked" | "disabled" | "tamper_lockdown";
	sha256Expected: string;
	sha256Actual?: string;
	error?: string;
}

export interface ActiveRunInfo {
	runId: string;
	scriptId: string;
	process: ChildProcess;
	startedAt: number;
	killedByUser: boolean;
	timedOut: boolean;
}

export interface ExecuteOptions {
	triggerSource: TriggerSource;
	confirmed?: boolean;
}

export class ScriptSecurityEngine extends EventEmitter {
	readonly stateDir: string;
	readonly registryPath: string;
	readonly hmacKeyPath: string;
	readonly audit: AuditLogger;

	private hmacKey!: Buffer;
	private registry!: RegistryData;
	private integrityError: string | null = null;
	private lastMtimeMs = 0;

	private readonly activeRuns = new Map<string, ActiveRunInfo>();
	private readonly lastTriggerAt = new Map<string, number>();
	private readonly pendingConfirmations = new Map<string, number>();

	constructor(stateDirOverride?: string) {
		super();
		this.stateDir = resolveStateDir(stateDirOverride);
		this.registryPath = path.join(this.stateDir, "registry.json");
		this.hmacKeyPath = path.join(this.stateDir, "hmac.key");
		this.audit = new AuditLogger(this.stateDir);
	}

	async init(): Promise<void> {
		await ensureSecureDir(this.stateDir);
		this.hmacKey = await loadOrCreateSecretKey(this.hmacKeyPath);
		await this.loadOrInitializeRegistry();
	}

	private async loadOrInitializeRegistry(): Promise<void> {
		if (!fs.existsSync(this.registryPath)) {
			this.registry = {
				version: 1,
				scripts: {},
				slots: {},
				policy: createDefaultPolicy(),
				updatedAt: new Date().toISOString(),
			};
			this.integrityError = null;
			await this.saveRegistry();
			return;
		}

		const stat = fs.statSync(this.registryPath);
		const rawText = fs.readFileSync(this.registryPath, "utf8");
		let parsed: SealedRegistryFile;
		try {
			parsed = JSON.parse(rawText) as SealedRegistryFile;
		} catch (err) {
			this.integrityError = `Registry JSON parse failed: ${(err as Error).message}`;
			this.registry = {
				version: 1,
				scripts: {},
				slots: {},
				policy: createDefaultPolicy(),
				updatedAt: new Date().toISOString(),
			};
			await this.recordAudit({
				decision: "BLOCKED_HMAC",
				triggerSource: "system",
				details: this.integrityError,
			});
			return;
		}

		const policy = { ...createDefaultPolicy(), ...(parsed.policy ?? {}), allowShellExecution: false as const };
		const candidate: SealedRegistryFile = {
			version: parsed.version ?? 1,
			scripts: parsed.scripts ?? {},
			slots: parsed.slots ?? {},
			policy,
			updatedAt: parsed.updatedAt ?? "",
			hmacSha256: parsed.hmacSha256 ?? "",
		};

		if (policy.requireHmacIntegrity && !verifyRegistrySeal(candidate, this.hmacKey)) {
			this.integrityError =
				"Registry HMAC-SHA256 integrity check failed! External modification detected; execution is locked down until resolved.";
			this.registry = {
				version: candidate.version,
				scripts: candidate.scripts,
				slots: candidate.slots,
				policy: candidate.policy,
				updatedAt: candidate.updatedAt,
			};
			await this.recordAudit({
				decision: "BLOCKED_HMAC",
				triggerSource: "system",
				details: this.integrityError,
			});
			return;
		}

		this.integrityError = null;
		this.lastMtimeMs = stat.mtimeMs;
		this.registry = {
			version: candidate.version,
			scripts: candidate.scripts,
			slots: candidate.slots,
			policy: candidate.policy,
			updatedAt: candidate.updatedAt,
		};
	}

	private async reloadIfChangedOnDisk(): Promise<void> {
		if (!fs.existsSync(this.registryPath)) {
			return;
		}
		const stat = fs.statSync(this.registryPath);
		if (stat.mtimeMs !== this.lastMtimeMs) {
			await this.loadOrInitializeRegistry();
		}
	}

	private async saveRegistry(): Promise<void> {
		this.registry.updatedAt = new Date().toISOString();
		this.registry.policy.allowShellExecution = false;
		const sealed = signRegistry(this.registry, this.hmacKey);
		await writeFileAtomic(this.registryPath, JSON.stringify(sealed, null, 2) + "\n", true);
		this.lastMtimeMs = fs.statSync(this.registryPath).mtimeMs;
		this.emit("registryChanged", this.getSnapshot());
	}

	private async recordAudit(entry: Omit<AuditEvent, "timestamp" | "eventId">): Promise<AuditEvent> {
		const event = await this.audit.record(entry);
		this.emit("auditEvent", event);
		return event;
	}

	getIntegrityError(): string | null {
		return this.integrityError;
	}

	getPolicy(): SecurityPolicy {
		return structuredClone(this.registry.policy);
	}

	getScripts(): Record<string, ScriptBinding> {
		return structuredClone(this.registry.scripts);
	}

	getSlots(): Record<string, SlotAssignment> {
		return structuredClone(this.registry.slots);
	}

	getSnapshot(): {
		integrityError: string | null;
		policy: SecurityPolicy;
		scripts: Record<string, ScriptBinding>;
		slots: Record<string, SlotAssignment>;
		activeScriptIds: string[];
	} {
		return {
			integrityError: this.integrityError,
			policy: this.getPolicy(),
			scripts: this.getScripts(),
			slots: this.getSlots(),
			activeScriptIds: Array.from(this.activeRuns.values()).map((r) => r.scriptId),
		};
	}

	async resetTamperLockdown(): Promise<void> {
		this.integrityError = null;
		await this.saveRegistry();
		await this.recordAudit({
			decision: "POLICY_UPDATED",
			triggerSource: "system",
			details: "User explicitly reset registry HMAC seal after tamper alert.",
		});
	}

	async updatePolicy(patch: Partial<SecurityPolicy>): Promise<SecurityPolicy> {
		if (this.integrityError) {
			throw new Error(this.integrityError);
		}
		const next: SecurityPolicy = {
			...this.registry.policy,
			...patch,
			allowShellExecution: false,
			allowedInterpreters: {
				...this.registry.policy.allowedInterpreters,
				...(patch.allowedInterpreters ?? {}),
			},
		};
		if (next.defaultTimeoutMs < 500 || next.defaultTimeoutMs > 3_600_000) {
			throw new Error("defaultTimeoutMs must be between 500ms and 3,600,000ms.");
		}
		if (next.maxOutputBytes < 4096 || next.maxOutputBytes > 10_485_760) {
			throw new Error("maxOutputBytes must be between 4 KB and 10 MB.");
		}
		this.registry.policy = next;
		await this.saveRegistry();
		await this.recordAudit({
			decision: "POLICY_UPDATED",
			triggerSource: "system",
			details: `Security policy updated (strictHash=${next.strictHashVerification}, allowBatch=${next.allowBatchScripts}, allowUnc=${next.allowUncPaths}).`,
		});
		return this.getPolicy();
	}

	async approveScript(input: ScriptBindingInput): Promise<ScriptBinding> {
		if (this.integrityError) {
			throw new Error(this.integrityError);
		}
		const policy = this.registry.policy;
		const canonicalPath = validateAndCanonicalizePath(input.targetPath, policy, true);
		validateRunnerAndExtension(input.runner, canonicalPath, policy);
		const args = validateArgs(input.args, input.runner);
		const workingDir = input.workingDir
			? validateWorkingDir(input.workingDir, path.dirname(canonicalPath), policy)
			: null;
		const extraEnv = validateExtraEnv(input.extraEnv);
		const sha256 = await computeFileSha256(canonicalPath);

		const id = input.id?.trim() || crypto.randomUUID();
		const timeoutMs = input.timeoutMs ?? policy.defaultTimeoutMs;
		if (timeoutMs < 500 || timeoutMs > 3_600_000) {
			throw new Error("timeoutMs must be between 500ms and 3,600,000ms.");
		}

		const binding: ScriptBinding = {
			id,
			name: input.name.trim() || path.basename(canonicalPath),
			runner: input.runner,
			targetPath: canonicalPath,
			args,
			workingDir,
			timeoutMs,
			requireConfirm: Boolean(input.requireConfirm),
			allowConcurrent: Boolean(input.allowConcurrent),
			extraEnv,
			sha256,
			approvedAt: new Date().toISOString(),
			enabled: input.enabled ?? true,
			title: input.title,
			color: input.color,
			icon: input.icon,
		};

		this.registry.scripts[id] = binding;
		await this.saveRegistry();
		await this.recordAudit({
			decision: "APPROVED",
			triggerSource: "system",
			scriptId: binding.id,
			scriptName: binding.name,
			targetPath: binding.targetPath,
			sha256Actual: binding.sha256,
			details: `Approved ${binding.runner} script '${binding.name}' with SHA-256 ${binding.sha256.slice(0, 12)}...`,
		});
		return structuredClone(binding);
	}

	async retrustScript(scriptId: string): Promise<ScriptBinding> {
		if (this.integrityError) {
			throw new Error(this.integrityError);
		}
		const existing = this.registry.scripts[scriptId];
		if (!existing) {
			throw new Error(`Unknown script ID: ${scriptId}`);
		}
		return await this.approveScript({
			...existing,
			id: existing.id,
		});
	}

	async deleteScript(scriptId: string): Promise<void> {
		if (this.integrityError) {
			throw new Error(this.integrityError);
		}
		const existing = this.registry.scripts[scriptId];
		if (!existing) {
			return;
		}
		delete this.registry.scripts[scriptId];
		for (const [slotKey, slot] of Object.entries(this.registry.slots)) {
			if (slot.scriptId === scriptId) {
				delete this.registry.slots[slotKey];
			}
		}
		await this.saveRegistry();
		await this.recordAudit({
			decision: "REVOKED",
			triggerSource: "system",
			scriptId,
			scriptName: existing.name,
			targetPath: existing.targetPath,
			details: `Revoked and removed script '${existing.name}'.`,
		});
	}

	async setSlot(slot: SlotAssignment): Promise<SlotAssignment> {
		if (this.integrityError) {
			throw new Error(this.integrityError);
		}
		if (slot.scriptId && !this.registry.scripts[slot.scriptId]) {
			throw new Error(`Cannot assign slot to unregistered script ID: ${slot.scriptId}`);
		}
		const cleaned: SlotAssignment = {
			slotKey: slot.slotKey,
			deviceId: slot.deviceId || "default",
			page: Number(slot.page ?? 0),
			col: Number(slot.col),
			row: Number(slot.row),
			moduleId: slot.moduleId,
			actionType: slot.actionType,
			scriptId: slot.scriptId,
			title: slot.title,
			color: slot.color,
			icon: slot.icon,
			moduleConfig: slot.moduleConfig ?? {},
		};
		this.registry.slots[cleaned.slotKey] = cleaned;
		await this.saveRegistry();
		return structuredClone(cleaned);
	}

	async clearSlot(slotKey: string): Promise<void> {
		if (this.integrityError) {
			throw new Error(this.integrityError);
		}
		if (this.registry.slots[slotKey]) {
			delete this.registry.slots[slotKey];
			await this.saveRegistry();
		}
	}

	resolveSlotForCoordinates(deviceId: string, col: number, row: number, page = 0): SlotAssignment | undefined {
		const exactKey = `${deviceId}:${page}:${col},${row}`;
		if (this.registry.slots[exactKey]) {
			return this.registry.slots[exactKey];
		}
		const defaultKey = `default:${page}:${col},${row}`;
		return this.registry.slots[defaultKey];
	}

	async verifyScript(scriptId: string): Promise<ScriptVerificationStatus> {
		const binding = this.registry.scripts[scriptId];
		if (!binding) {
			return {
				scriptId,
				status: "missing",
				sha256Expected: "",
				error: `Script '${scriptId}' is not in the approved registry.`,
			};
		}
		if (this.integrityError) {
			return {
				scriptId,
				status: "tamper_lockdown",
				sha256Expected: binding.sha256,
				error: this.integrityError,
			};
		}
		if (!binding.enabled) {
			return {
				scriptId,
				status: "disabled",
				sha256Expected: binding.sha256,
				error: "Script binding is disabled.",
			};
		}
		try {
			const canonicalPath = validateAndCanonicalizePath(binding.targetPath, this.registry.policy, true);
			validateRunnerAndExtension(binding.runner, canonicalPath, this.registry.policy);
			const sha256Actual = await computeFileSha256(canonicalPath);
			if (this.registry.policy.strictHashVerification && sha256Actual !== binding.sha256) {
				return {
					scriptId,
					status: "hash_mismatch",
					sha256Expected: binding.sha256,
					sha256Actual,
					error: "File SHA-256 differs from approved hash. Review & re-trust before executing.",
				};
			}
			return {
				scriptId,
				status: "trusted",
				sha256Expected: binding.sha256,
				sha256Actual,
			};
		} catch (err) {
			const msg = (err as Error).message;
			const isMissing = msg.includes("ENOENT");
			return {
				scriptId,
				status: isMissing ? "missing" : "policy_blocked",
				sha256Expected: binding.sha256,
				error: msg,
			};
		}
	}

	async executeScript(scriptId: string, options: ExecuteOptions): Promise<ExecutionResult> {
		const startedAt = Date.now();
		await this.reloadIfChangedOnDisk();

		if (this.integrityError) {
			await this.recordAudit({
				decision: "BLOCKED_HMAC",
				triggerSource: options.triggerSource,
				scriptId,
				details: this.integrityError,
			});
			return {
				ok: false,
				status: "blocked",
				scriptId,
				exitCode: null,
				timedOut: false,
				stdout: "",
				stderr: "",
				durationMs: Date.now() - startedAt,
				error: this.integrityError,
			};
		}

		const binding = this.registry.scripts[scriptId];
		if (!binding) {
			const err = `Script ID '${scriptId}' is not registered/approved.`;
			await this.recordAudit({
				decision: "BLOCKED_POLICY",
				triggerSource: options.triggerSource,
				scriptId,
				details: err,
			});
			return {
				ok: false,
				status: "blocked",
				scriptId,
				exitCode: null,
				timedOut: false,
				stdout: "",
				stderr: "",
				durationMs: Date.now() - startedAt,
				error: err,
			};
		}

		if (!binding.enabled) {
			const err = `Script '${binding.name}' is currently disabled.`;
			await this.recordAudit({
				decision: "BLOCKED_POLICY",
				triggerSource: options.triggerSource,
				scriptId,
				scriptName: binding.name,
				targetPath: binding.targetPath,
				details: err,
			});
			return {
				ok: false,
				status: "blocked",
				scriptId,
				exitCode: null,
				timedOut: false,
				stdout: "",
				stderr: "",
				durationMs: Date.now() - startedAt,
				error: err,
			};
		}

		const policy = this.registry.policy;
		const now = Date.now();
		if (options.triggerSource === "streamdeck-hardware") {
			const lastTrigger = this.lastTriggerAt.get(scriptId) ?? 0;
			if (now - lastTrigger < policy.debounceMs) {
				return {
					ok: false,
					status: "concurrency_rejected",
					scriptId,
					exitCode: null,
					timedOut: false,
					stdout: "",
					stderr: "",
					durationMs: Date.now() - startedAt,
					error: `Debounced (presses must be at least ${policy.debounceMs}ms apart).`,
				};
			}
			this.lastTriggerAt.set(scriptId, now);
		}

		if (!binding.allowConcurrent) {
			for (const run of this.activeRuns.values()) {
				if (run.scriptId === scriptId) {
					await this.recordAudit({
						decision: "BLOCKED_CONCURRENCY",
						triggerSource: options.triggerSource,
						scriptId,
						scriptName: binding.name,
						targetPath: binding.targetPath,
						details: `Skipped execution because '${binding.name}' is already running (runId=${run.runId}).`,
					});
					return {
						ok: false,
						status: "concurrency_rejected",
						scriptId,
						exitCode: null,
						timedOut: false,
						stdout: "",
						stderr: "",
						durationMs: Date.now() - startedAt,
						error: `Script '${binding.name}' is already running.`,
					};
				}
			}
		}

		// Re-validate policy + canonical path + SHA-256 BEFORE confirmation/execution
		let canonicalPath: string;
		let sha256Actual: string;
		let workingDir: string;
		let extraEnv: Record<string, string>;
		let spawnSpec: ReturnType<typeof buildSpawnSpec>;
		try {
			canonicalPath = validateAndCanonicalizePath(binding.targetPath, policy, true);
			spawnSpec = buildSpawnSpec(binding, canonicalPath, policy);
			workingDir = validateWorkingDir(binding.workingDir, path.dirname(canonicalPath), policy);
			extraEnv = validateExtraEnv(binding.extraEnv);
			sha256Actual = await computeFileSha256(canonicalPath);
		} catch (err) {
			const errorMsg = (err as Error).message;
			await this.recordAudit({
				decision: "BLOCKED_POLICY",
				triggerSource: options.triggerSource,
				scriptId,
				scriptName: binding.name,
				targetPath: binding.targetPath,
				details: errorMsg,
			});
			this.emit("securityAlert", { scriptId, name: binding.name, reason: errorMsg });
			return {
				ok: false,
				status: "blocked",
				scriptId,
				exitCode: null,
				timedOut: false,
				stdout: "",
				stderr: "",
				durationMs: Date.now() - startedAt,
				error: errorMsg,
			};
		}

		if (policy.strictHashVerification && sha256Actual !== binding.sha256) {
			const msg = `SHA-256 mismatch for '${binding.name}' (${canonicalPath}). Expected ${binding.sha256.slice(0, 12)}..., got ${sha256Actual.slice(0, 12)}...`;
			await this.recordAudit({
				decision: "BLOCKED_HASH_MISMATCH",
				triggerSource: options.triggerSource,
				scriptId,
				scriptName: binding.name,
				targetPath: canonicalPath,
				sha256Expected: binding.sha256,
				sha256Actual,
				details: msg,
			});
			this.emit("securityAlert", {
				scriptId,
				name: binding.name,
				reason: msg,
				sha256Expected: binding.sha256,
				sha256Actual,
			});
			return {
				ok: false,
				status: "blocked",
				scriptId,
				exitCode: null,
				timedOut: false,
				stdout: "",
				stderr: "",
				durationMs: Date.now() - startedAt,
				error: msg,
				sha256Expected: binding.sha256,
				sha256Actual,
			};
		}

		if (binding.requireConfirm && !options.confirmed) {
			if (options.triggerSource === "streamdeck-hardware") {
				const armedUntil = this.pendingConfirmations.get(scriptId) ?? 0;
				if (now <= armedUntil) {
					this.pendingConfirmations.delete(scriptId);
				} else {
					this.pendingConfirmations.set(scriptId, now + policy.confirmWindowMs);
					await this.recordAudit({
						decision: "CONFIRM_REQUIRED",
						triggerSource: options.triggerSource,
						scriptId,
						scriptName: binding.name,
						targetPath: canonicalPath,
						details: `Armed confirmation window (${policy.confirmWindowMs}ms); press again to run.`,
					});
					return {
						ok: false,
						status: "confirm_required",
						scriptId,
						exitCode: null,
						timedOut: false,
						stdout: "",
						stderr: "",
						durationMs: Date.now() - startedAt,
						error: "Confirmation required: press again to confirm.",
					};
				}
			} else {
				return {
					ok: false,
					status: "confirm_required",
					scriptId,
					exitCode: null,
					timedOut: false,
					stdout: "",
					stderr: "",
					durationMs: Date.now() - startedAt,
					error: "User confirmation required before running.",
				};
			}
		}

		const runId = crypto.randomUUID();
		const sanitizedEnv = buildSanitizedEnv(policy, extraEnv);
		await this.recordAudit({
			decision: "ALLOWED",
			triggerSource: options.triggerSource,
			scriptId,
			scriptName: binding.name,
			targetPath: canonicalPath,
			sha256Expected: binding.sha256,
			sha256Actual,
			details: `Executing ${binding.runner}: ${path.basename(canonicalPath)}`,
		});

		this.emit("executionStarted", {
			runId,
			scriptId,
			scriptName: binding.name,
			triggerSource: options.triggerSource,
			targetPath: canonicalPath,
		});

		return await new Promise<ExecutionResult>((resolve) => {
			let stdout = "";
			let stderr = "";
			let capturedBytes = 0;
			let truncated = false;

			const child = spawn(spawnSpec.executable, spawnSpec.argv, {
				cwd: workingDir,
				env: sanitizedEnv,
				shell: false,
				windowsHide: true,
			});

			const runInfo: ActiveRunInfo = {
				runId,
				scriptId,
				process: child,
				startedAt,
				killedByUser: false,
				timedOut: false,
			};
			this.activeRuns.set(runId, runInfo);

			const appendChunk = (stream: "stdout" | "stderr", chunk: Buffer) => {
				const text = chunk.toString("utf8");
				if (capturedBytes < policy.maxOutputBytes) {
					const remaining = policy.maxOutputBytes - capturedBytes;
					const slice = text.slice(0, remaining);
					capturedBytes += Buffer.byteLength(slice, "utf8");
					if (stream === "stdout") {
						stdout += slice;
					} else {
						stderr += slice;
					}
					this.emit("executionOutput", { runId, scriptId, stream, chunk: slice });
				} else if (!truncated) {
					truncated = true;
					const note = "\n[Output truncated: maxOutputBytes limit reached]\n";
					stderr += note;
					this.emit("executionOutput", { runId, scriptId, stream: "stderr", chunk: note });
				}
			};

			child.stdout?.on("data", (chunk: Buffer) => appendChunk("stdout", chunk));
			child.stderr?.on("data", (chunk: Buffer) => appendChunk("stderr", chunk));

			const timer = setTimeout(() => {
				runInfo.timedOut = true;
				this.terminateProcessTree(child);
			}, binding.timeoutMs);

			child.on("error", async (err) => {
				clearTimeout(timer);
				this.activeRuns.delete(runId);
				const durationMs = Date.now() - startedAt;
				const result: ExecutionResult = {
					ok: false,
					status: "failed",
					runId,
					scriptId,
					exitCode: null,
					timedOut: runInfo.timedOut,
					stdout,
					stderr: stderr ? `${stderr}\n${err.message}` : err.message,
					durationMs,
					error: err.message,
				};
				await this.recordAudit({
					decision: "FAILED",
					triggerSource: options.triggerSource,
					scriptId,
					scriptName: binding.name,
					targetPath: canonicalPath,
					exitCode: null,
					durationMs,
					details: `Process spawn error: ${err.message}`,
				});
				this.emit("executionFinished", result);
				resolve(result);
			});

			child.on("close", async (exitCode) => {
				clearTimeout(timer);
				this.activeRuns.delete(runId);
				const durationMs = Date.now() - startedAt;
				const ok = !runInfo.timedOut && !runInfo.killedByUser && exitCode === 0;
				const status: ExecutionResult["status"] = runInfo.killedByUser
					? "stopped"
					: ok
						? "executed"
						: "failed";
				const error = runInfo.timedOut
					? `Timed out after ${binding.timeoutMs}ms.`
					: runInfo.killedByUser
						? "Execution stopped by user."
						: exitCode !== 0
							? `Process exited with code ${exitCode}.`
							: undefined;

				const result: ExecutionResult = {
					ok,
					status,
					runId,
					scriptId,
					exitCode,
					timedOut: runInfo.timedOut,
					stdout,
					stderr,
					durationMs,
					error,
				};

				await this.recordAudit({
					decision: runInfo.killedByUser ? "STOPPED" : ok ? "EXECUTED" : "FAILED",
					triggerSource: options.triggerSource,
					scriptId,
					scriptName: binding.name,
					targetPath: canonicalPath,
					sha256Expected: binding.sha256,
					sha256Actual,
					exitCode,
					durationMs,
					details: error ?? `Completed cleanly with exit code 0 in ${durationMs}ms.`,
				});

				this.emit("executionFinished", result);
				resolve(result);
			});
		});
	}

	stopRun(runIdOrScriptId: string): boolean {
		let stopped = false;
		for (const run of this.activeRuns.values()) {
			if (run.runId === runIdOrScriptId || run.scriptId === runIdOrScriptId) {
				run.killedByUser = true;
				this.terminateProcessTree(run.process);
				stopped = true;
			}
		}
		return stopped;
	}

	private terminateProcessTree(child: ChildProcess): void {
		if (!child.pid) {
			return;
		}
		if (process.platform === "win32") {
			const taskkill = path.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "taskkill.exe");
			execFile(taskkill, ["/PID", String(child.pid), "/T", "/F"], { shell: false, windowsHide: true }, () => {
				try {
					child.kill("SIGKILL");
				} catch {
					// Already terminated.
				}
			});
		} else {
			child.kill("SIGTERM");
			setTimeout(() => {
				try {
					child.kill("SIGKILL");
				} catch {
					// Already terminated.
				}
			}, 1500);
		}
	}
}
