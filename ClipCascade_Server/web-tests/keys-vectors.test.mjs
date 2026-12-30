// The numbers in docs/v1/keys_vectors.json, worked out again with the browser's own cryptography.
// What is written here follows docs/v1/KEYS.md, section 5, and nothing of the apps.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const vectors = JSON.parse(readFileSync(new URL("../../docs/v1/keys_vectors.json", import.meta.url), "utf8"));
const { subtle } = globalThis.crypto;
const bytes = (text) => new Uint8Array(Buffer.from(text, "base64url"));
const text = (data) => Buffer.from(data).toString("base64url");
const utf8 = (value) => new TextEncoder().encode(value);
const KINDS = { text: 1, image: 2, files: 3, signal: 16 };

async function hkdf(material, info) {
  const key = await subtle.importKey("raw", material, "HKDF", false, ["deriveBits"]);
  return new Uint8Array(await subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt: new Uint8Array(0), info: utf8(info) }, key, 256));
}

async function open(key, aad, sealed) {
  const secret = await subtle.importKey("raw", key, "AES-GCM", false, ["decrypt"]);
  const params = { name: "AES-GCM", iv: sealed.subarray(0, 12), additionalData: aad };
  return new Uint8Array(await subtle.decrypt(params, secret, sealed.subarray(12)));
}

const keyId = async (key) => (await hkdf(key, "clipcascade v2 key id")).subarray(0, 8);

for (const one of vectors.passwords) {
  test(`password: ${one.name}`, async () => {
    const secret = await subtle.importKey("raw", utf8(one.password.normalize("NFC")), "PBKDF2", false, ["deriveBits"]);
    const stretched = new Uint8Array(await subtle.deriveBits(
      { name: "PBKDF2", hash: "SHA-256", salt: bytes(one.salt), iterations: one.rounds }, secret, 256));
    assert.equal(text(stretched), one.stretched);
    assert.equal(`v2.${text(await hkdf(stretched, "clipcascade v2 sign-in"))}`, one.proof);
    const aad = Buffer.concat([utf8("clipcascade account key v2"), bytes(vectors.keyId)]);
    const key = await open(await hkdf(stretched, "clipcascade v2 open"), aad, bytes(one.wrapped));
    assert.equal(text(key), vectors.accountKey);
    assert.equal(text(await keyId(key)), vectors.keyId);
  });
}

/** What a device does with a packet: the content, or why it is dropped. */
async function receive(sealed, kind, last) {
  const packet = bytes(sealed);
  const view = new DataView(packet.buffer, packet.byteOffset, packet.length);
  if (packet.length < 36 || packet[0] !== 2) return "form";
  const count = view.getUint16(34);
  const front = 36 + 16 * count;
  if (count < 1 || count > 256 || packet.length < front + 12 + 16) return "form";
  if (packet[1] !== KINDS[kind]) return "kind";
  const part = (from, length) => text(packet.subarray(from, from + length));
  if (part(2, 8) !== vectors.keyId) return "otherKey";
  if (part(10, 16) === vectors.receiver) return "own";
  const recipients = Array.from({ length: count }, (_, index) => part(36 + 16 * index, 16));
  if (!recipients.includes(vectors.receiver)) return "notForUs";
  if (view.getBigUint64(26) <= BigInt(last)) return "old";
  try {
    const aad = Buffer.concat([utf8("clipcascade sealed v2"), packet.subarray(0, front)]);
    return { plain: text(await open(bytes(vectors.sealedKey), aad, packet.subarray(front))) };
  } catch {
    return "changed";
  }
}

test("the key for packets comes from the account's key", async () => {
  assert.equal(text(await hkdf(bytes(vectors.accountKey), "clipcascade v2 sealed")), vectors.sealedKey);
});

for (const one of vectors.good) {
  test(`opens: ${one.name}`, async () => {
    assert.deepEqual(await receive(one.sealed, one.kind, 0), { plain: one.plain });
  });
}

for (const one of vectors.bad) {
  test(`drops: ${one.name}`, async () => {
    assert.equal(await receive(one.sealed, one.as, one.last), one.why);
  });
}
