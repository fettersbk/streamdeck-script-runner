import { execFile } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

let cachedUserSid: string | null | undefined;

async function getCurrentWindowsUserSid(): Promise<string | null> {
	if (process.platform !== "win32") {
		return null;
	}
	if (cachedUserSid !== undefined) {
		return cachedUserSid;
	}
	try {
		const whoamiPath = path.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "whoami.exe");
		const { stdout } = await execFileAsync(whoamiPath, ["/user", "/fo", "csv", "/nh"], {
			shell: false,
			windowsHide: true,
			timeout: 3000,
		});
		const match = stdout.trim().match(/,"([^"]+)"\s*$/);
		cachedUserSid = match ? match[1] : null;
	} catch {
		cachedUserSid = null;
	}
	return cachedUserSid;
}

export function resolveStateDir(overrideDir?: string): string {
	if (overrideDir) {
		return path.resolve(overrideDir);
	}
	if (process.env.SCRIPTDECK_HOME) {
		return path.resolve(process.env.SCRIPTDECK_HOME);
	}
	if (process.platform === "win32") {
		const localAppData = process.env.LOCALAPPDATA ?? path.join(os.homedir(), "AppData", "Local");
		return path.join(localAppData, "ScriptDeck");
	}
	return path.join(os.homedir(), ".scriptdeck");
}

export async function lockDownPathAcl(targetPath: string, isDirectory: boolean): Promise<void> {
	if (process.platform !== "win32") {
		fs.chmodSync(targetPath, isDirectory ? 0o700 : 0o600);
		return;
	}
	const sid = await getCurrentWindowsUserSid();
	if (!sid) {
		return;
	}
	const icaclsPath = path.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "icacls.exe");
	const perm = isDirectory ? `*${sid}:(OI)(CI)(F)` : `*${sid}:(F)`;
	try {
		await execFileAsync(icaclsPath, [targetPath, "/inheritance:r", "/grant:r", perm], {
			shell: false,
			windowsHide: true,
			timeout: 5000,
		});
	} catch {
		// Best-effort hardening; callers still rely on user-owned directory path.
	}
}

export async function ensureSecureDir(dirPath: string): Promise<void> {
	if (!fs.existsSync(dirPath)) {
		fs.mkdirSync(dirPath, { recursive: true, mode: 0o700 });
		await lockDownPathAcl(dirPath, true);
	}
}

export async function writeFileAtomic(filePath: string, content: string | Buffer, restrictAcl = false): Promise<void> {
	const dir = path.dirname(filePath);
	await ensureSecureDir(dir);
	const tmpPath = `${filePath}.${process.pid}.${crypto.randomBytes(6).toString("hex")}.tmp`;
	const fd = fs.openSync(tmpPath, "w", 0o600);
	try {
		if (typeof content === "string") {
			fs.writeFileSync(fd, content, { encoding: "utf8" });
		} else {
			fs.writeFileSync(fd, content);
		}
		fs.fsyncSync(fd);
	} finally {
		fs.closeSync(fd);
	}
	fs.renameSync(tmpPath, filePath);
	if (restrictAcl) {
		await lockDownPathAcl(filePath, false);
	}
}

export async function loadOrCreateSecretKey(keyFilePath: string): Promise<Buffer> {
	if (fs.existsSync(keyFilePath)) {
		const raw = fs.readFileSync(keyFilePath, "utf8").trim();
		if (/^[0-9a-fA-F]{64}$/.test(raw)) {
			return Buffer.from(raw, "hex");
		}
	}
	const fresh = crypto.randomBytes(32);
	await writeFileAtomic(keyFilePath, fresh.toString("hex") + "\n", true);
	return fresh;
}
