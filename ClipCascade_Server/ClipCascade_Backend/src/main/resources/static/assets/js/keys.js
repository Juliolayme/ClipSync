/*
 * What the page does with passwords, see docs/v1/KEYS.md, sections 3 and 9: the form that goes to the
 * server, and the rules for new passwords. The page never has the account's key.
 *
 * Browsers have crypto.subtle only on https and localhost, and home servers often use plain http. So
 * everything is here in plain JavaScript too. Both are checked with docs/v1/keys_vectors.json.
 */
(function (root) {
  "use strict";
  const ROUNDS = 1000000; // For new passwords.
  const FEWEST_ROUNDS = 1000000;
  const MOST_ROUNDS = 2000000;
  const MIN_LENGTH = 10;
  const MAX_LENGTH = 200;
  const ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"; // Without i, l, o, 0 and 1.
  const GENERATED_LENGTH = 16;

  const utf8 = (text) => new TextEncoder().encode(text);

  /* ---- SHA-256 ---- */
  // The first 32 bits of the fractions of the cube roots of the first 64 primes, and of the square roots of the first 8.
  const K = new Uint32Array(64);
  const START = new Uint32Array(8);
  (function () {
    const fraction = (value) => Math.floor((value - Math.floor(value)) * 4294967296);
    let count = 0;
    for (let number = 2; count < 64; number++) {
      let prime = true;
      for (let divisor = 2; divisor * divisor <= number; divisor++) if (number % divisor === 0) prime = false;
      if (!prime) continue;
      if (count < 8) START[count] = fraction(Math.sqrt(number));
      K[count++] = fraction(Math.cbrt(number));
    }
  })();
  const W = new Int32Array(64);

  /** One block of 16 words into state. Both are Int32Array. */
  function compress(state, block, offset) {
    for (let i = 0; i < 16; i++) W[i] = block[offset + i];
    for (let i = 16; i < 64; i++) {
      const x = W[i - 15];
      const y = W[i - 2];
      W[i] = (W[i - 16] + ((x >>> 7 | x << 25) ^ (x >>> 18 | x << 14) ^ x >>> 3)
        + W[i - 7] + ((y >>> 17 | y << 15) ^ (y >>> 19 | y << 13) ^ y >>> 10)) | 0;
    }
    let a = state[0], b = state[1], c = state[2], d = state[3], e = state[4], f = state[5], g = state[6], h = state[7];
    for (let i = 0; i < 64; i++) {
      const first = (h + ((e >>> 6 | e << 26) ^ (e >>> 11 | e << 21) ^ (e >>> 25 | e << 7)) + (e & f ^ ~e & g) + K[i] + W[i]) | 0;
      const second = (((a >>> 2 | a << 30) ^ (a >>> 13 | a << 19) ^ (a >>> 22 | a << 10)) + (a & b ^ a & c ^ b & c)) | 0;
      h = g; g = f; f = e; e = (d + first) | 0;
      d = c; c = b; b = a; a = (first + second) | 0;
    }
    state[0] = state[0] + a | 0; state[1] = state[1] + b | 0; state[2] = state[2] + c | 0; state[3] = state[3] + d | 0;
    state[4] = state[4] + e | 0; state[5] = state[5] + f | 0; state[6] = state[6] + g | 0; state[7] = state[7] + h | 0;
  }

  /** The words of data and its padding. before: how many bytes were hashed already. */
  function padded(data, before) {
    const words = new Int32Array((data.length + 9 + 63 >> 6) * 16);
    for (let i = 0; i < data.length; i++) words[i >> 2] |= data[i] << 24 - (i & 3) * 8;
    words[data.length >> 2] |= 0x80 << 24 - (data.length & 3) * 8;
    words[words.length - 1] = (before + data.length) * 8;
    return words;
  }
  function finish(state, data, before) {
    const words = padded(data, before);
    for (let offset = 0; offset < words.length; offset += 16) compress(state, words, offset);
    return state;
  }
  function bytesOf(state) {
    const bytes = new Uint8Array(32);
    for (let i = 0; i < 32; i++) bytes[i] = state[i >> 2] >>> 24 - (i & 3) * 8;
    return bytes;
  }
  const sha256 = (data) => bytesOf(finish(new Int32Array(START), data, 0));

  /** The two states of HMAC after the block with the key. */
  function hmacStates(key) {
    const short = key.length > 64 ? sha256(key) : key;
    return [0x36, 0x5c].map((mark) => {
      const block = new Uint8Array(64).fill(mark);
      for (let i = 0; i < short.length; i++) block[i] ^= short[i];
      const state = new Int32Array(START);
      compress(state, padded(block, 0), 0);
      return state;
    });
  }
  function hmac([inner, outer], data) {
    return bytesOf(finish(outer.slice(), bytesOf(finish(inner.slice(), data, 64)), 64));
  }

  function hkdf(material, info) {
    const secret = hmac(hmacStates(new Uint8Array(32)), material);
    const text = utf8(info);
    const block = new Uint8Array(text.length + 1);
    block.set(text);
    block[text.length] = 1;
    return hmac(hmacStates(secret), block);
  }

  const pause = () => new Promise((resolve) => setTimeout(resolve, 0));

  /** PBKDF2 for one block of 32 bytes. Lets the page draw now and then. */
  async function pbkdf2(password, salt, rounds) {
    const [inner, outer] = hmacStates(password);
    const first = new Uint8Array(salt.length + 4);
    first.set(salt);
    first[first.length - 1] = 1;
    // One block each time: the 32 bytes of the round before, and the same padding always.
    const block = padded(new Uint8Array(32), 64);
    const last = hmac([inner, outer], first);
    for (let i = 0; i < 32; i++) block[i >> 2] |= last[i] << 24 - (i & 3) * 8;
    const result = new Int32Array(block.subarray(0, 8));
    const state = new Int32Array(8);
    for (let round = 1, until = Date.now() + 40; round < rounds; round++) {
      state.set(inner);
      compress(state, block, 0);
      block.set(state);
      state.set(outer);
      compress(state, block, 0);
      block.set(state);
      for (let i = 0; i < 8; i++) result[i] ^= state[i];
      if ((round & 1023) === 0 && Date.now() > until) {
        await pause();
        until = Date.now() + 40;
      }
    }
    return bytesOf(result);
  }

  async function stretch(password, salt, rounds, subtle = root.crypto?.subtle) {
    const secret = utf8(password.normalize("NFC"));
    if (!subtle) return pbkdf2(secret, salt, rounds);
    const key = await subtle.importKey("raw", secret, "PBKDF2", false, ["deriveBits"]);
    return new Uint8Array(await subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: rounds }, key, 256));
  }

  /* ---- base64url ---- */
  function toB64u(bytes) {
    return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
  }
  /** Exactly so many bytes, written in the one right way, or null. */
  function fromB64u(text, length) {
    if (typeof text !== "string" || !/^[A-Za-z0-9_-]+$/.test(text) || text.length % 4 === 1) return null;
    const bytes = Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), (letter) => letter.charCodeAt(0));
    return bytes.length === length && toB64u(bytes) === text ? bytes : null;
  }

  /* ---- What goes to the server ---- */
  const acceptable = (rounds) => Number.isInteger(rounds) && rounds >= FEWEST_ROUNDS && rounds <= MOST_ROUNDS;

  async function proof(password, { salt, rounds }, subtle) {
    const bytes = fromB64u(salt, 16);
    if (!bytes || !acceptable(rounds)) throw new Error("The server asks for settings that are not accepted");
    return `v2.${toB64u(hkdf(await stretch(password, bytes, rounds, subtle), "clipcascade v2 sign-in"))}`;
  }
  /** What the server compares for an account with these parameters. */
  async function signInForm(password, parameters) {
    if (parameters?.v === 1) return root.sha3_512(password);
    if (parameters?.v === 2) return proof(password, parameters);
    throw new Error("Unknown parameters");
  }
  /** The fields of a new password for an account that is v 1 or v 2: {newPassword} or {newPassword, salt, rounds}. */
  async function newPasswordFields(password, version) {
    if (version === 1) return { newPassword: root.sha3_512(password) };
    const salt = toB64u(root.crypto.getRandomValues(new Uint8Array(16)));
    return { newPassword: await proof(password, { salt, rounds: ROUNDS }), salt, rounds: ROUNDS };
  }

  /* ---- New passwords ---- */
  /** False when there is half a surrogate pair, which cannot be written as UTF-8. */
  function wellFormed(text) {
    try {
      return encodeURIComponent(text) !== null;
    } catch {
      return false;
    }
  }

  /** "" or why it is refused: characters, short, long, common. */
  function refusal(password) {
    if (!wellFormed(password)) return "characters";
    const normal = password.normalize("NFC");
    const length = [...normal].length;
    if (length < MIN_LENGTH) return "short";
    if (length > MAX_LENGTH) return "long";
    const small = normal.replace(/[A-Z]/g, (letter) => letter.toLowerCase());
    return root.ClipCascadeCommonPasswords.has(small) ? "common" : "";
  }
  /** Whether it is easy to mistype on another device. */
  const isRisky = (password) => !/^[!-~](?:[ -~]*[!-~])?$/.test(password);

  function generatePassword(randomByte = () => root.crypto.getRandomValues(new Uint8Array(1))[0]) {
    let password = "";
    while (password.length < GENERATED_LENGTH) {
      const value = randomByte();
      if (value < 8 * ALPHABET.length) password += ALPHABET[value % ALPHABET.length];
    }
    return password;
  }

  root.ClipCascadeKeys = {
    ROUNDS, MIN_LENGTH, MAX_LENGTH, sha256, hkdf, stretch, toB64u, fromB64u, acceptable, proof, signInForm, newPasswordFields,
    refusal, isRisky, generatePassword,
  };
})(typeof window === "undefined" ? globalThis : window);
