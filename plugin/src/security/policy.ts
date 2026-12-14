import fs from "node:fs";
import path from "node:path";
import type { RunnerKind, ScriptBinding, SecurityPolicy } from "../types/contracts.js";

const RUNNER_EXTENSIONS: Record<RunnerKind, string[]> = {
	powershell: [".ps1"],
	python: [".py"],
	node: [".js", ".mjs", ".cjs"],
	batch: [".bat", ".cmd"],
	executable: [".exe", ".com"],
};

const BLOCKED_ENV_OVERRIDE_KEYS = new Set([
	"PATH",
	"COMSPEC",
	"PATHEXT",
	"SYSTEMROOT",
	"WINDIR",
	"NODE_OPTIONS",
	"PYTHONPATH",
	"PYTHONHOME",
	"PYTHONSTARTUP",
	"PSMODULEPATH",
	"LD_PRELOAD",
	"LD_LIBRARY_PATH",
]);

const CMD_METACHARACTERS = /[&|<>^%!"\r\n\0]/;
const CONTROL_CHARS = /[\0\r\n]/;

export function createDefaultPolicy(): SecurityPolicy {
	const winDir = process.env.SystemRoot ?? "C:\\Windows";
	return {
		version: 1,
		strictHashVerification: true,
		requireHmacIntegrity: true,
		allowUncPaths: false,
		allowRelativePaths: false,
		allowBatchScripts: false,
		allowShellExecution: false,
		defaultTimeoutMs: 30_000,
		maxOutputBytes: 262_144,
		debounceMs: 150,
		confirmWindowMs: 4_000,
		blockedDirectoryPatterns: [
			"\\windows\\temp\\",
			"\\appdata\\local\\temp\\",
			"\\downloads\\",
			"\\inetcache\\",
			"\\content.ie5\\",
		],
		allowedInterpreters: {
			powershell: path.join(winDir, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
			python: "python",
			node: process.execPath,
			executable: null,
			batch: path.join(winDir, "System32", "cmd.exe"),
		},
		preservedEnvKeys: [
			"SystemRoot",
			"WINDIR",
			"ComSpec",
			"PATHEXT",
			"PATH",
			"TEMP",
			"TMP",
			"USERPROFILE",
			"HOMEDRIVE",
			"HOMEPATH",
			"APPDATA",
			"LOCALAPPDATA",
			"COMPUTERNAME",
			"USERNAME",
			"NUMBER_OF_PROCESSORS",
			"OS",
		],
	};
}

export function validateAndCanonicalizePath(rawPath: string, policy: SecurityPolicy, mustExist = true): string {
	if (!rawPath || typeof rawPath !== "string") {
		throw new Error("Target path must be a non-empty string.");
	}
	if (CONTROL_CHARS.test(rawPath)) {
		throw new Error("Target path contains invalid control characters.");
	}
	const trimmed = rawPath.trim();
	if (!policy.allowRelativePaths && !path.isAbsolute(trimmed)) {
		throw new Error(`Relative paths are blocked by security policy: ${trimmed}`);
	}
	if (!policy.allowUncPaths && (trimmed.startsWith("\\\\") || trimmed.startsWith("//"))) {
		throw new Error(`UNC / network paths are blocked by security policy: ${trimmed}`);
	}
	if (process.platform === "win32") {
		// Reject NTFS Alternate Data Streams (e.g. C:\dir\file.txt:hidden.exe).
		const afterDrive = /^[a-zA-Z]:/.test(trimmed) ? trimmed.slice(2) : trimmed;
		if (afterDrive.includes(":")) {
			throw new Error("NTFS alternate data streams (':') are not permitted.");
		}
	}

	const resolved = path.resolve(trimmed);
	const canonical = mustExist ? fs.realpathSync(resolved) : resolved;

	if (!policy.allowUncPaths && canonical.startsWith("\\\\")) {
		throw new Error(`Resolved path points to a UNC location, which is blocked: ${canonical}`);
	}

	const normalizedLower = canonical.replaceAll("/", "\\").toLowerCase();
	for (const pattern of policy.blockedDirectoryPatterns) {
		const normalizedPattern = pattern.replaceAll("/", "\\").toLowerCase();
		if (normalizedPattern && normalizedLower.includes(normalizedPattern)) {
			throw new Error(`Target resides in a blocked untrusted directory (${pattern}): ${canonical}`);
		}
	}

	if (mustExist) {
		const stat = fs.statSync(canonical);
		if (!stat.isFile()) {
			throw new Error(`Target path is not a regular file: ${canonical}`);
		}
	}
	return canonical;
}

export function validateWorkingDir(workingDir: string | null | undefined, fallbackDir: string, policy: SecurityPolicy): string {
	if (!workingDir) {
		return fallbackDir;
	}
	if (CONTROL_CHARS.test(workingDir)) {
		throw new Error("Working directory contains invalid control characters.");
	}
	const trimmed = workingDir.trim();
	if (!policy.allowRelativePaths && !path.isAbsolute(trimmed)) {
		throw new Error(`Relative working directory is blocked by policy: ${trimmed}`);
	}
	if (!policy.allowUncPaths && (trimmed.startsWith("\\\\") || trimmed.startsWith("//"))) {
		throw new Error(`UNC working directory is blocked by policy: ${trimmed}`);
	}
	const canonical = fs.realpathSync(path.resolve(trimmed));
	if (!fs.statSync(canonical).isDirectory()) {
		throw new Error(`Working directory does not exist: ${canonical}`);
	}
	return canonical;
}

export function validateRunnerAndExtension(runner: RunnerKind, canonicalPath: string, policy: SecurityPolicy): void {
	if (runner === "batch" && !policy.allowBatchScripts) {
		throw new Error("Batch (.bat/.cmd) execution is disabled by security policy.");
	}
	const ext = path.extname(canonicalPath).toLowerCase();
	const allowed = RUNNER_EXTENSIONS[runner];
	if (!allowed) {
		throw new Error(`Unsupported runner kind: ${runner}`);
	}
	if (!allowed.includes(ext)) {
		throw new Error(`Extension '${ext || "(none)"}' is not allowed for runner '${runner}' (expected ${allowed.join(", ")}).`);
	}
}

export function validateArgs(args: unknown, runner: RunnerKind): string[] {
	if (args === undefined || args === null) {
		return [];
	}
	if (!Array.isArray(args)) {
		throw new Error("Arguments must be passed as an explicit string array, never a raw shell string.");
	}
	const validated: string[] = [];
	for (const arg of args) {
		if (typeof arg !== "string") {
			throw new Error("All arguments must be strings.");
		}
		if (CONTROL_CHARS.test(arg)) {
			throw new Error("Argument contains prohibited control characters (NUL/CR/LF).");
		}
		if (runner === "batch" && CMD_METACHARACTERS.test(arg)) {
			throw new Error("Batch script argument contains prohibited cmd.exe metacharacters (& | < > ^ % ! \").");
		}
		validated.push(arg);
	}
	return validated;
}

export function validateExtraEnv(extraEnv: Record<string, string> | undefined): Record<string, string> {
	if (!extraEnv) {
		return {};
	}
	const clean: Record<string, string> = {};
	for (const [k, v] of Object.entries(extraEnv)) {
		if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(k)) {
			throw new Error(`Invalid environment variable name: ${k}`);
		}
		if (BLOCKED_ENV_OVERRIDE_KEYS.has(k.toUpperCase())) {
			throw new Error(`Overriding security-sensitive environment variable '${k}' is forbidden.`);
		}
		if (typeof v !== "string" || v.includes("\0")) {
			throw new Error(`Invalid value for environment variable '${k}'.`);
		}
		clean[k] = v;
	}
	return clean;
}

export function buildSanitizedEnv(policy: SecurityPolicy, extraEnv: Record<string, string>): NodeJS.ProcessEnv {
	const env: NodeJS.ProcessEnv = {};
	for (const key of policy.preservedEnvKeys) {
		const val = process.env[key];
		if (val !== undefined) {
			env[key] = val;
		}
	}
	Object.assign(env, extraEnv);
	return env;
}

export interface SpawnCommandSpec {
	executable: string;
	argv: string[];
}

export function buildSpawnSpec(binding: ScriptBinding, canonicalPath: string, policy: SecurityPolicy): SpawnCommandSpec {
	validateRunnerAndExtension(binding.runner, canonicalPath, policy);
	const args = validateArgs(binding.args, binding.runner);

	switch (binding.runner) {
		case "powershell": {
			const exe = policy.allowedInterpreters.powershell;
			if (!exe) {
				throw new Error("PowerShell interpreter is not configured in security policy.");
			}
			// Always use -File (never -Command) with -NoProfile and -NonInteractive to prevent command injection.
			return {
				executable: exe,
				argv: ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", canonicalPath, ...args],
			};
		}
		case "python": {
			const exe = policy.allowedInterpreters.python;
			if (!exe) {
				throw new Error("Python interpreter is not configured in security policy.");
			}
			return {
				executable: exe,
				argv: ["-u", canonicalPath, ...args],
			};
		}
		case "node": {
			const exe = policy.allowedInterpreters.node ?? process.execPath;
			return {
				executable: exe,
				argv: [canonicalPath, ...args],
			};
		}
		case "batch": {
			const exe = policy.allowedInterpreters.batch;
			if (!exe) {
				throw new Error("cmd.exe interpreter is not configured in security policy.");
			}
			return {
				executable: exe,
				argv: ["/d", "/c", canonicalPath, ...args],
			};
		}
		case "executable": {
			return {
				executable: canonicalPath,
				argv: args,
			};
		}
	}
}
