/*
 * What two devices on the Share page say to each other, see docs/v1/SHARE.md. There is no page code
 * in here: the socket, WebRTC, the cryptography, the clock and the files come from outside, so the
 * web page, the Android app and the tests all use this same file.
 *
 *   const session = new Session({
 *     role: "host" | "guest",
 *     join: {id, secret} | {code},             guests only: what was scanned or typed
 *     device: {name, kind},                    what the other side is told about this one
 *     openSocket: () => WebSocket,             to /sharing
 *     createPeer: () => RTCPeerConnection,     may return null where there is no WebRTC
 *     crypto: webCrypto(window.crypto),        or the same six functions made of something else
 *     clock: {setTimeout, clearTimeout, time}, optional. time() gives milliseconds and never goes back
 *     tries: {count: 0},                       the same object for every session of one Share screen, and after it is
 *                                              opened again: only the person sets it back
 *     askServer: () => Promise<object>,        optional: the answer of /share-info, asked when no line to the server opens
 *     listener: (event) => {},                 see tell()
 *   });
 *   session.start();
 *   session.refresh();      when the page or app comes back to the front or online, refresh(true) in another network
 *
 * A file to send is {name, size, type, read(offset, length) -> Promise<Uint8Array>}, in a folder with its
 * path as well. again() is optional and called before it is read from another place, because the network
 * dropped. What is received goes to a sink {start(index, file), write(bytes), end(index), finish(), abort(),
 * keeps}. All of them may return promises, and the next piece only comes after the last one is done. keeps
 * is true when the files are certainly saved after finish(), and not only handed to the browser's downloads.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.ClipCascadeShare = factory();
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  const VERSION = 1;
  const KiB = 1024;
  const MiB = 1024 * KiB;

  const DATA_BYTES = 61440; // In one record.
  const JSON_BYTES = 60 * KiB;
  const READ_BYTES = 17 * DATA_BYTES; // About 1 MiB at a time from the disk.
  const DIRECT_WINDOW = 8 * MiB; // The most that is on the way without an answer.
  const RELAY_WINDOW = 4 * MiB; // Less, because the server lets nobody send much more than the other one takes.
  const BUFFER_BYTES = 2 * MiB; // Waiting inside the browser. More only makes stopping slower.
  const ANSWER_BYTES = 512 * KiB;
  const MAX_FILES = 200;
  const MAX_FOLDER_FILES = 5000;
  const MAX_PATH_PARTS = 32;
  const MAX_PATH_BYTES = 1000;
  const MAX_TEXT = 10000;
  const MAX_CANDIDATES = 200;
  const RELAY_TAG = 16;
  const SMALLEST_RELAY_COST = 256; // As the server counts it.
  const MAX_STRAY_BYTES = 4 * RELAY_WINDOW;

  const ANSWER_MS = 15000; // For a device that has to answer by itself.
  const DIRECT_MS = 12000;
  const LOST_MS = 8000;
  const CLOSED_MS = 1500; // So that "the other one left" comes first when that is the reason.
  const FOLLOW_MS = 15000; // How much longer the guest waits for what the host decides.
  const HOLD_MS = 60000; // How long the server keeps two devices together while one of them has no line.
  const HOLD_MORE_MS = 10000;
  const RETURN_MS = [500, 1000, 2000, 5000, 10000, 15000]; // Between tries to reach the server again.

  // What this version can do beyond the first one. The other device hears it with the first words.
  const CAN = ["resume", "folders"];
  const STAY_MS = 120000; // How long two that were connected wait for any way between them.
  const DROP_MS = 4000; // A direct way that is silent this long is given up when another one can be made.
  const TRY_MS = 8000; // For a new direct way.
  const MEND_MS = 300; // Both lines often break one after the other.
  const MEND_AGAIN_MS = [2000, 5000, 10000, 20000, 30000];
  const JUST_HEARD_MS = 2000;
  const BETTER_MS = [5000, 60000, 300000]; // When to look for a direct way while files go through the server.
  const STUCK_MS = 15000; // Without a word the line to the server may be dead.
  const STILL_MS = 20000;
  const FRESH_MS = 10000;
  // What the server lets the two say to each other, as it comes in and as it goes out. Whoever says more is
  // sent away, so a new way is only tried while there is plenty left.
  const TALK_BYTES = 128 * KiB;
  const TALK_AGAIN_MS = 300000;
  const TRY_BYTES = 32 * KiB; // A direct way takes about 15 of it, and again what gets lost.
  // Four digits are only safe when nobody can try again and again until they happen to agree.
  const MAX_TRIES = 3;

  /* ---- Bytes and text. Not every app has TextDecoder. ---- */
  function concat(...parts) {
    const result = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
    let offset = 0;
    for (const part of parts) {
      result.set(part, offset);
      offset += part.length;
    }
    return result;
  }

  function utf8(text) {
    const bytes = [];
    for (const character of text) {
      let code = character.codePointAt(0);
      if (code >= 0xd800 && code <= 0xdfff) code = 0xfffd;
      if (code < 0x80) bytes.push(code);
      else if (code < 0x800) bytes.push(0xc0 | (code >> 6), 0x80 | (code & 63));
      else if (code < 0x10000) bytes.push(0xe0 | (code >> 12), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63));
      else bytes.push(0xf0 | (code >> 18), 0x80 | ((code >> 12) & 63), 0x80 | ((code >> 6) & 63), 0x80 | (code & 63));
    }
    return Uint8Array.from(bytes);
  }

  /** Throws for anything that is not proper UTF-8. */
  function fromUtf8(bytes) {
    let text = "";
    for (let index = 0; index < bytes.length;) {
      const first = bytes[index++];
      const more = first < 0x80 ? 0 : first >= 0xc2 && first < 0xe0 ? 1 : first >= 0xe0 && first < 0xf0 ? 2 : first >= 0xf0 && first < 0xf5 ? 3 : -1;
      let code = more === 0 ? first : first & (0x3f >> more);
      for (let count = 0; count < more; count++) {
        const next = bytes[index++];
        if ((next & 0xc0) !== 0x80) throw new Error("Not UTF-8");
        code = (code << 6) | (next & 63);
      }
      if (more < 0 || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff) || (more === 2 && code < 0x800) || (more === 3 && code < 0x10000)) {
        throw new Error("Not UTF-8");
      }
      text += String.fromCodePoint(code);
    }
    return text;
  }

  const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
  function toBase64Url(bytes) {
    let text = "";
    for (let index = 0; index < bytes.length; index += 3) {
      const left = bytes.length - index;
      const value = (bytes[index] << 16) | ((left > 1 ? bytes[index + 1] : 0) << 8) | (left > 2 ? bytes[index + 2] : 0);
      text += LETTERS[value >> 18] + LETTERS[(value >> 12) & 63];
      if (left > 1) text += LETTERS[(value >> 6) & 63];
      if (left > 2) text += LETTERS[value & 63];
    }
    return text;
  }

  /** Throws for anything else, and for another length when one is given. */
  function fromBase64Url(text, length) {
    if (typeof text !== "string" || !/^[\w-]*$/.test(text) || text.length % 4 === 1) throw new Error("Not base64url");
    const bytes = new Uint8Array(Math.floor((text.length * 3) / 4));
    let value = 0;
    let bits = 0;
    let index = 0;
    for (const letter of text) {
      value = ((value << 6) | LETTERS.indexOf(letter)) & 0xffff;
      bits += 6;
      if (bits >= 8) {
        bits -= 8;
        bytes[index++] = value >> bits;
      }
    }
    if (length !== undefined && bytes.length !== length) throw new Error("Wrong length");
    return bytes;
  }
  const isSame = (one, other) => one.length === other.length && one.every((byte, index) => byte === other[index]);

  /* ---- The link and the code to scan ---- */
  const makeLink = (server, id, secret) => `${server}/share#1,${id},${toBase64Url(secret)}`;

  /** What stands in a link of this kind: {server, id, secret}, or null. The server is "" for the part after the # alone. */
  function readLink(text) {
    const match = /^(?:(https?:\/\/[^\s#?"'<>\\]+)\/share)?#1,([\w-]{22}),([\w-]{43})$/.exec(String(text).trim());
    return match && { server: match[1] || "", id: match[2], secret: fromBase64Url(match[3], 32) };
  }

  /** Six digits, also with spaces between them, or null. */
  function readCode(text) {
    const digits = String(text).replace(/[\s.-]/g, "");
    return /^[0-9]{6}$/.test(digits) ? digits : null;
  }

  /* ---- Names from the other side ---- */
  // Control characters, and those that change the direction of the text or cannot be seen.
  const UNSEEN = /[\u0000-\u001f\u007f-\u009f\u00ad\u061c\u180e\u200b\u200e\u200f\u2028-\u202e\u2060-\u206f\ufeff\ufff9-\ufffb]/g;
  const KINDS = ["browser", "android", "windows", "mac", "linux"];

  function cut(text, length) {
    const characters = Array.from(text);
    return characters.length > length ? characters.slice(0, length).join("") : text;
  }
  const cleanName = (name) => cut(typeof name === "string" ? name.replace(UNSEEN, "").trim() : "", 40).trim();

  /** A name that is safe to save: no folders, nothing hidden unless keepsDots, nothing a computer treats specially. */
  function cleanFileName(name, length = 120, keepsDots = false) {
    let clean = String(name).replace(UNSEEN, "").split(/[\\/]/).pop();
    clean = clean.replace(/[<>:"|?*]/g, "_").replace(keepsDots ? /^\s+|[\s.]+$/g : /^[\s.]+|[\s.]+$/g, "");
    if (/^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)/i.test(clean)) clean = `_${clean}`;
    const dot = clean.lastIndexOf(".");
    const ending = dot > 0 && clean.length - dot <= 12 ? clean.slice(dot) : "";
    clean = cut(clean.slice(0, clean.length - ending.length), length - ending.length).trim() + ending;
    return clean || "file";
  }

  /* ---- Paths of the files in a folder, see docs/v1/NEXT3.md, section 3 ---- */
  const isClutter = (name) => /^(\.DS_Store|Thumbs\.db|desktop\.ini)$/i.test(name); // Made by computers, wanted by nobody.
  // Two names that some systems take for the same. Stricter than arePaths, so that no disk loses one of them.
  const alike = (path) => path.normalize("NFC").toLowerCase().toUpperCase().toLowerCase();

  /** Whether another device may send these paths. Anything else is no accident, so nothing is repaired. */
  function arePaths(paths) {
    const files = new Set();
    const folders = new Set();
    for (const path of paths) {
      if (typeof path !== "string" || path !== path.normalize("NFC") || /[\u0000-\u001f\u007f\\\ud800-\udfff]/u.test(path)) return false;
      if (/^[a-z]:/i.test(path) || utf8(path).length > MAX_PATH_BYTES) return false;
      const parts = path.split("/");
      if (parts.length > MAX_PATH_PARTS || parts.some((part) => part === "" || part === "." || part === "..")) return false;
      const key = path.toLowerCase(); // Straße.txt and Strasse.txt are two names, as in the apps.
      if (files.has(key)) return false;
      files.add(key);
      for (let end = key.indexOf("/"); end > 0; end = key.indexOf("/", end + 1)) folders.add(key.slice(0, end));
    }
    for (const key of files) if (folders.has(key)) return false;
    return true;
  }

  /** One part of a path with the rules for file names, short enough for every disk. It keeps the dots it begins with. */
  function cleanPart(part) {
    let length = 120;
    let clean = cleanFileName(part.normalize("NFC").replace(/[\\/]/g, "_"), length, true);
    while (utf8(clean).length > 240) clean = cleanFileName(clean, length -= 20, true);
    return clean;
  }

  /** The same paths as every device can save them, each one once: two that become the same get a number. */
  function cleanPaths(paths) {
    const split = paths.map((path) => String(path).split("/").filter((part) => part !== "").map(cleanPart));
    const taken = new Set();
    // The last number that each name got. Counted from 1 each time, thousands of them would stop the page for minutes.
    const numbers = new Map();
    for (const parts of split) {
      let folder = "";
      for (const part of parts.slice(0, -1)) taken.add(alike(folder += `${part}/`).slice(0, -1));
    }
    return split.map((parts) => {
      const folder = parts.slice(0, -1).map((part) => `${part}/`).join("");
      const name = parts.length ? parts[parts.length - 1] : "file";
      const dot = name.lastIndexOf(".");
      const [stem, ending] = dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, ""];
      let path = folder + name;
      const wanted = alike(path);
      let number = numbers.get(wanted) || 0;
      while (taken.has(alike(path))) path = `${folder}${stem} (${++number})${ending}`;
      numbers.set(wanted, number);
      taken.add(alike(path));
      return path;
    });
  }

  /* ---- Cryptography ---- */
  /** Everything this file needs, made of the browser's crypto.subtle, which only exists on HTTPS and localhost. */
  function webCrypto(source) {
    const { subtle } = source;
    const curve = { name: "ECDH", namedCurve: "P-256" };
    return {
      random: (length) => source.getRandomValues(new Uint8Array(length)),
      sha256: async (bytes) => new Uint8Array(await subtle.digest("SHA-256", bytes)),
      /** {publicKey: 65 bytes, agree(their 65 bytes) -> the 32 bytes of the shared x} */
      async keyPair() {
        const pair = await subtle.generateKey(curve, false, ["deriveBits"]);
        return {
          publicKey: new Uint8Array(await subtle.exportKey("raw", pair.publicKey)),
          async agree(publicKey) {
            const theirs = await subtle.importKey("raw", publicKey, curve, false, []);
            return new Uint8Array(await subtle.deriveBits({ name: "ECDH", public: theirs }, pair.privateKey, 256));
          },
        };
      },
      async hkdf(input, salt, info, length) {
        const key = await subtle.importKey("raw", input, "HKDF", false, ["deriveBits"]);
        return new Uint8Array(await subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt, info }, key, length * 8));
      },
      /** AES-256-GCM. seal gives the ciphertext with the tag behind it, open throws when anything was changed. */
      async cipher(bytes) {
        const key = await subtle.importKey("raw", bytes, "AES-GCM", false, ["encrypt", "decrypt"]);
        return {
          seal: async (nonce, plain) => new Uint8Array(await subtle.encrypt({ name: "AES-GCM", iv: nonce }, key, plain)),
          open: async (nonce, sealed) => new Uint8Array(await subtle.decrypt({ name: "AES-GCM", iv: nonce }, key, sealed)),
        };
      },
    };
  }

  /**
   * The number both people compare, and the four keys. shared is the result of agree(). relayAgain gives the
   * key for the second, third… time that records go through the server: each time they are counted from 0, and
   * no count may ever meet the same key twice.
   */
  async function deriveKeys(crypto, { shared, secret, hostKey, guestKey, hostNonce, guestNonce }) {
    const salt = await crypto.sha256(concat(utf8("clipcascade share v1"), hostKey, guestKey, hostNonce, guestNonce));
    const rootKey = await crypto.hkdf(concat(shared, secret), salt, utf8("root"), 32);
    const derive = (info, length) => crypto.hkdf(rootKey, salt, utf8(info), length);
    const first = await derive("number", 4);
    const value = ((first[0] << 24) | (first[1] << 16) | (first[2] << 8) | first[3]) >>> 0;
    return {
      number: String(value % 10000).padStart(4, "0"),
      signal: { host: await derive("signal host", 32), guest: await derive("signal guest", 32) },
      relay: { host: await derive("relay host", 32), guest: await derive("relay guest", 32) },
      relayAgain: (side, turn) => derive(`relay ${side} ${turn}`, 32),
    };
  }

  /** Numbered messages in one direction through the server. */
  class SealedMessages {
    constructor(crypto, cipher) {
      this.crypto = crypto;
      this.cipher = cipher;
      this.count = 0;
    }
    async seal(message) {
      const nonce = this.crypto.random(12);
      const plain = utf8(JSON.stringify({ ...message, n: ++this.count }));
      return { sealed: toBase64Url(concat(nonce, await this.cipher.seal(nonce, plain))) };
    }
    /** Throws for a message that was changed, repeated or left out. */
    async open(body) {
      const bytes = fromBase64Url(body && body.sealed);
      const message = JSON.parse(fromUtf8(await this.cipher.open(bytes.subarray(0, 12), bytes.subarray(12))));
      if (!message || message.n !== this.count + 1) throw new Error("Not the next message");
      this.count++;
      return message;
    }
  }

  /** Records in one direction through the server. The count is the nonce, so none can be changed, repeated or left out. */
  class RelayRecords {
    constructor(cipher) {
      this.cipher = cipher;
      this.count = 0;
    }
    nonce() {
      const nonce = new Uint8Array(12);
      const view = new DataView(nonce.buffer);
      view.setUint32(4, Math.floor(this.count / 0x100000000));
      view.setUint32(8, this.count >>> 0);
      this.count++;
      return nonce;
    }
    seal(record) { return this.cipher.seal(this.nonce(), record); }
    open(sealed) { return this.cipher.open(this.nonce(), sealed); }
  }

  /* ---- Records ---- */
  const jsonRecord = (message) => concat(Uint8Array.of(1), utf8(JSON.stringify(message)));
  function dataRecord(t, bytes) {
    const record = new Uint8Array(5 + bytes.length);
    record[0] = 2;
    new DataView(record.buffer).setUint32(1, t);
    record.set(bytes, 5);
    return record;
  }
  /** {message} or {t, data}. Throws for anything else. */
  function readRecord(record) {
    if (record[0] === 1 && record.length <= 1 + JSON_BYTES) {
      const message = JSON.parse(fromUtf8(record.subarray(1)));
      if (message && typeof message.op === "string") return { message };
    } else if (record[0] === 2 && record.length > 5 && record.length <= 5 + DATA_BYTES) {
      return { t: new DataView(record.buffer, record.byteOffset).getUint32(1), data: record.subarray(5) };
    }
    throw new Error("Not a record");
  }

  function readFiles(files) {
    if (!Array.isArray(files) || files.length < 1 || files.length > MAX_FILES) throw new Error("Not a list of files");
    const read = files.map((file) => {
      if (!file || typeof file.name !== "string" || !Number.isSafeInteger(file.size) || file.size < 0) throw new Error("Not a file");
      return { name: cleanFileName(file.name), size: file.size, type: typeof file.type === "string" ? cut(file.type.replace(UNSEEN, ""), 100) : "" };
    });
    if (!Number.isSafeInteger(sizeOf(read))) throw new Error("Too large");
    return read;
  }
  const sizeOf = (files) => files.reduce((sum, file) => sum + file.size, 0);

  function readList(list) {
    const { count, bytes, name, folders } = list;
    const isCount = (value, most) => Number.isSafeInteger(value) && value >= 1 && value <= most;
    if (!isCount(count, MAX_FOLDER_FILES) || !isCount(folders, count) || !Number.isSafeInteger(bytes) || bytes < 0 || typeof name !== "string") {
      throw new Error("Not a folder");
    }
    return { count, bytes, name: cleanPart(name), folders };
  }

  /** What is in a folder, in as many messages as it takes. */
  function listRecords(t, files, most = JSON_BYTES - 100) {
    const records = [];
    let entries = [];
    let bytes = 0;
    const flush = () => {
      records.push(jsonRecord({ op: "list", t, part: records.length, files: entries }));
      entries = [];
      bytes = 0;
    };
    for (const { path, size } of files) {
      const length = utf8(JSON.stringify([path, size])).length + 1;
      if (bytes + length > most && entries.length > 0) flush();
      entries.push([path, size]);
      bytes += length;
    }
    flush();
    return records;
  }

  /** The offer with names as long as they fit. Only 200 files with very long names need shorter ones. */
  function offerRecord(t, files) {
    for (const length of [120, 80, 50, 25]) {
      const list = files.map(({ name, size, type }) => ({ name: cleanFileName(name, length), size, type: length > 50 && type ? cut(String(type), 100) : "" }));
      const record = jsonRecord({ op: "offer", t, files: list });
      if (record.length <= 1 + JSON_BYTES) return record;
    }
    throw new ShareProblem("tooManyFiles");
  }

  /** What a transfer uses up of the server's limit, a little more rather than less. */
  const relayCost = (files) => relayCostOf(sizeOf(files), files.length);
  function relayCostOf(total, count, listBytes = 0) {
    return total + Math.ceil(total / DATA_BYTES + count) * (5 + RELAY_TAG)
      + (Math.ceil(total / ANSWER_BYTES) + count + 6) * SMALLEST_RELAY_COST + count * 300 + listBytes;
  }
  /** The same for what is left of one. */
  function costOf({ total, moved, list, count, listed }) {
    return relayCostOf(total, count, list ? Math.max(count * 128, (listed || []).reduce((sum, one) => sum + one.length + RELAY_TAG, 0)) : 0) - moved;
  }

  /** An error with a reason that a page can turn into a sentence. */
  class ShareProblem extends Error {
    constructor(reason, detail = {}) {
      super(reason);
      this.reason = reason;
      this.detail = detail;
    }
  }

  const USED_UP = ["day", "month"];
  const WAITS = ["wrong", "joins", "paused", "traffic"]; // Why the server lets nobody in for a while.
  const TOGETHER = ["greeting", "asking", "confirming", "linking"]; // With somebody, but not connected yet.
  const isActive = (transfer) => transfer !== null && ["offered", "moving", "finishing"].includes(transfer.status);

  /* ---- One visit to the Share page, from the code to the end ---- */
  class Session {
    constructor(options) {
      this.options = options;
      this.isHost = options.role === "host";
      this.crypto = options.crypto;
      this.clock = options.clock || { setTimeout: (run, ms) => setTimeout(run, ms), clearTimeout: (timer) => clearTimeout(timer) };
      this.time = () => (this.clock.time ? this.clock.time() : Date.now());
      this.phase = "connecting";
      this.way = null;
      this.room = null;
      this.other = null; // {name, kind}
      this.number = null;
      this.asks = false; // Whether the person has to say if the other device shows the same number.
      this.isTyped = false; // Whether the guest typed digits. Then both have to answer.
      this.agreedThere = false; // Whether the other side has said yes, or does not need to.
      this.notice = null; // Why there is a new code.
      this.isOffline = false; // While waiting: there is no line to the server right now.
      this.isAway = false; // The other device has its page or app closed or asleep right now.
      this.isBroken = false; // The two were connected and there is no way between them right now.
      this.ending = null;
      this.usedUp = null; // "day" or "month" when that is why nothing goes through the server.
      this.relayLimit = 0;
      this.relayUsed = 0;

      this.tries = options.tries || { count: 0 };
      this.exchanged = false; // Whether this side has said enough for the other to know the number.
      this.resume = null; // With this the host gets the same room again on another line.
      this.holds = null; // With this one comes back to the other device on another line. Null when one of the two or the server cannot.
      this.holdMs = HOLD_MS;
      this.keeps = false; // Whether the server keeps the place also after the two are connected.
      this.theirs = []; // What the app over there can do, see CAN.
      this.returns = 0;
      this.used = null; // The room in which somebody came.
      this.said = []; // What went to the other device, in case it gets lost with a line. Later all of it is sealed.
      this.heard = 0; // How many of its messages have come.
      this.sayAgain = false; // After a new line: whether it may ask once for what got lost,
      this.hasGap = false; // and whether something of its own may be missing here.
      this.steps = new Map(); // What the other device has only so much time for: name -> {ms, run}.

      this.timers = new Map();
      this.sleepers = new Set();
      this.inbox = Promise.resolve(); // What arrives is dealt with one after another.
      this.outbox = Promise.resolve();
      this.inboxBytes = 0;

      this.lane = null; // The way in use, or the last one: a link, see openDirect(), or one turn through the server.
      this.trying = null; // A direct way that is being made.
      this.direct = null; // The one that is open.
      this.lastTry = 0;
      this.ice = { number: 1, early: [], count: 0 }; // Addresses that came before the description they belong to.
      this.triedDirect = false; // Since there was no way any more.
      this.silentTry = false; // The last try got no answer at all, so another one would only cost traffic.
      this.mends = 0;
      this.hasDirect = true; // False once one of the two turned out to have no WebRTC.
      this.betterTries = 0;
      this.relayTurn = 0;
      this.nextRelay = null; // Host: a turn that the guest has not confirmed yet.
      this.isRelayOpen = false; // Whether what comes through the server now belongs to the current turn.
      this.strayBytes = 0; // What came through it since the last way was opened, and belonged to none.
      this.talk = { left: TALK_BYTES, at: this.time() };
      this.heardAt = this.time();

      this.sending = null; // The current or last transfer in each direction.
      this.receiving = null;
      this.lastSent = this.isHost ? 0 : -1;
      this.lastReceived = this.isHost ? -1 : 0;
      this.texts = new Map(); // Sent, but not yet seen.
      this.lastText = 0;
      this.lastTextSeen = 0;
    }

    /* ---- For whoever uses this ---- */
    /**
     * phase, in order: connecting, waiting (host: shows room.code and room.link), greeting, then
     * asking (host) or confirming (guest), both with the number, linking, ready, ended.
     * While asks is true this person has to answer with approve() or reject(). While isBroken is true two
     * that are ready wait for the network, and everything goes on by itself afterwards.
     */
    get state() {
      const { phase, way, room, other, number, asks, isTyped, notice, ending, isOffline, isAway, isBroken } = this;
      return {
        phase, way, room, other, number, asks, isTyped, notice, ending, isOffline, isAway, isBroken,
        takesFolders: this.can("folders"), tries: this.tries.count, relayLeft: this.relayLeft(),
      };
    }

    start() {
      if (this.tries.count >= MAX_TRIES) this.end("tries");
      else this.connect();
    }

    connect() {
      this.stopTimer("return");
      this.hangUp();
      let socket;
      try {
        socket = this.options.openSocket();
      } catch (error) {
        if (this.phase === "waiting" || this.isHeld) this.returnLater();
        else this.end("unreachable");
        return;
      }
      this.socket = socket;
      let opened = false;
      // What came on a line that has been given up since then does not count.
      const own = (job, bytes) => this.receive(() => { if (this.socket === socket) return job(); }, bytes);
      socket.binaryType = "arraybuffer";
      socket.onopen = () => {
        opened = true;
        this.toServer(this.isHost ? this.hosting() : this.joining());
      };
      socket.onmessage = ({ data }) => {
        if (this.socket === socket) this.heardAt = this.time();
        if (typeof data !== "string") {
          const bytes = new Uint8Array(data);
          own(() => this.onRelayed(bytes), bytes.length);
          return;
        }
        own(() => this.onServer(JSON.parse(data)), data.length);
      };
      socket.onerror = () => {}; // onclose follows.
      socket.onclose = ({ code } = {}) => own(() => this.onSocketClosed(opened, code));
      this.changed();
    }
    // Servers and apps that do not know "holds" leave it aside.
    hosting() {
      const resume = this.isHeld ? { resume: this.holds, paired: true } : this.resume ? { resume: this.resume } : {};
      return { type: "HOST", version: VERSION, holds: true, stays: true, ...resume };
    }
    joining() {
      const { id, code } = this.options.join;
      return { type: "JOIN", version: VERSION, holds: true, stays: true, ...(this.isHeld ? { resume: this.holds } : id ? { id } : { code }) };
    }

    /** Whether the server keeps the place of this one beside the other device when its line breaks. */
    get isHeld() { return this.holds !== null && (TOGETHER.includes(this.phase) || this.stays); }
    /** The same once they are connected. */
    get stays() { return this.phase === "ready" && this.holds !== null && this.keeps && this.can("resume"); }
    can(what) { return this.theirs.includes(what); }

    /**
     * For a page or an app that comes back to the front: while it slept, its line may have broken
     * without a word. The code stays the same, and so does the number. isElsewhere: the device is in
     * another network now, so the line is of no use whatever came on it a moment ago.
     */
    refresh(isElsewhere = false) {
      if (this.stays) {
        // Nothing is wrong with a line on which something has just come.
        if (!isElsewhere && !this.isBroken && this.time() - this.heardAt < FRESH_MS) return;
      } else if (!this.isHeld && (this.phase !== "waiting" || !this.resume)) return;
      this.changeLine();
    }
    /** Another line instead of this one, which may be dead without a word. */
    changeLine() {
      if (this.isHeld) this.loseLine();
      this.returns = 0;
      this.connect();
    }

    /** Nothing goes on until there is another line, but nothing is lost either. */
    loseLine() {
      this.isOffline = true;
      this.pauseSteps();
      const name = this.phase === "ready" ? "place" : "back";
      if (!this.timers.has(name)) this.after(name, this.holdMs, () => this.forgetPlace());
      if (this.way === "relay") this.loseWay();
    }
    /** The server has given up the place of this one. A direct way does not need it. */
    forgetPlace() {
      this.holds = null;
      if (this.phase !== "ready" || this.isBroken || this.way === "relay") {
        this.end("lost", { own: true });
        return;
      }
      for (const name of ["place", "return"]) this.stopTimer(name);
      this.isOffline = this.isAway = false;
      this.hangUp();
    }
    returnLater() {
      this.isOffline = true;
      this.after("return", RETURN_MS[Math.min(this.returns++, RETURN_MS.length - 1)], () => this.connect());
      this.changed();
    }

    /** The yes to the number. Only when both have said it, anything about the network is told. */
    approve() {
      if (!this.asks) return;
      this.asks = false;
      if (this.isHost) this.sendSealed({ op: "welcome" });
      if (this.agreedThere) this.link();
      else this.changed();
    }

    /** The no to the number. For the host a new code follows, also when the other one takes too long to answer. */
    reject() {
      this.exchanged = false; // This was no try that nobody has seen.
      if (this.phase === "asking") this.renew(null);
      else if (this.asks) this.end("unverified");
    }

    /** Both have said yes. */
    link() {
      this.phase = "linking";
      this.used = null;
      this.exchanged = false;
      this.tries.count = 0;
      if (this.isHost) {
        this.changed();
        this.tryDirect();
        return;
      }
      if (this.isTyped) this.sendSealed({ op: "agree" });
      this.giveTime("direct", DIRECT_MS + FOLLOW_MS, () => this.end(this.relayLimit === 0 ? "noRoute" : "lost", { usedUp: this.usedUp }));
      this.changed();
    }

    /**
     * For everything that ends with this device or sends it away, whatever the reason is. When that comes
     * after the keys were exchanged and before both have said yes, it counts, except when the person at this
     * screen did it. True when that was once too often: a server in the middle could go on until both sides
     * show the same number.
     */
    isOnceTooOften() {
      if (!this.exchanged) return false;
      this.exchanged = false;
      return ++this.tries.count >= MAX_TRIES;
    }

    /**
     * atOnce: for a page that is being closed, where nothing that takes a moment happens any more. Without the
     * goodbye the server would keep the place, and the other device would wait for minutes.
     */
    leave(atOnce = false) {
      this.exchanged = false; // The person has seen this one.
      if (this.phase === "ready") this.sendRecord(jsonRecord({ op: "bye" }));
      if (atOnce && this.socket) {
        this.toServer({ type: "LEAVE" });
        this.hangUp();
      }
      this.end("self");
    }

    /** Returns the number of the text. Events "seen" or "unseen" follow. */
    sendText(text) {
      this.mustBeReady();
      const length = Array.from(text).length;
      if (length < 1) throw new ShareProblem("empty");
      if (length > MAX_TEXT) throw new ShareProblem("tooLong", { max: MAX_TEXT });
      const id = this.lastText + 1;
      const record = jsonRecord({ op: "text", id, text });
      this.mustFitRelay(record.length + RELAY_TAG);
      this.lastText = id;
      this.texts.set(id, record);
      this.sendRecord(record);
      return id;
    }

    /**
     * Returns the number of the transfer. Events "transfer" follow. With at least one folder among them, each
     * file has a path, and list says how the whole is called: {name, folders: how many}.
     */
    offer(files, list = null) {
      this.mustBeReady();
      if (isActive(this.sending)) throw new ShareProblem("busy");
      if (files.length < 1) throw new ShareProblem("empty");
      if (list && !this.can("folders")) throw new ShareProblem("noFolders");
      const max = list ? MAX_FOLDER_FILES : MAX_FILES;
      if (files.length > max) throw new ShareProblem(list ? "folderTooLarge" : "tooManyFiles", { max });
      const t = this.lastSent + 2;
      const transfer = {
        t, direction: "out", status: "offered", by: null, reason: null, total: sizeOf(files), sent: 0, moved: 0, count: files.length, finished: 0,
        list: null, isPaused: this.isBroken, sources: files, listed: null, run: Promise.resolve(),
        files: files.map((file) => ({ name: cleanFileName(file.name), size: file.size, type: file.type || "" })),
      };
      if (list) {
        const paths = cleanPaths(files.map(({ path, name }) => path || name));
        if (!arePaths(paths)) throw new ShareProblem("badPaths");
        transfer.files = files.map(({ size }, index) => ({ name: paths[index].split("/").pop(), path: paths[index], size, type: "" }));
        transfer.list = { count: files.length, bytes: transfer.total, name: cleanPart(list.name), folders: list.folders };
        transfer.listed = listRecords(t, transfer.files);
        transfer.offer = jsonRecord({ op: "offer", t, list: transfer.list });
      } else transfer.offer = offerRecord(t, files);
      this.mustFitRelay(costOf(transfer));
      this.lastSent = t;
      this.sending = transfer;
      this.sendRecord(transfer.offer);
      this.tellTransfer(transfer);
      return t;
    }

    accept(t, sink) {
      const transfer = this.receiving;
      if (!isActive(transfer) || transfer.t !== t || transfer.status !== "offered") return false;
      transfer.sink = sink;
      transfer.status = "moving";
      this.sendRecord(jsonRecord({ op: "accept", t }));
      this.tellTransfer(transfer);
      return true;
    }

    decline(t) {
      const transfer = this.receiving;
      if (!isActive(transfer) || transfer.t !== t || transfer.status !== "offered") return;
      this.sendRecord(jsonRecord({ op: "decline", t }));
      this.finish(transfer, "declined", "me");
    }

    /** Stops a transfer in either direction. */
    cancel(t) {
      const transfer = [this.sending, this.receiving].find((one) => isActive(one) && one.t === t);
      if (transfer) this.stop(transfer, "cancelled", "user");
    }

    mustBeReady() {
      if (this.phase !== "ready") throw new ShareProblem("notReady");
    }
    mustFitRelay(cost) {
      const left = this.relayLeft();
      if (left !== null && cost > left) throw new ShareProblem("overLimit", { left });
    }

    /** How much still fits through the server. Null when there is no limit or the server is not in between. */
    relayLeft() {
      if (this.way !== "relay" || this.relayLimit < 0) return null;
      const allowed = this.relayLimit + Math.floor(this.relayLimit / 1000) + 64 * KiB;
      const reserved = [this.sending, this.receiving].filter((one) => isActive(one) && !one.isTooLarge).reduce((sum, one) => sum + costOf(one), 0);
      return Math.max(0, allowed - this.relayUsed - reserved);
    }

    /**
     * What the listener gets: {type: "state", state}, {type: "transfer", transfer},
     * {type: "text", id, text} for one that came, {type: "seen", id} and {type: "unseen", id} for one that went.
     */
    tell(event) {
      this.options.listener(event);
    }
    changed() { this.tell({ type: "state", state: this.state }); }
    /**
     * kept: whether the files of a transfer that is done are certainly saved. list: {count, bytes, name, folders}
     * for a folder, whose files are only known after the yes. finished: how many files are through.
     */
    tellTransfer({ t, direction, status, by, reason, total, moved, files, list, finished, isPaused, isTooLarge = false, kept = false }) {
      this.tell({ type: "transfer", transfer: { t, direction, status, by, reason, total, moved, files, list, finished, isPaused, isTooLarge, kept } });
    }

    /* ---- Time and order ---- */
    after(name, ms, run) {
      this.stopTimer(name);
      this.timers.set(name, this.clock.setTimeout(() => {
        this.timers.delete(name);
        this.steps.delete(name);
        run();
      }, ms));
    }
    stopTimer(name) {
      if (this.timers.has(name)) this.clock.clearTimeout(this.timers.get(name));
      this.timers.delete(name);
      this.steps.delete(name);
    }

    /** Time for the other device to do something. It stands still while one of the two has no line. */
    giveTime(name, ms, run) {
      this.stopTimer(name);
      const start = () => this.after(name, ms, run);
      if (!this.isAway && !this.isOffline) start();
      this.steps.set(name, start);
    }
    pauseSteps() {
      for (const [name, start] of [...this.steps]) {
        this.stopTimer(name);
        this.steps.set(name, start);
      }
    }
    goOnWithSteps() {
      for (const [name, start] of [...this.steps]) {
        start();
        this.steps.set(name, start);
      }
    }

    /** Waits for wake(), and for the time that is given at most. */
    sleep(ms) {
      return new Promise((resolve) => {
        const wake = () => {
          this.clock.clearTimeout(timer);
          this.sleepers.delete(wake);
          resolve();
        };
        const timer = this.clock.setTimeout(wake, ms);
        this.sleepers.add(wake);
      });
    }
    wake() { for (const wake of [...this.sleepers]) wake(); }

    receive(job, bytes = 0) {
      this.inboxBytes += bytes;
      if (this.inboxBytes > 2 * DIRECT_WINDOW) { // Nobody who keeps to the rules sends this much ahead.
        this.end("broken");
        return;
      }
      this.inbox = this.inbox.then(async () => {
        this.inboxBytes -= bytes;
        if (this.phase !== "ended") await job();
      }).catch((error) => this.onBroken(error));
    }

    /** Something arrived that must not. Before the yes that only costs the visitor the place. */
    onBroken(error) {
      if (this.phase === "ended") return;
      if (this.isHost && (this.phase === "greeting" || this.phase === "asking")) this.renew("broken");
      else this.end("broken", { error });
    }

    /* ---- The server ---- */
    hangUp() {
      const { socket } = this;
      this.socket = null;
      if (!socket) return;
      socket.onopen = socket.onmessage = socket.onclose = null;
      try {
        socket.close();
      } catch (error) {
        // Closed already.
      }
    }
    toServer(message) {
      try {
        this.socket.send(typeof message === "object" && !(message instanceof Uint8Array) ? JSON.stringify(message) : message);
      } catch (error) {
        // onclose tells what happened.
      }
    }

    /** In the order of the calls, although sealing takes time. */
    send(make) {
      this.outbox = this.outbox.then(async () => {
        if (!this.socket) return;
        const message = await make();
        if (message && this.socket) this.toServer(message);
      }).catch((error) => this.onBroken(error));
    }
    sendSealed(message) { this.say(() => this.signalOut.seal(message)); }

    /** To the other device, now or when both have a line again. Sealed once, and the same bytes every time. */
    say(make) {
      this.outbox = this.outbox.then(async () => {
        const body = await make();
        this.said.push(body);
        // Before the other one has said how much it got, it could not tell this from what is missing.
        if (!this.isOffline && !this.isAway && !this.sayAgain) this.pass(this.said.length);
      }).catch((error) => this.onBroken(error));
    }
    pass(i) {
      if (!this.socket) return;
      const body = this.said[i - 1];
      this.spend(body);
      this.toServer({ type: "SIGNAL", ...(this.holds ? { i } : {}), body });
    }
    /** Counts like the server what the two say to each other. */
    spend(body) {
      const now = this.time();
      const { left, at } = this.talk;
      const more = this.keeps ? (Math.max(0, now - at) / TALK_AGAIN_MS) * TALK_BYTES : 0;
      this.talk = { at: now, left: Math.min(TALK_BYTES, left + more) - (body ? 2 * (JSON.stringify(body).length + 60) : 0) };
      return this.talk.left;
    }

    /** One of the two is on another line. Each tells the other how much has come, and hears the rest again. */
    onBack({ relayLimitBytes, usedUp, relayedBytes, signalsLeft }) {
      this.setLimit(relayLimitBytes, usedUp);
      const wasMine = this.isOffline;
      if (Number.isSafeInteger(relayedBytes) && relayedBytes >= 0) this.relayUsed = relayedBytes;
      this.togetherAgain();
      this.sayAgain = this.hasGap = true;
      if (Number.isSafeInteger(signalsLeft)) this.talk = { left: signalsLeft, at: this.time() }; // It has counted what got lost, too.
      const got = { op: "got", count: this.heard };
      this.spend(got);
      this.toServer({ type: "SIGNAL", body: got });
      // What went through the server until now may have holes.
      const wasStarting = this.nextRelay !== null;
      this.isRelayOpen = false;
      this.nextRelay = null;
      if (this.phase === "ready") {
        if (this.way === "relay") this.loseWay();
        this.betterTries = 0;
        this.silentTry = false;
        // The one who is back may have another address now. An offer that it has not answered is still good.
        const isStillGood = this.trying && !this.trying.isDescribed && !wasMine;
        if (this.isBroken && !isStillGood) {
          this.triedDirect = this.way === "relay";
          this.mends = 0;
          this.mendSoon();
        }
      } else if (wasStarting) this.beginRelay();
      this.changed();
    }
    onGot({ count }) {
      if (!this.sayAgain || !Number.isSafeInteger(count) || count < 0) return;
      this.sayAgain = false;
      this.outbox = this.outbox.then(() => { for (let i = count + 1; i <= this.said.length; i++) this.pass(i); });
    }
    togetherAgain() {
      for (const name of ["back", "away", "place"]) this.stopTimer(name);
      this.returns = 0;
      this.isOffline = this.isAway = false;
      this.goOnWithSteps();
    }
    setLimit(bytes, usedUp) {
      this.relayLimit = Number.isSafeInteger(bytes) ? bytes : 0;
      this.usedUp = USED_UP.includes(usedUp) ? usedUp : null;
    }

    async onServer(frame) {
      switch (frame.type) {
        case "ROOM":
          if (!this.isHost) return;
          if (this.phase === "ready") {
            this.toServer({ type: "LEAVE" });
            this.forgetPlace();
          } else if (this.isHeld && this.isOffline) this.onRoomInstead(frame);
          else if (["connecting", "renewing", "waiting"].includes(this.phase)) this.onRoom(frame);
          break;
        case "PEER":
          // A guest gets it again when the host was away and did not hear the first words.
          if (this.isHost ? this.phase !== "waiting" : this.phase !== "connecting" && !(this.phase === "greeting" && this.step === "key")) return;
          this.setLimit(frame.relayLimitBytes, frame.usedUp);
          this.togetherAgain();
          this.holds = typeof frame.resume === "string" ? frame.resume : null;
          this.keeps = this.holds !== null && Number.isSafeInteger(frame.seconds) && frame.seconds > 0 && frame.seconds <= 600;
          this.holdMs = this.keeps ? frame.seconds * 1000 : HOLD_MS;
          this.said = [];
          this.heard = 0;
          this.notice = null;
          this.stopTimer("expired");
          this.phase = "greeting";
          if (this.isHost) {
            this.secret = this.room.secret;
            this.step = "hello";
            this.giveTime("answer", ANSWER_MS, () => this.renew("silent"));
          } else await this.sayHello();
          this.used = this.room; // The code is used up, unless this guest never says a word.
          this.room = null;
          this.changed();
          break;
        case "BACK":
          if (this.isHeld) this.onBack(frame);
          break;
        case "AWAY":
          if (this.isHeld) return this.waitForOther(frame.seconds);
          if (this.phase === "ready") return this.onLeft({}); // Nobody comes back to this.
          if (this.isHost || (this.phase !== "connecting" && this.phase !== "greeting") || this.exchanged) return;
          this.phase = "connecting";
          this.isAway = true;
          this.changed();
          break;
        case "SIGNAL":
          this.spend(frame.body);
          this.silentTry = false;
          if (this.holds && frame.body && frame.body.op === "got") return this.onGot(frame.body);
          if (this.holds && Number.isSafeInteger(frame.i) && frame.i !== this.heard + 1) {
            // Heard already, or something before it got lost with a line and comes again together with it.
            if (frame.i <= this.heard || this.hasGap) return;
            throw new Error("Something is missing");
          }
          this.hasGap = false;
          this.heard++;
          return this.onSignal(frame.body);
        case "NO_ROOM":
          // Back too late: the other device has been told that this one is gone.
          if (this.phase === "ready") return this.forgetPlace();
          return this.isHeld && this.isOffline ? this.end("lost", { own: true }) : this.end(frame.away ? "away" : "noRoom");
        case "TOO_MANY":
          if (this.phase === "ready") return this.forgetPlace();
          return this.end("tooMany", { minutes: frame.minutes, why: WAITS.includes(frame.reason) ? frame.reason : "wrong" });
        case "REJECTED": return this.end("rejected");
        case "EXPIRED": return this.end("expired");
        case "RELAY_REFUSED":
          this.relayLimit = 0;
          if (this.phase === "ready" && this.can("resume") && (this.way === "direct" || this.isBroken)) return; // Said to what was still on its way.
          return this.end("relayUsed", { usedUp: USED_UP.includes(frame.usedUp) ? frame.usedUp : null });
        case "LEFT": return this.onLeft(frame);
        default: // Not for this version.
      }
    }

    /** A new room, or the one from before after the line to the server broke. */
    onRoom({ code, id, resume, expiresInSeconds }) {
      const isSame = this.phase === "waiting" && this.room.id === id;
      if (this.phase === "waiting" && !isSame) this.notice = "replaced"; // The old code does not work any more.
      this.resume = typeof resume === "string" ? resume : null; // Older servers forget the room at once.
      this.returns = 0;
      this.isOffline = false;
      this.stopTimer("return");
      // The server says so too, but perhaps there is no line to it at that moment.
      this.after("expired", (expiresInSeconds + 5) * 1000, () => this.end("expired"));
      if (!isSame) this.room = { code, id, secret: this.crypto.random(32), expiresInSeconds };
      this.phase = "waiting";
      this.changed();
    }

    /** The other device has no line right now. Nothing it has said or shown changes. */
    waitForOther(seconds) {
      for (const name of ["back", "place"]) this.stopTimer(name);
      this.returns = 0;
      this.isOffline = false;
      this.isAway = true;
      this.pauseSteps();
      if (this.phase === "ready") {
        if (this.way === "relay") this.loseWay();
        this.changed();
        return;
      }
      const ms = Number.isSafeInteger(seconds) && seconds > 0 && seconds <= 600 ? seconds * 1000 : HOLD_MS;
      // The server says so itself, and sooner.
      this.after("away", ms + HOLD_MORE_MS, () => (this.isHost ? this.renew("left") : this.end("left")));
      this.changed();
    }

    /** The server has given up the place beside the guest, because this one was away for too long. */
    onRoomInstead(frame) {
      const { used } = this;
      const isSame = used !== null && used.id === frame.id;
      const isUsable = isSame && !this.exchanged;
      this.isOffline = false;
      if (isSame && !isUsable) { // Somebody has met the secret of this code.
        this.toServer({ type: "LEAVE" });
        this.renew("late", { type: "HOST", version: VERSION, holds: true });
        return;
      }
      if (!this.forgetGuest("late", { own: true })) return;
      if (isUsable) {
        this.room = used;
        this.phase = "waiting";
        this.notice = null;
      }
      this.onRoom(frame);
    }

    /** away: it had no line for too long. Otherwise somebody has ended it. */
    onLeft({ away = false }) {
      if (this.phase === "ready" && this.can("resume")) {
        this.holds = null;
        if (this.isBroken || this.way === "relay") return this.end(away ? "lost" : "left");
        if (!away && this.disconnected) return this.end("left");
        this.otherLeft = !away; // Perhaps the channel still works. Without the server there is no other one after it.
        for (const name of ["place", "return"]) this.stopTimer(name);
        this.isOffline = this.isAway = false;
        this.hangUp();
        return;
      }
      if (this.isHost && ["greeting", "asking", "renewing"].includes(this.phase)) {
        this.renew("left", { type: "HOST", version: VERSION, holds: true });
      } else if (this.way === "direct" && this.disconnected) {
        this.end("lost"); // The other side has given up on the lost connection a moment earlier.
      } else if (this.way === "direct") {
        this.otherLeft = true; // Or only its line to the server broke. The channel shows which.
      } else {
        this.end(this.phase === "linking" && this.relayLimit === 0 ? "noRoute" : "left", this.phase === "linking" ? { usedUp: this.usedUp } : {});
      }
    }

    onSocketClosed(opened, code) {
      this.socket = null;
      if (this.way === "direct" && !this.stays) return; // The two do not need the server any more.
      if (this.phase === "waiting" && this.resume) return this.returnLater();
      if (this.isHeld) {
        this.loseLine();
        return this.returnLater();
      }
      if (this.phase !== "connecting" || this.isAway) return this.end("lost", { own: true });
      if (opened || code === 1013 || code === 1008) return this.end(code === 1013 ? "full" : code === 1008 ? "crowded" : "lost", { own: true });
      return this.askWhy();
    }

    /** A page only learns that no line opens, not why. The server says it when it is asked. */
    async askWhy() {
      let info = null;
      try {
        if (this.options.askServer) info = await this.options.askServer();
      } catch (error) {
        // It really does not answer.
      }
      if (this.phase !== "connecting") return;
      const { refuses, minutes } = info || {};
      if (refuses === "full" || refuses === "crowded") this.end(refuses);
      else if (refuses === "often" || refuses === "traffic") {
        this.end("tooMany", { minutes: Number.isSafeInteger(minutes) && minutes > 0 ? minutes : 1, why: refuses === "often" ? "joins" : refuses });
      } else this.end("unreachable");
    }

    /** Sends the guest away. The server answers with a new code, and the old secret is never used again. */
    renew(notice, message = { type: "REJECT" }) {
      const { isOffline } = this;
      if (!this.forgetGuest(notice, notice === "late" ? { own: true } : {})) return;
      if (isOffline) this.connect(); // Without the old place. The server gives it up after a while.
      else this.toServer(message);
      this.changed();
    }

    /** False when that was one too many. Then it is over. */
    forgetGuest(notice, detail) {
      for (const name of ["answer", "direct", "back", "away"]) this.stopTimer(name);
      if (this.isOnceTooOften()) {
        this.end("tries", detail);
        return false;
      }
      this.phase = "renewing";
      this.notice = notice;
      this.asks = this.isAway = this.isOffline = false;
      this.other = this.number = this.keyPair = this.signalIn = this.signalOut = this.holds = this.resume = this.used = null;
      this.theirs = [];
      return true;
    }

    /* ---- Handshake ---- */
    signal(body) { this.say(() => body); }
    introduction() {
      const { name, kind } = this.options.device;
      return { name: cleanName(name), kind, can: CAN };
    }
    meet({ name, kind, can }) {
      this.theirs = Array.isArray(can) ? CAN.filter((one) => can.includes(one)) : []; // Version 3.11.0 does not say.
      const known = KINDS.includes(kind) ? kind : "browser";
      this.other = { name: cleanName(name), kind: known };
    }

    async sayHello() {
      this.keyPair = await this.crypto.keyPair();
      this.nonce = this.crypto.random(32);
      this.secret = this.options.join.secret || null;
      this.isTyped = !this.secret;
      this.step = "key";
      const commit = await this.crypto.sha256(concat(this.keyPair.publicKey, this.nonce));
      this.signal({ op: "hello", commit: toBase64Url(commit), scanned: Boolean(this.secret), ...this.introduction() });
    }

    async onSignal(body) {
      if (["connecting", "renewing", "waiting"].includes(this.phase)) return; // From a guest who is out already.
      if (this.signalIn) return this.onSealed(await this.signalIn.open(body));
      if (!body || body.op !== this.step) throw new Error("Not what comes next");
      if (this.step === "hello") {
        this.commit = fromBase64Url(body.commit, 32);
        this.isTyped = !body.scanned;
        if (this.isTyped) this.secret = null;
        this.meet(body);
        this.keyPair = await this.crypto.keyPair();
        this.nonce = this.crypto.random(32);
        if (this.phase !== "greeting") return;
        this.exchanged = true;
        this.step = "reveal";
        this.giveTime("answer", ANSWER_MS, () => this.renew("silent"));
        this.signal({ op: "key", pub: toBase64Url(this.keyPair.publicKey), nonce: toBase64Url(this.nonce), ...this.introduction() });
        return;
      }
      const theirKey = fromBase64Url(body.pub, 65);
      const theirNonce = fromBase64Url(body.nonce, 32);
      if (this.step === "reveal") {
        this.stopTimer("answer");
        // Whoever chose the key only after seeing ours could have looked for one that gives the same number.
        if (!isSame(await this.crypto.sha256(concat(theirKey, theirNonce)), this.commit)) return this.end("unverified");
      } else {
        this.exchanged = true;
        this.meet(body);
      }
      const [host, guest] = this.isHost ? [[this.keyPair.publicKey, this.nonce], [theirKey, theirNonce]]
        : [[theirKey, theirNonce], [this.keyPair.publicKey, this.nonce]];
      const keys = await deriveKeys(this.crypto, {
        shared: await this.keyPair.agree(theirKey), secret: this.secret || new Uint8Array(32),
        hostKey: host[0], hostNonce: host[1], guestKey: guest[0], guestNonce: guest[1],
      });
      const [mine, theirs] = this.isHost ? ["host", "guest"] : ["guest", "host"];
      const [signalIn, signalOut, relayIn, relayOut] = await Promise.all(
        [keys.signal[theirs], keys.signal[mine], keys.relay[theirs], keys.relay[mine]].map((key) => this.crypto.cipher(key)));
      if (this.phase !== "greeting") return;
      if (!this.isHost) this.signal({ op: "reveal", pub: toBase64Url(this.keyPair.publicKey), nonce: toBase64Url(this.nonce) });
      this.signalIn = new SealedMessages(this.crypto, signalIn);
      this.signalOut = new SealedMessages(this.crypto, signalOut);
      this.firstRelay = { turn: 1, in: new RelayRecords(relayIn), out: new RelayRecords(relayOut) };
      this.relayAgain = async (turn) => ({
        turn, in: new RelayRecords(await this.crypto.cipher(await keys.relayAgain(theirs, turn))),
        out: new RelayRecords(await this.crypto.cipher(await keys.relayAgain(mine, turn))),
      });
      this.keyPair = this.secret = null;
      this.number = keys.number;
      this.phase = this.isHost ? "asking" : "confirming";
      // With digits alone nothing proves to the guest who is there, so both have to compare.
      this.asks = this.isHost || this.isTyped;
      this.agreedThere = this.isHost && !this.isTyped;
      this.changed();
    }

    async onSealed(message) {
      if (this.phase === "confirming" || this.phase === "asking") {
        // The guest answers only after the welcome, so its yes cannot come before the one of the host.
        if (this.agreedThere || message.op !== (this.isHost ? "agree" : "welcome") || (this.isHost && this.asks)) throw new Error("Not yet");
        this.agreedThere = true;
        if (!this.asks) this.link();
        return;
      }
      const isLater = this.can("resume");
      switch (message.op) {
        case "relay": return this.onRelayWord(message);
        case "sdp": case "ice":
          if (this.way !== "relay" || isLater) await this.onDirectMessage(message);
          return;
        case "failed":
          if (!isLater || !this.isHost || !this.trying || this.trying.number !== message.try) return;
          if (message.never === true) this.hasDirect = false;
          this.tryFailed(this.trying);
          return;
        case "again":
          // Not when there is a newer way that it did not know of yet.
          if (!isLater || !this.isHost || message.turn !== this.relayTurn || (this.direct && this.direct.number > message.try)) return;
          this.loseWay();
          return;
        default: // Not for this version.
      }
    }

    /* ---- The way from one device to the other ---- */
    /**
     * A direct way is a link: {number, peer, channel, isDescribed, isOpen}. The first one is made after the
     * yes, later ones with a peer connection of their own when the network has changed. The number goes along
     * with everything that is said about a link after the first.
     */
    async openDirect(number) {
      const peer = this.hasDirect ? this.options.createPeer() : null;
      if (!peer) {
        this.hasDirect = false;
        throw new Error("There is no WebRTC here");
      }
      this.closeTry();
      const link = { number, peer, channel: null, isDescribed: false, isOpen: false };
      this.trying = link;
      const again = number > 1 ? { try: number } : {};
      peer.onicecandidate = ({ candidate }) => {
        if (candidate && this.has(link)) this.sendSealed({ op: "ice", candidate: candidate.toJSON ? candidate.toJSON() : candidate, ...again });
      };
      peer.onconnectionstatechange = () => { if (this.has(link)) this.watchDirect(link, peer.connectionState); };
      if (!this.isHost) {
        peer.ondatachannel = ({ channel }) => {
          if (this.has(link) && !link.channel && channel.label === "clipcascade") this.useChannel(link, channel);
        };
        return link;
      }
      this.giveTime("direct", this.phase === "ready" ? TRY_MS : DIRECT_MS, () => this.tryFailed(link));
      try {
        this.useChannel(link, peer.createDataChannel("clipcascade", { ordered: true }));
        await peer.setLocalDescription(await peer.createOffer());
        if (this.has(link)) this.sendSealed({ op: "sdp", sdp: peer.localDescription.sdp, ...again });
      } catch (error) {
        this.tryFailed(link);
      }
      return link;
    }
    has(link) { return link === this.trying || link === this.direct; }

    async onDirectMessage(message) {
      const number = message.try === undefined ? 1 : message.try;
      if (!Number.isSafeInteger(number) || number < 1 || (number > 1 && !this.can("resume"))) throw new Error("Not a number");
      if (message.op === "ice") return this.onCandidate(number, message.candidate);
      const isNew = !this.isHost && number > this.lastTry;
      const link = this.trying && this.trying.number === number ? this.trying : null;
      if (!isNew && (!link || link.isDescribed)) {
        if (link || (this.direct && this.direct.number === number)) throw new Error("A second description");
        return; // About one that is over.
      }
      if (isNew) this.lastTry = number;
      let peer = link && link.peer;
      try {
        const own = link || await this.openDirect(number);
        own.isDescribed = true;
        ({ peer } = own);
        this.iceFor(number);
        await peer.setRemoteDescription({ type: this.isHost ? "answer" : "offer", sdp: String(message.sdp) });
        if (!this.isHost) {
          await peer.setLocalDescription(await peer.createAnswer());
          if (this.has(own)) this.sendSealed({ op: "sdp", sdp: peer.localDescription.sdp, ...(number > 1 ? { try: number } : {}) });
        }
        if (this.ice.number === number) {
          for (const candidate of this.ice.early) await this.addCandidate(peer, candidate);
          this.ice.early = null;
        }
      } catch (error) {
        if (this.trying && this.trying.peer === peer) {
          if (this.isHost) return this.tryFailed(this.trying);
          this.closeTry();
        }
        // Versions before this one find out when their time is over.
        if (!this.isHost && this.can("resume")) this.sendSealed({ op: "failed", try: number, ...(this.hasDirect ? {} : { never: true }) });
      }
    }
    /** Whatever comes first, the description or an address, begins to collect those of this try. */
    iceFor(number) { if (number > this.ice.number) this.ice = { number, early: [], count: 0 }; }
    async onCandidate(number, candidate) {
      this.iceFor(number);
      if (!candidate || number !== this.ice.number || ++this.ice.count > MAX_CANDIDATES) return;
      if (this.ice.early) {
        this.ice.early.push(candidate);
        return;
      }
      const link = [this.trying, this.direct].find((one) => one && one.number === number);
      if (link) await this.addCandidate(link.peer, candidate);
    }
    async addCandidate(peer, candidate) {
      try {
        await peer.addIceCandidate(candidate);
      } catch (error) {
        // One address that cannot be used. There are others.
      }
    }

    useChannel(link, channel) {
      link.channel = channel;
      channel.binaryType = "arraybuffer";
      channel.bufferedAmountLowThreshold = BUFFER_BYTES / 2;
      channel.onbufferedamountlow = () => this.wake();
      const open = () => {
        if (this.trying !== link || link.isOpen) return;
        link.isOpen = true;
        this.stopTimer("direct");
        if (this.phase === "linking") this.useWay("direct", link);
        // After what has come on the way before, so that it counts.
        else this.receive(() => { if (this.trying === link) this.useWay("direct", link); });
      };
      channel.onmessage = ({ data }) => {
        if (!this.has(link)) return;
        this.heardAt = this.time();
        open();
        const bytes = typeof data === "string" ? new Uint8Array(0) : new Uint8Array(data);
        this.receive(() => { if (this.lane === link) return this.onRecord(bytes); }, bytes.length);
      };
      channel.onopen = open;
      channel.onclose = () => { if (this.has(link)) this.watchDirect(link, "closed"); };
      if (channel.readyState === "open") open();
    }
    get channel() { return this.direct && this.direct.channel; }

    watchDirect(link, connection) {
      if (link === this.trying) {
        if (connection !== "failed" && connection !== "closed") return;
        if (this.isHost) this.tryFailed(link);
        else if (this.phase === "ready") this.closeTry(); // The host makes the next one.
      } else if (this.phase === "ready" && this.way === "direct") {
        this.disconnected = connection === "disconnected";
        const wait = this.otherLeft ? CLOSED_MS : this.can("resume") ? DROP_MS : LOST_MS;
        if (connection === "connected") this.stopTimer("lost");
        else if (connection === "disconnected" && !this.timers.has("lost")) this.after("lost", wait, () => this.directLost());
        else if (connection === "failed" || connection === "closed") this.after("lost", CLOSED_MS, () => this.directLost());
      }
    }

    /** It did not open. The host decides what comes next. */
    tryFailed(link) {
      if (link !== this.trying) return;
      this.silentTry = link !== null && !link.isDescribed;
      this.closeTry();
      if (this.phase === "linking") {
        if (this.relayLimit !== 0 && this.socket) this.beginRelay();
        else this.end("noRoute", { usedUp: this.usedUp });
      } else if (this.phase === "ready" && this.isHost) {
        if (this.isBroken) this.mend();
        else this.lookForBetter();
      }
    }
    directLost() {
      if (this.otherLeft) this.end("left");
      else if (this.can("resume") && (this.socket || this.stays)) this.loseWay();
      else if (this.relayLimit === 0 || !this.socket) this.end("lost");
      else if (this.isHost) this.beginRelay();
      else {
        this.closeDirect();
        this.after("direct", DIRECT_MS + FOLLOW_MS, () => this.end("lost"));
      }
    }

    /* ---- When there is no way for a while. Only for two that both know how to go on. ---- */
    /**
     * Nothing gets through any more. Both keep what they have, and the host makes the next way: a direct one,
     * or a new turn through the server when that is allowed. The guest only says what it has lost.
     */
    loseWay() {
      if (this.isBroken || this.phase !== "ready") return;
      const wasDirect = this.way === "direct";
      this.isBroken = true;
      this.isRelayOpen = false;
      this.nextRelay = null;
      this.triedDirect = !wasDirect;
      this.silentTry = false;
      this.mends = 0;
      this.stopTimer("lost");
      this.stopTimer("better");
      // One that is just being made may be the next one.
      const lost = this.direct;
      this.direct = null;
      this.closePeer(lost);
      this.lostTry = lost ? lost.number : this.lastTry;
      for (const transfer of [this.sending, this.receiving]) this.pauseTransfer(transfer);
      this.wake();
      this.after("gone", STAY_MS, () => this.end("lost", this.isOffline ? { own: true } : {}));
      this.after("stuck", STUCK_MS, () => this.suspectLine());
      if (wasDirect) {
        if (!this.isHost) this.askAgain();
        // Whatever took the direct way has often taken the line to the server too, and nobody says so.
        if (this.stays && !this.isOffline && this.time() - this.heardAt > JUST_HEARD_MS) this.changeLine();
      }
      if (!this.trying) this.mendSoon();
      this.changed();
    }
    askAgain() { this.sendSealed({ op: "again", try: this.lostTry, turn: this.relayTurn }); }
    mendSoon() {
      if (!this.isHost) return;
      this.closeTry();
      this.after("mend", MEND_MS, () => this.mend());
    }
    mend() {
      if (!this.isHost || this.phase !== "ready" || !this.isBroken || this.trying || this.nextRelay) return;
      if (this.isOffline || this.isAway || !this.socket) return; // Again once both have a line.
      if (!this.triedDirect && this.mayTry()) {
        this.triedDirect = true;
        this.tryDirect();
      } else if (this.relayLimit !== 0) this.beginRelay();
      else {
        const isLater = this.triedDirect;
        this.after("mend", MEND_AGAIN_MS[isLater ? Math.min(this.mends++, MEND_AGAIN_MS.length - 1) : 0], () => {
          this.triedDirect = false;
          this.mend();
        });
      }
    }
    mayTry() { return this.hasDirect && !this.silentTry && this.spend() >= TRY_BYTES; }
    tryDirect() {
      this.openDirect(++this.lastTry).catch(() => this.tryFailed(null)); // There is no WebRTC.
    }
    /** Nothing comes. Perhaps it is this line, and the other device is back already and nobody can say so. */
    suspectLine() {
      if (!this.isBroken || !this.stays) return;
      if (!this.isOffline) {
        if (this.time() - this.heardAt >= (this.isAway ? 2 : 1) * STUCK_MS) this.changeLine();
        else if (!this.isHost && !this.isAway) this.askAgain();
      }
      this.after("stuck", STUCK_MS, () => this.suspectLine());
    }
    /**
     * The line to the server may be dead without a word, and a person who takes long to answer looks the same.
     * So the other device is asked, and only when that brings nothing either there has to be another line.
     */
    watchRelay(hasAsked = false) {
      const wait = () => (hasAsked ? FRESH_MS : isActive(this.sending) || isActive(this.receiving) || this.texts.size > 0 ? STILL_MS : 3 * STILL_MS);
      this.after("still", hasAsked ? FRESH_MS : 5000, () => {
        if (this.way !== "relay" || this.isBroken || !this.stays) return;
        if (this.time() - this.heardAt < wait()) this.watchRelay();
        else if (hasAsked) this.changeLine();
        else {
          this.sendRecord(jsonRecord({ op: "here", ask: true }));
          this.watchRelay(true);
        }
      });
    }
    /** While files go through the server, which costs traffic, a direct way is looked for now and then. */
    lookForBetter() {
      if (!this.isHost || this.way !== "relay" || this.isBroken || !this.can("resume") || !this.hasDirect) return;
      this.after("better", BETTER_MS[Math.min(this.betterTries, BETTER_MS.length - 1)], () => {
        const isNeeded = isActive(this.sending) || isActive(this.receiving);
        if (!isNeeded || !this.mayTry() || this.isOffline || this.isAway) return this.lookForBetter();
        this.betterTries++;
        this.tryDirect();
      });
    }

    /* ---- Through the server ---- */
    /**
     * Each time records begin to go through the server is a turn, with keys of its own. The host names it, the
     * guest confirms it, both in a sealed word, and what is relayed counts only after the word of the other side:
     * the server passes on words and records in the order in which they came.
     */
    async beginRelay() {
      if (!this.can("resume")) {
        this.sendSealed({ op: "relay" });
        this.useWay("relay", this.firstRelay);
        return;
      }
      const turn = ++this.relayTurn;
      this.closeTry();
      this.nextRelay = { turn };
      if (this.phase === "linking") this.giveTime("direct", ANSWER_MS, () => this.end("lost"));
      try {
        const relay = turn === 1 ? this.firstRelay : await this.relayAgain(turn);
        if (!this.nextRelay || this.nextRelay.turn !== turn || this.phase === "ended") return;
        this.nextRelay = relay;
        this.sendSealed({ op: "relay", ...(turn > 1 ? { turn } : {}) });
      } catch (error) {
        this.onBroken(error);
      }
    }
    async onRelayWord({ turn = 1 }) {
      if (!this.can("resume")) {
        if (this.isHost) return;
        if (this.relayLimit === 0) throw new Error("There is no way through the server");
        if (this.way !== "relay") this.useWay("relay", this.firstRelay);
        return;
      }
      if (!Number.isSafeInteger(turn) || turn < 1) throw new Error("Not a turn");
      if (this.isHost) {
        if (this.nextRelay && this.nextRelay.turn === turn) this.useWay("relay", this.nextRelay);
        return;
      }
      if (turn <= this.relayTurn) throw new Error("A turn for the second time");
      if (this.phase === "linking" && this.relayLimit === 0) throw new Error("There is no way through the server");
      this.relayTurn = turn;
      const relay = turn === 1 ? this.firstRelay : await this.relayAgain(turn);
      if (this.phase === "ended") return;
      this.sendSealed({ op: "relay", turn });
      this.useWay("relay", relay);
    }

    closePeer(link) {
      if (!link) return;
      const { peer } = link;
      peer.onicecandidate = peer.onconnectionstatechange = peer.ondatachannel = null;
      try {
        peer.close();
      } catch (error) {
        // Closed already.
      }
    }
    closeTry() {
      const { trying } = this;
      this.trying = null;
      if (this.phase === "ready") this.stopTimer("direct");
      this.closePeer(trying);
    }
    closeDirect() {
      const { direct } = this;
      this.direct = null;
      this.closeTry();
      this.closePeer(direct);
    }

    useWay(way, lane) {
      for (const name of ["direct", "lost", "back", "away", "mend", "gone", "stuck", "better"]) this.stopTimer(name);
      const wasReady = this.phase === "ready";
      if (way === "direct") {
        const before = this.direct;
        this.trying = null;
        this.direct = lane;
        this.closePeer(before);
      } else this.closeDirect();
      this.disconnected = false;
      this.nextRelay = null;
      this.isRelayOpen = way === "relay";
      this.strayBytes = 0;
      this.lane = lane;
      this.way = way;
      this.phase = "ready";
      this.isBroken = false;
      if (!this.stays) { // Only the two of them now. The server would not know what for.
        this.stopTimer("return");
        if (this.isOffline) this.hangUp();
        this.isOffline = this.isAway = false;
      } else if (this.isOffline && !this.timers.has("place")) this.after("place", this.holdMs, () => this.forgetPlace());
      if (wasReady) this.sayWhatGotLost();
      if (way === "relay" && this.can("resume")) {
        this.watchRelay();
        this.lookForBetter();
      }
      this.changed();
    }

    /**
     * The first words on a new way. Nobody knows which records still arrived on the one before, and nothing
     * that comes on it now counts any more. So each side repeats what the other one may have missed, and says
     * how far it has got. Nothing of it does harm when it is heard twice.
     */
    sayWhatGotLost() {
      const isLater = this.can("resume");
      if (!isLater) for (const transfer of [this.sending, this.receiving]) if (isActive(transfer)) this.finish(transfer, "failed", null, "interrupted");
      for (const record of this.texts.values()) this.sendRecord(record); // The other side knows their numbers.
      if (!isLater) return;
      const { sending, receiving } = this;
      if (receiving) this.sayHowFar(receiving);
      if (!sending) return;
      if (sending.status === "offered") {
        this.sendRecord(sending.offer);
        this.pauseTransfer(sending, false);
      } else if (!isActive(sending) && sending.by === "me") this.sayStopped(sending); // Otherwise the receiver speaks first.
    }
    sayStopped({ t, status, reason }) {
      this.sendRecord(jsonRecord(status === "declined" ? { op: "decline", t } : { op: "cancel", t, reason: ["user", "space"].includes(reason) ? reason : "error" }));
    }
    sayHowFar(transfer) {
      const { t, status, index, files, count, list } = transfer;
      const say = (at, offset) => this.sendRecord(jsonRecord({ op: "resume", t, index: at, offset }));
      if (status === "done") this.sendRecord(jsonRecord({ op: "saved", t, kept: transfer.kept }));
      else if (!isActive(transfer) && transfer.by === "me") this.sayStopped(transfer);
      else if (status === "finishing") say(count, 0);
      else if (status === "moving") {
        transfer.isAgain = true;
        transfer.answered = transfer.moved;
        if (list && files.length === 0) {
          transfer.entries = [];
          transfer.parts = 0;
          say(-1, 0);
        } else if (index < 0) say(0, 0);
        else say(index, files[index].size - transfer.left);
      }
      if (isActive(transfer)) this.pauseTransfer(transfer, false);
    }
    pauseTransfer(transfer, isPaused = true) {
      if (!isActive(transfer) || transfer.isPaused === isPaused) return;
      transfer.isPaused = isPaused;
      if (!isPaused) transfer.isTooLarge = false;
      this.tellTransfer(transfer);
    }

    sendRecord(record) {
      if (this.isBroken) return; // sayWhatGotLost() makes up for it.
      if (this.way === "relay") {
        const { lane } = this;
        const isOver = () => this.lane !== lane || this.isBroken;
        this.relayUsed += Math.max(record.length + RELAY_TAG, SMALLEST_RELAY_COST);
        this.send(async () => {
          const sealed = isOver() ? null : await lane.out.seal(record);
          return isOver() ? null : sealed;
        });
        return;
      }
      try {
        this.channel.send(record);
      } catch (error) {
        // The channel is closing. watchDirect deals with it.
      }
    }
    buffered() {
      const line = this.way === "relay" ? this.socket : this.channel;
      return (line && line.bufferedAmount) || 0;
    }

    async onRelayed(bytes) {
      this.relayUsed += Math.max(bytes.length, SMALLEST_RELAY_COST); // The server has counted it, whatever becomes of it.
      if (!this.isRelayOpen) {
        // Left from a turn that is over. That is never much, and never comes before both have said yes. Perhaps
        // this side pays for what goes through the server, so nobody may go on with it unnoticed.
        this.strayBytes += bytes.length;
        if (this.can("resume") && ["linking", "ready"].includes(this.phase) && this.strayBytes <= MAX_STRAY_BYTES) return;
        throw new Error("Nothing should come this way");
      }
      await this.onRecord(await this.lane.in.open(bytes));
    }

    /* ---- What the two tell each other once they are connected ---- */
    async onRecord(record) {
      const { message, t, data } = readRecord(record);
      if (data) return this.onData(t, data);
      switch (message.op) {
        case "offer": return this.onOffer(message);
        case "accept": {
          const transfer = this.outgoing(message.t, "offered");
          if (!transfer) return;
          transfer.status = "moving";
          // It was offered on a direct way, or while there was none, and goes through the server now.
          if (this.can("resume") && this.isTooMuch(transfer)) return this.waitForDirect(transfer);
          this.tellTransfer(transfer);
          this.beginSending(transfer, transfer.list ? -1 : 0, 0);
          return;
        }
        case "resume": return this.onResume(message);
        case "hold": {
          const transfer = this.incoming(message.t, "moving");
          if (!transfer) return;
          transfer.isTooLarge = true;
          this.pauseTransfer(transfer);
          return;
        }
        case "list": return this.onList(message);
        case "decline": {
          const transfer = this.outgoing(message.t, "offered");
          if (transfer) this.finish(transfer, "declined", "them");
          return;
        }
        case "got": {
          const transfer = this.outgoing(message.t, "moving", "finishing");
          if (!transfer) return;
          if (!Number.isSafeInteger(message.bytes) || message.bytes < transfer.moved || message.bytes > transfer.sent) throw new Error("Not possible");
          transfer.moved = message.bytes;
          this.countFinished(transfer);
          this.wake();
          this.tellTransfer(transfer);
          return;
        }
        case "saved": {
          const transfer = this.outgoing(message.t, "finishing");
          if (!transfer) return;
          transfer.moved = transfer.total;
          transfer.finished = transfer.count;
          transfer.kept = message.kept === true; // Older devices do not say.
          this.finish(transfer, "done");
          return;
        }
        case "file": return this.onFile(message);
        case "sent": return this.onSent(message);
        case "cancel": {
          const mine = message.t % 2 === (this.isHost ? 0 : 1);
          if (!mine && this.can("resume") && Number.isSafeInteger(message.t) && message.t > this.lastReceived) {
            this.lastReceived = message.t; // Its offer got lost, and then nobody wanted it any more.
            return;
          }
          const transfer = mine ? this.outgoing(message.t, "offered", "moving", "finishing") : this.incoming(message.t, "offered", "moving", "finishing");
          const reason = ["error", "space", "overLimit"].includes(message.reason) ? message.reason : "user";
          if (transfer) this.finish(transfer, reason === "user" ? "cancelled" : "failed", "them", reason);
          return;
        }
        case "text": {
          const { id, text } = message;
          if (!Number.isSafeInteger(id) || id < 1 || typeof text !== "string") throw new Error("Not a text");
          const length = Array.from(text).length;
          if (length < 1 || length > MAX_TEXT) throw new Error("Not a text");
          this.sendRecord(jsonRecord({ op: "seen", id }));
          if (id <= this.lastTextSeen) return; // Sent again after the way changed.
          this.lastTextSeen = id;
          this.tell({ type: "text", id, text });
          return;
        }
        case "seen":
          if (this.texts.delete(message.id)) this.tell({ type: "seen", id: message.id });
          return;
        case "here":
          if (message.ask === true) this.sendRecord(jsonRecord({ op: "here" }));
          return;
        case "bye": return this.end("left");
        default: // Not for this version.
      }
    }

    /** The transfer a message is about, or null for one that is over: then the message was still on its way. */
    known(transfer, last, t, states) {
      if (!Number.isSafeInteger(t) || t > last || t % 2 !== Math.abs(last % 2)) throw new Error("Unknown transfer");
      if (!isActive(transfer) || transfer.t !== t) return null;
      if (!states.includes(transfer.status)) throw new Error("Not now");
      return transfer;
    }
    outgoing(t, ...states) { return this.known(this.sending, this.lastSent, t, states); }
    incoming(t, ...states) { return this.known(this.receiving, this.lastReceived, t, states); }

    /** Ends a transfer here and tells the other side. */
    stop(transfer, status, reason, localReason = reason) {
      if (!isActive(transfer)) return;
      this.sendRecord(jsonRecord({ op: "cancel", t: transfer.t, reason }));
      this.finish(transfer, status, "me", localReason);
    }
    finish(transfer, status, by = null, reason = null) {
      const { sink } = transfer;
      if (transfer === this.sending) this.stopTimer("tooLarge");
      Object.assign(transfer, { status, by, reason, sink: null, sources: null, listed: null, isPaused: false, isTooLarge: false });
      this.wake();
      if (sink && status !== "done") Promise.resolve().then(() => sink.abort()).catch(() => {});
      this.tellTransfer(transfer);
    }

    /* ---- Sending files ---- */
    /** From this place on, on the way that is in use now. With index -1 the list of a folder goes first. */
    beginSending(transfer, index, offset) {
      const { lane } = this;
      const isAgain = transfer.lane !== undefined;
      const { run } = transfer;
      transfer.lane = lane;
      const isOver = () => transfer.status !== "moving" || this.lane !== lane || this.isBroken || transfer.isTooLarge;
      transfer.run = (async () => {
        await run; // It may still be reading a piece that nobody waits for any more.
        if (isOver()) return;
        if (isAgain && transfer.sources[Math.max(index, 0)].again) transfer.sources[Math.max(index, 0)].again();
        await this.sendFiles(transfer, index, offset, isOver);
      })().catch(() => { if (!isOver()) this.stop(transfer, "failed", "error"); });
    }

    async sendFiles(transfer, from, begin, isOver) {
      const { t, sources } = transfer;
      const isFull = (length) => transfer.sent - transfer.moved + length > (this.way === "relay" ? RELAY_WINDOW : DIRECT_WINDOW)
        || this.buffered() > BUFFER_BYTES;
      if (from < 0) {
        for (const record of transfer.listed) {
          while (isFull(0)) {
            await this.sleep(50);
            if (isOver()) return;
          }
          this.sendRecord(record);
        }
      }
      for (let index = Math.max(from, 0); index < sources.length; index++) {
        const { size } = sources[index];
        let offset = index === from ? begin : 0;
        this.sendRecord(jsonRecord({ op: "file", t, index, ...(offset > 0 ? { offset } : {}) }));
        while (offset < size) {
          const length = Math.min(READ_BYTES, size - offset);
          let piece = null;
          try {
            piece = await sources[index].read(offset, length);
          } catch (error) {
            // Moved, deleted or changed since it was chosen.
          }
          if (isOver()) return;
          if (!piece || piece.length !== length) return this.stop(transfer, "failed", "error", "changed");
          for (let start = 0; start < length; start += DATA_BYTES) {
            const data = piece.subarray(start, start + DATA_BYTES);
            while (isFull(data.length)) {
              await this.sleep(50);
              if (isOver()) return;
            }
            transfer.sent += data.length;
            this.sendRecord(dataRecord(t, data));
          }
          offset += length;
        }
        // Empty files need no time to be read, so thousands of them would go out at once.
        while (isFull(0)) {
          await this.sleep(50);
          if (isOver()) return;
        }
      }
      this.sendRecord(jsonRecord({ op: "sent", t }));
      transfer.status = "finishing";
      this.tellTransfer(transfer);
    }

    /** The receiver has said how far it got before the way broke. That is where it goes on. */
    onResume({ t, index, offset }) {
      if (!this.can("resume") || !Number.isSafeInteger(t) || t > this.lastSent || t % 2 !== Math.abs(this.lastSent % 2)) throw new Error("Unknown transfer");
      const transfer = this.sending;
      if (!isActive(transfer) || transfer.t !== t) {
        this.sendRecord(jsonRecord({ op: "cancel", t, reason: "user" }));
        return;
      }
      if (transfer.lane === this.lane) throw new Error("It is already going on");
      const { files, count, list } = transfer;
      const isPlace = Number.isSafeInteger(index) && Number.isSafeInteger(offset) && offset >= 0
        && (index === -1 ? list && offset === 0 : index === count ? offset === 0 : index >= 0 && index < count && offset <= files[index].size);
      const at = isPlace ? files.slice(0, Math.max(index, 0)).reduce((sum, file) => sum + file.size, 0) + offset : -1;
      if (at < transfer.moved || at > transfer.sent) throw new Error("Not possible");
      if (index === count) {
        if (transfer.status !== "finishing") throw new Error("Not possible");
        this.pauseTransfer(transfer, false);
        return;
      }
      transfer.status = "moving"; // Also when the yes itself got lost.
      transfer.sent = transfer.moved = at;
      this.countFinished(transfer);
      if (this.isTooMuch(transfer)) this.waitForDirect(transfer);
      else {
        this.stopTimer("tooLarge");
        transfer.isPaused = false;
        this.tellTransfer(transfer);
        this.beginSending(transfer, index, offset);
      }
    }
    /** Whether what is left of it does not fit through the server. */
    isTooMuch(transfer) {
      transfer.isTooLarge = true; // So that it does not count as reserved.
      const left = this.relayLeft();
      return transfer.isTooLarge = left !== null && costOf(transfer) > left;
    }
    /** What is left does not fit through the server, so it waits for a direct way. */
    waitForDirect(transfer) {
      transfer.isPaused = true;
      this.sendRecord(jsonRecord({ op: "hold", t: transfer.t }));
      if (!this.timers.has("tooLarge")) this.after("tooLarge", STAY_MS, () => this.stop(transfer, "failed", "overLimit"));
      this.tellTransfer(transfer);
    }

    /** How many whole files are behind what the receiver has confirmed. */
    countFinished(transfer) {
      const { files, moved } = transfer;
      let { finished, finishedBytes = 0 } = transfer;
      if (finishedBytes > moved) finished = finishedBytes = 0;
      while (finished < files.length && finishedBytes + files[finished].size <= moved && finished < files.length - 1) finishedBytes += files[finished++].size;
      Object.assign(transfer, { finished, finishedBytes });
    }

    /* ---- Receiving files ---- */
    onOffer({ t, files, list }) {
      if (!Number.isSafeInteger(t) || t < 1 || t > 0xffffffff || t % 2 !== (this.isHost ? 1 : 0)) throw new Error("Not a new transfer");
      if (t <= this.lastReceived && this.can("resume")) return; // Said again after the way broke.
      const isBusy = isActive(this.receiving);
      if (t <= this.lastReceived || (isBusy && this.receiving.offeredOn === this.lane)) throw new Error("Not a new transfer");
      // The other side has one at a time, so it has stopped that one, and its word got lost with the way before.
      if (isBusy) this.finish(this.receiving, "cancelled", "them", "user");
      const folder = list === undefined ? null : readList(list);
      const known = folder ? [] : readFiles(files);
      this.lastReceived = t;
      this.receiving = {
        t, direction: "in", status: "offered", by: null, reason: null, files: known, total: folder ? folder.bytes : sizeOf(known), moved: 0,
        list: folder, count: folder ? folder.count : known.length, finished: 0, isPaused: false,
        offeredOn: this.lane, entries: [], parts: 0, isAgain: false, answered: 0, index: -1, left: 0, sink: null,
      };
      this.tellTransfer(this.receiving);
    }

    /** What is in a folder. Everything about it is checked before the first file is made. */
    onList({ t, part, files }) {
      const transfer = this.incoming(t, "moving");
      if (!transfer) return;
      const { list, entries } = transfer;
      const isEntry = (entry) => Array.isArray(entry) && typeof entry[0] === "string" && entry[0].length <= MAX_PATH_BYTES && Number.isSafeInteger(entry[1]) && entry[1] >= 0;
      const isNext = list && transfer.files.length === 0 && part === transfer.parts && Array.isArray(files) && files.length > 0
        && entries.length + files.length <= list.count && files.every(isEntry);
      if (!isNext) return this.stop(transfer, "failed", "error");
      transfer.isAgain = false;
      transfer.parts++;
      entries.push(...files);
      if (entries.length < list.count) return;
      const paths = entries.map(([path]) => path);
      if (!arePaths(paths) || entries.reduce((sum, [, size]) => sum + size, 0) !== list.bytes) return this.stop(transfer, "failed", "error");
      transfer.files = cleanPaths(paths).map((path, index) => ({ name: path.split("/").pop(), path, size: entries[index][1], type: "" }));
      transfer.entries = [];
      this.tellTransfer(transfer);
    }

    /** Runs one step of saving. When it fails the transfer ends, and the other side learns why. */
    async save(transfer, step) {
      try {
        await step(transfer.sink);
      } catch (error) {
        this.stop(transfer, "failed", error && error.reason === "space" ? "space" : "error");
      }
      return isActive(transfer);
    }

    async onFile({ t, index, offset = 0 }) {
      const transfer = this.incoming(t, "moving");
      if (!transfer) return;
      this.pauseTransfer(transfer, false);
      if (transfer.isAgain) {
        transfer.isAgain = false;
        if (index >= 0 && index === transfer.index && offset === transfer.files[index].size - transfer.left) return; // Exactly where it broke off.
      }
      if (offset !== 0 || transfer.left !== 0 || index !== transfer.index + 1 || index >= transfer.files.length) return this.stop(transfer, "failed", "error");
      if (index > 0 && !await this.endFile(transfer, index - 1)) return;
      transfer.index = index;
      transfer.left = transfer.files[index].size;
      await this.save(transfer, (sink) => sink.start(index, transfer.files[index]));
    }
    async endFile(transfer, index) {
      if (!await this.save(transfer, (sink) => sink.end(index))) return false;
      transfer.finished = index + 1;
      return true;
    }

    async onData(t, data) {
      const transfer = this.incoming(t, "moving");
      if (!transfer) return;
      if (data.length > transfer.left || transfer.isAgain) return this.stop(transfer, "failed", "error");
      if (!await this.save(transfer, (sink) => sink.write(data))) return;
      transfer.left -= data.length;
      transfer.moved += data.length;
      if (transfer.moved - transfer.answered >= ANSWER_BYTES) {
        transfer.answered = transfer.moved;
        this.sendRecord(jsonRecord({ op: "got", t, bytes: transfer.moved }));
      }
      this.tellTransfer(transfer);
    }

    async onSent({ t }) {
      const transfer = this.incoming(t, "moving");
      if (!transfer) return;
      if (transfer.left !== 0 || transfer.isAgain || transfer.files.length === 0 || transfer.index !== transfer.files.length - 1) {
        return this.stop(transfer, "failed", "error");
      }
      transfer.status = "finishing";
      this.tellTransfer(transfer);
      if (!await this.endFile(transfer, transfer.index) || !await this.save(transfer, (sink) => sink.finish())) return;
      transfer.kept = transfer.sink.keeps === true;
      this.sendRecord(jsonRecord({ op: "saved", t, kept: transfer.kept }));
      this.finish(transfer, "done");
    }

    /* ---- The end ---- */
    // own in the detail says that it was the line of this device that broke.
    /** Reasons: self, left, rejected, expired, noRoom, away, tooMany, full, crowded, unreachable, lost, noRoute, relayUsed, tries, unverified, broken. */
    end(reason, detail = {}) {
      if (this.phase === "ended") return;
      // "Not safe" says more. The next try is then the one that stops.
      if (this.isOnceTooOften() && reason !== "unverified") {
        detail = detail.own ? { own: true } : {};
        reason = "tries";
      }
      const said = this.phase === "ready" && reason === "self";
      this.phase = "ended";
      this.ending = { reason, ...detail };
      this.room = null;
      this.asks = this.isOffline = this.isAway = this.isBroken = false;
      for (const name of [...this.timers.keys()]) this.stopTimer(name);
      for (const transfer of [this.sending, this.receiving]) if (isActive(transfer)) this.finish(transfer, "failed", null, "ended");
      for (const id of this.texts.keys()) this.tell({ type: "unseen", id });
      this.texts.clear();
      this.wake();
      const close = () => {
        this.closeDirect();
        this.hangUp();
      };
      this.send(() => ({ type: "LEAVE" }));
      // The goodbye needs a moment to get out.
      if (said) this.clock.setTimeout(close, 300);
      else this.outbox = this.outbox.then(close);
      this.changed();
    }
  }

  return {
    VERSION, MAX_FILES, MAX_FOLDER_FILES, MAX_TEXT, Session, ShareProblem, webCrypto, makeLink, readLink, readCode, cleanName, cleanFileName,
    isClutter, arePaths, cleanPaths,
    // For the tests and the vectors.
    internals: { concat, utf8, fromUtf8, toBase64Url, fromBase64Url, deriveKeys, SealedMessages, RelayRecords, jsonRecord, dataRecord, readRecord, relayCost, listRecords },
  };
});
