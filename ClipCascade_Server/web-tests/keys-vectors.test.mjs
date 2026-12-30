// The numbers in docs/v1/keys_vectors.json, worked out again with the browser's own cryptography, and what
// the page needs of them with its own plain JavaScript as well (assets/js/keys.js).
// What is written here follows docs/v1/KEYS.md and docs/v1/LINK.md, and nothing of the apps.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const file = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const vectors = JSON.parse(file("../../docs/v1/keys_vectors.json"));
const { subtle } = globalThis.crypto;
const bytes = (text) => new Uint8Array(Buffer.from(text, "base64url"));
const text = (data) => Buffer.from(data).toString("base64url");
const utf8 = (value) => new TextEncoder().encode(value);
const KINDS = { text: 1, image: 2, files: 3, signal: 16 };

const assets = "../ClipCascade_Backend/src/main/resources/static/assets/js";
const page = { crypto: { getRandomValues: (array) => globalThis.crypto.getRandomValues(array) } };
for (const name of ["common-passwords", "keys"]) new Function("window", file(`${assets}/${name}.js`))(page);
const keys = page.ClipCascadeKeys;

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

/** The account's key, or an error when the box does not open or holds another key. */
async function unwrap(stretched, id, wrapped) {
  const aad = Buffer.concat([utf8("clipcascade account key v2"), bytes(id)]);
  const key = await open(await hkdf(stretched, "clipcascade v2 open"), aad, bytes(wrapped));
  assert.equal(text(await keyId(key)), id);
  return key;
}

for (const one of vectors.passwords) {
  test(`password: ${one.name}`, async () => {
    const secret = await subtle.importKey("raw", utf8(one.password.normalize("NFC")), "PBKDF2", false, ["deriveBits"]);
    const stretched = new Uint8Array(await subtle.deriveBits(
      { name: "PBKDF2", hash: "SHA-256", salt: bytes(one.salt), iterations: one.rounds }, secret, 256));
    assert.equal(text(stretched), one.stretched);
    assert.equal(`v2.${text(await hkdf(stretched, "clipcascade v2 sign-in"))}`, one.proof);
    assert.equal(text(await unwrap(stretched, vectors.keyId, one.wrapped)), vectors.accountKey);
    for (const own of [subtle, null]) { // As on https, and as on http.
      assert.equal(text(await keys.stretch(one.password, bytes(one.salt), one.rounds, own)), one.stretched);
      assert.equal(await keys.proof(one.password, one, own), one.proof);
    }
  });
}

test("boxes that must not give a key", async () => {
  for (const one of vectors.badBoxes) {
    await assert.rejects(unwrap(bytes(vectors.passwords[0].stretched), one.keyId, one.wrapped), one.name);
  }
});

test("the page refuses settings that nobody may ask for", async () => {
  for (const one of vectors.refusedSettings) await assert.rejects(keys.proof("correct horse battery staple", one, subtle), one.name);
});

test("the page's rules for new passwords", () => {
  for (const one of vectors.newPasswords) {
    assert.equal(keys.refusal(one.password) || null, one.refused, JSON.stringify(one.password));
    assert.equal(keys.isRisky(one.password), one.warned, JSON.stringify(one.password));
  }
  assert.deepEqual([...page.ClipCascadeCommonPasswords], file("../../docs/v1/common_passwords.txt").trimEnd().split("\n"));
});

test("passwords that the page makes", () => {
  for (const one of vectors.generated.cases) {
    const random = bytes(one.random).values();
    assert.equal(keys.generatePassword(() => random.next().value), one.password);
  }
  const made = Array.from({ length: 200 }, () => keys.generatePassword());
  assert.equal(new Set(made).size, 200);
  for (const one of made) {
    assert.match(one, new RegExp(`^[${vectors.generated.alphabet}]{16}$`));
    assert.equal(keys.refusal(one), "");
  }
});

test("SHA-256 of every length around a block, in plain JavaScript", async () => {
  for (let length = 0; length <= 130; length++) {
    const data = Uint8Array.from({ length }, (_, index) => index * 7);
    assert.equal(text(keys.sha256(data)), text(new Uint8Array(await subtle.digest("SHA-256", data))), `${length} bytes`);
  }
});

/* ---- Packets ---- */

/** What a device does with a packet: the content, or why it is dropped. */
async function receive(sealed, kind, last) {
  const packet = bytes(sealed);
  const view = new DataView(packet.buffer, packet.byteOffset, packet.length);
  if (packet.length < 36 || packet[0] !== 2) return "form";
  const number = view.getBigUint64(26);
  const count = view.getUint16(34);
  const front = 36 + 16 * count;
  if (count < 1 || count > 256 || number < 1n || number > BigInt(Number.MAX_SAFE_INTEGER) || packet.length < front + 12 + 16) return "form";
  if (packet[1] !== KINDS[kind]) return "kind";
  const part = (from, length) => text(packet.subarray(from, from + length));
  if (part(2, 8) !== vectors.keyId) return "otherKey";
  if (part(10, 16) === vectors.receiver) return "own";
  const receivers = Array.from({ length: count }, (_, index) => part(36 + 16 * index, 16));
  if (!receivers.includes(vectors.receiver)) return "notForUs";
  if (number <= BigInt(last)) return "old";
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

/* ---- The box of a scanned code, content v 2 ---- */
const { link } = vectors;
const CURVE = { name: "ECDH", namedCurve: "P-256" };

async function openLinkBox(publicKey, box) {
  const own = bytes(link.phone.publicKey);
  assert.equal(bytes(publicKey).length, 65);
  const secret = await subtle.importKey("jwk", {
    kty: "EC", crv: "P-256", d: link.phone.d, x: text(own.subarray(1, 33)), y: text(own.subarray(33)),
  }, CURVE, false, ["deriveBits"]);
  const theirs = await subtle.importKey("raw", bytes(publicKey), CURVE, false, []);
  const shared = new Uint8Array(await subtle.deriveBits({ name: "ECDH", public: theirs }, secret, 256));
  const boxKey = await hkdf(Buffer.concat([shared, bytes(link.secret)]), "clipcascade link box v2");
  const aad = Buffer.concat([utf8("clipcascade link v2"), own, bytes(publicKey)]);
  const plain = new TextDecoder().decode(await open(boxKey, aad, bytes(box)));
  const content = JSON.parse(plain);
  assert.equal(text(await keyId(bytes(content.key))), content.keyId);
  return { plain, shared: text(shared), boxKey: text(boxKey) };
}

test("the code of content v 2 opens every good box and no other", async () => {
  const claimKey = await hkdf(bytes(link.secret), "clipcascade link claim v1");
  assert.equal(text(claimKey), link.claimKey);
  assert.equal(text(new Uint8Array(await subtle.digest("SHA-256", claimKey))), link.verifier);
  for (const one of link.good) {
    assert.deepEqual(await openLinkBox(one.computer.publicKey, one.box),
      { plain: one.plain, shared: one.shared, boxKey: one.boxKey }, one.name);
  }
  for (const one of link.bad) await assert.rejects(openLinkBox(one.publicKey, one.box), one.name);
});
