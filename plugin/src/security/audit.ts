import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { AuditEvent } from "../types/contracts.js";
import { ensureSecureDir, lockDownPathAcl } from "./storage.js";

export class AuditLogger {
	private readonly logFilePath: string;
	private initialized = false;

	constructor(stateDir: string) {
		this.logFilePath = path.join(stateDir, "audit.jsonl");
	}

	async record(entry: Omit<AuditEvent, "timestamp" | "eventId">): Promise<AuditEvent> {
		if (!this.initialized) {
			await ensureSecureDir(path.dirname(this.logFilePath));
			this.initialized = true;
		}
		const event: AuditEvent = {
			timestamp: new Date().toISOString(),
			eventId: crypto.randomUUID(),
			...entry,
		};
		const isNew = !fs.existsSync(this.logFilePath);
		fs.appendFileSync(this.logFilePath, JSON.stringify(event) + "\n", { encoding: "utf8", mode: 0o600 });
		if (isNew) {
			await lockDownPathAcl(this.logFilePath, false);
		}
		return event;
	}

	readRecent(limit = 200): AuditEvent[] {
		if (!fs.existsSync(this.logFilePath)) {
			return [];
		}
		const lines = fs
			.readFileSync(this.logFilePath, "utf8")
			.split(/\r?\n/)
			.filter((line) => line.trim().length > 0);
		const slice = lines.slice(Math.max(0, lines.length - limit));
		const parsed: AuditEvent[] = [];
		for (const line of slice) {
			try {
				parsed.push(JSON.parse(line) as AuditEvent);
			} catch {
				// Skip malformed partial lines without crashing audit viewer.
			}
		}
		return parsed.reverse();
	}
}
