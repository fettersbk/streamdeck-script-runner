import crypto from "node:crypto";
import fs from "node:fs";
import type { RegistryData, SealedRegistryFile } from "../types/contracts.js";

/**
 * Produces deterministic JSON serialization with recursively sorted object keys
 * so HMAC digests are invariant across object property insertion orders.
 */
export function canonicalJson(value: unknown): string {
	if (value === null || typeof value !== "object") {
		return JSON.stringify(value);
	}
	if (Array.isArray(value)) {
		return "[" + value.map((item) => canonicalJson(item)).join(",") + "]";
	}
	const record = value as Record<string, unknown>;
	const keys = Object.keys(record)
		.filter((k) => record[k] !== undefined)
		.sort();
	const parts = keys.map((k) => `${JSON.stringify(k)}:${canonicalJson(record[k])}`);
	return `{${parts.join(",")}}`;
}

export function extractUnsignedRegistry(data: RegistryData): RegistryData {
	return {
		version: data.version,
		scripts: data.scripts,
		slots: data.slots,
		policy: data.policy,
		updatedAt: data.updatedAt,
	};
}

export function signRegistry(data: RegistryData, hmacKey: Buffer): SealedRegistryFile {
	const unsigned = extractUnsignedRegistry(data);
	const mac = crypto.createHmac("sha256", hmacKey).update(canonicalJson(unsigned), "utf8").digest("hex");
	return {
		...unsigned,
		hmacSha256: mac,
	};
}

export function verifyRegistrySeal(sealed: SealedRegistryFile, hmacKey: Buffer): boolean {
	if (!sealed || typeof sealed.hmacSha256 !== "string" || !/^[0-9a-fA-F]{64}$/.test(sealed.hmacSha256)) {
		return false;
	}
	const unsigned = extractUnsignedRegistry(sealed);
	const expectedHex = crypto.createHmac("sha256", hmacKey).update(canonicalJson(unsigned), "utf8").digest("hex");
	const actualBuf = Buffer.from(sealed.hmacSha256.toLowerCase(), "hex");
	const expectedBuf = Buffer.from(expectedHex.toLowerCase(), "hex");
	if (actualBuf.length !== expectedBuf.length) {
		return false;
	}
	return crypto.timingSafeEqual(actualBuf, expectedBuf);
}

export async function computeFileSha256(filePath: string): Promise<string> {
	const stat = fs.lstatSync(filePath);
	if (!stat.isFile()) {
		throw new Error(`Target is not a regular file: ${filePath}`);
	}
	return await new Promise<string>((resolve, reject) => {
		const hash = crypto.createHash("sha256");
		const stream = fs.createReadStream(filePath);
		stream.on("data", (chunk) => hash.update(chunk));
		stream.on("error", (err) => reject(err));
		stream.on("end", () => resolve(hash.digest("hex")));
	});
}
