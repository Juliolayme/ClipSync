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
 *     clock: {setTimeout, clearTimeout},       optional
 *     tries: {count: 0},                       the same object for every session of one Share screen, and after it is
 *                                              opened again: only the person sets it back
 *     askServer: () => Promise<object>,        optional: the answer of /share-info, asked when no line to the server opens
 *     listener: (event) => {},                 see tell()
 *   });
 *   session.start();
 *
 * A file to send is {name, size, type, read(offset, length) -> Promise<Uint8Array>}. What is received
 * goes to a sink {start(index, file), write(bytes), end(index), finish(), abort(), keeps}. All of them may
 * return promises, and the next piece only comes after the last one is done. keeps is true when the files
 * are certainly saved after finish(), and not only handed to the browser's downloads.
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
  const MAX_TEXT = 10000;
  const MAX_CANDIDATES = 200;
  const RELAY_TAG = 16;
  const SMALLEST_RELAY_COST = 256; // As the server counts it.

  const ANSWER_MS = 15000; // For a device that has to answer by itself.
  const DIRECT_MS = 12000;
  const LOST_MS = 8000;
  const CLOSED_MS = 1500; // So that "the other one left" comes first when that is the reason.
  const FOLLOW_MS = 15000; // How much longer the guest waits for what the host decides.
  const HOLD_MS = 60000; // How long the server keeps two devices together while one of them has no line.
  const HOLD_MORE_MS = 10000;
  const RETURN_MS = [500, 1000, 2000, 5000, 10000, 15000]; // Between tries to reach the server again.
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

  /** A name that is safe to save: no folders, nothing hidden, nothing a computer treats specially. */
  function cleanFileName(name, length = 120) {
    let clean = String(name).replace(UNSEEN, "").split(/[\\/]/).pop();
    clean = clean.replace(/[<>:"|?*]/g, "_").replace(/^[\s.]+|[\s.]+$/g, "");
    if (/^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)/i.test(clean)) clean = `_${clean}`;
    const dot = clean.lastIndexOf(".");
    const ending = dot > 0 && clean.length - dot <= 12 ? clean.slice(dot) : "";
    clean = cut(clean.slice(0, clean.length - ending.length), length - ending.length).trim() + ending;
    return clean || "file";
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

  /** The number both people compare, and the four keys. shared is the result of agree(). */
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
  function relayCost(files) {
    const total = sizeOf(files);
    return total + Math.ceil(total / DATA_BYTES + files.length) * (5 + RELAY_TAG)
      + (Math.ceil(total / ANSWER_BYTES) + files.length + 6) * SMALLEST_RELAY_COST + files.length * 300;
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
      this.ending = null;
      this.usedUp = null; // "day" or "month" when that is why nothing goes through the server.
      this.relayLimit = 0;
      this.relayUsed = 0;

      this.tries = options.tries || { count: 0 };
      this.exchanged = false; // Whether this side has said enough for the other to know the number.
      this.resume = null; // With this the host gets the same room again on another line.
      this.holds = null; // With this one comes back to the other device on another line. Null when one of the two or the server cannot.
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

      this.candidates = []; // Addresses that came before the description they belong to. Null afterwards.
      this.candidateCount = 0;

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
     * While asks is true this person has to answer with approve() or reject().
     */
    get state() {
      const { phase, way, room, other, number, asks, isTyped, notice, ending, isOffline, isAway } = this;
      return { phase, way, room, other, number, asks, isTyped, notice, ending, isOffline, isAway, tries: this.tries.count, relayLeft: this.relayLeft() };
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
      return { type: "HOST", version: VERSION, holds: true, ...resume };
    }
    joining() {
      const { id, code } = this.options.join;
      return { type: "JOIN", version: VERSION, holds: true, ...(this.isHeld ? { resume: this.holds } : id ? { id } : { code }) };
    }

    /** Whether the server keeps the place of this one beside the other device when its line breaks. */
    get isHeld() { return this.holds !== null && TOGETHER.includes(this.phase); }

    /**
     * For a page or an app that comes back to the front: while it slept, its line may have broken
     * without a word. The code stays the same, and so does the number.
     */
    refresh() {
      if (this.isHeld) this.loseLine();
      else if (this.phase !== "waiting" || !this.resume) return;
      this.returns = 0;
      this.connect();
    }

    /** Nothing goes on until there is another line, but nothing is lost either. */
    loseLine() {
      this.isOffline = true;
      this.pauseSteps();
      if (!this.timers.has("back")) this.after("back", HOLD_MS, () => this.end("lost", { own: true }));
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
        this.openDirect().catch(() => this.directFailed());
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

    leave() {
      this.exchanged = false; // The person has seen this one.
      if (this.phase === "ready") this.sendRecord(jsonRecord({ op: "bye" }));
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

    /** Returns the number of the transfer. Events "transfer" follow. */
    offer(files) {
      this.mustBeReady();
      if (isActive(this.sending)) throw new ShareProblem("busy");
      if (files.length < 1) throw new ShareProblem("empty");
      if (files.length > MAX_FILES) throw new ShareProblem("tooManyFiles", { max: MAX_FILES });
      const t = this.lastSent + 2;
      const record = offerRecord(t, files);
      this.mustFitRelay(relayCost(files));
      this.lastSent = t;
      this.sending = {
        t, direction: "out", status: "offered", by: null, reason: null, total: sizeOf(files), sent: 0, moved: 0,
        files: files.map((file) => ({ name: cleanFileName(file.name), size: file.size, type: file.type || "" })), sources: files,
      };
      this.sendRecord(record);
      this.tellTransfer(this.sending);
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
      const reserved = [this.sending, this.receiving].filter(isActive).reduce((sum, one) => sum + relayCost(one.files) - one.moved, 0);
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
    /** kept: whether the files of a transfer that is done are certainly saved. */
    tellTransfer({ t, direction, status, by, reason, total, moved, files, kept = false }) {
      this.tell({ type: "transfer", transfer: { t, direction, status, by, reason, total, moved, files, kept } });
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
        if (this.socket) this.toServer(await make());
      }).catch((error) => this.onBroken(error));
    }
    sendSealed(message) { this.say(() => this.signalOut.seal(message)); }

    /** To the other device, now or when both have a line again. Sealed once, and the same bytes every time. */
    say(make) {
      this.outbox = this.outbox.then(async () => {
        const body = await make();
        this.said.push(body);
        if (!this.isOffline) this.pass(this.said.length);
      }).catch((error) => this.onBroken(error));
    }
    pass(i) {
      if (this.socket) this.toServer({ type: "SIGNAL", ...(this.holds ? { i } : {}), body: this.said[i - 1] });
    }

    /** One of the two is on another line. Each tells the other how much has come, and hears the rest again. */
    onBack({ relayLimitBytes, usedUp }) {
      this.setLimit(relayLimitBytes, usedUp);
      this.togetherAgain();
      this.sayAgain = this.hasGap = true;
      this.toServer({ type: "SIGNAL", body: { op: "got", count: this.heard } });
      this.changed();
    }
    onGot({ count }) {
      if (!this.sayAgain || !Number.isSafeInteger(count) || count < 0) return;
      this.sayAgain = false;
      this.outbox = this.outbox.then(() => { for (let i = count + 1; i <= this.said.length; i++) this.pass(i); });
    }
    togetherAgain() {
      this.stopTimer("back");
      this.stopTimer("away");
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
          if (this.isHeld && this.isOffline) this.onRoomInstead(frame);
          else if (["connecting", "renewing", "waiting"].includes(this.phase)) this.onRoom(frame);
          break;
        case "PEER":
          // A guest gets it again when the host was away and did not hear the first words.
          if (this.isHost ? this.phase !== "waiting" : this.phase !== "connecting" && !(this.phase === "greeting" && this.step === "key")) return;
          this.setLimit(frame.relayLimitBytes, frame.usedUp);
          this.togetherAgain();
          this.holds = typeof frame.resume === "string" ? frame.resume : null;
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
          if (this.phase === "ready") return this.onLeft(); // Nobody comes back to this.
          if (this.isHost || (this.phase !== "connecting" && this.phase !== "greeting") || this.exchanged) return;
          this.phase = "connecting";
          this.isAway = true;
          this.changed();
          break;
        case "SIGNAL":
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
          return this.isHeld && this.isOffline ? this.end("lost", { own: true }) : this.end(frame.away ? "away" : "noRoom");
        case "TOO_MANY": return this.end("tooMany", { minutes: frame.minutes, why: WAITS.includes(frame.reason) ? frame.reason : "wrong" });
        case "REJECTED": return this.end("rejected");
        case "EXPIRED": return this.end("expired");
        case "RELAY_REFUSED": return this.end("relayUsed", { usedUp: USED_UP.includes(frame.usedUp) ? frame.usedUp : null });
        case "LEFT": return this.onLeft();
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
      this.stopTimer("back");
      this.returns = 0;
      this.isOffline = false;
      this.isAway = true;
      this.pauseSteps();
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

    onLeft() {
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
      if (this.way === "direct") return; // The two do not need the server any more.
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
      return true;
    }

    /* ---- Handshake ---- */
    signal(body) { this.say(() => body); }
    introduction() {
      const { name, kind } = this.options.device;
      return { name: cleanName(name), kind };
    }
    meet({ name, kind }) {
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
      this.relayIn = new RelayRecords(relayIn);
      this.relayOut = new RelayRecords(relayOut);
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
      if (message.op === "relay" && !this.isHost) {
        if (this.relayLimit === 0) throw new Error("There is no way through the server");
        if (this.way !== "relay") this.useWay("relay");
      } else if (this.way !== "relay" && (message.op === "sdp" || message.op === "ice")) {
        await this.onDirectMessage(message);
      }
    }

    /* ---- The way from one device to the other ---- */
    async openDirect() {
      const peer = this.options.createPeer();
      if (!peer) throw new Error("There is no WebRTC here");
      this.peer = peer;
      peer.onicecandidate = ({ candidate }) => {
        if (candidate && this.peer === peer) this.sendSealed({ op: "ice", candidate: candidate.toJSON ? candidate.toJSON() : candidate });
      };
      peer.onconnectionstatechange = () => { if (this.peer === peer) this.watchDirect(peer.connectionState); };
      if (!this.isHost) {
        peer.ondatachannel = ({ channel }) => {
          if (this.peer === peer && !this.channel && channel.label === "clipcascade") this.useChannel(channel);
        };
        return;
      }
      this.giveTime("direct", DIRECT_MS, () => this.directFailed());
      this.useChannel(peer.createDataChannel("clipcascade", { ordered: true }));
      await peer.setLocalDescription(await peer.createOffer());
      if (this.peer === peer) this.sendSealed({ op: "sdp", sdp: peer.localDescription.sdp });
    }

    async onDirectMessage(message) {
      if (message.op === "sdp") {
        if (this.gotDescription) throw new Error("A second description");
        this.gotDescription = true;
        try {
          if (!this.isHost) await this.openDirect();
          const peer = this.peer;
          if (!peer) return;
          await peer.setRemoteDescription({ type: this.isHost ? "answer" : "offer", sdp: String(message.sdp) });
          if (!this.isHost) {
            await peer.setLocalDescription(await peer.createAnswer());
            if (this.peer === peer) this.sendSealed({ op: "sdp", sdp: peer.localDescription.sdp });
          }
          const early = this.candidates;
          this.candidates = null;
          for (const candidate of early) await this.addCandidate(candidate);
        } catch (error) {
          this.closeDirect(); // The host finds out when its time is over, and then decides for both.
        }
        return;
      }
      if (!message.candidate || ++this.candidateCount > MAX_CANDIDATES) return;
      if (this.candidates) this.candidates.push(message.candidate);
      else await this.addCandidate(message.candidate);
    }
    async addCandidate(candidate) {
      try {
        if (this.peer) await this.peer.addIceCandidate(candidate);
      } catch (error) {
        // One address that cannot be used. There are others.
      }
    }

    useChannel(channel) {
      this.channel = channel;
      channel.binaryType = "arraybuffer";
      channel.bufferedAmountLowThreshold = BUFFER_BYTES / 2;
      channel.onbufferedamountlow = () => this.wake();
      const open = () => { if (this.channel === channel && this.phase === "linking") this.useWay("direct"); };
      channel.onmessage = ({ data }) => {
        if (this.channel !== channel) return;
        open();
        const bytes = typeof data === "string" ? new Uint8Array(0) : new Uint8Array(data);
        this.receive(() => { if (this.channel === channel) return this.onRecord(bytes); }, bytes.length);
      };
      channel.onopen = open;
      channel.onclose = () => { if (this.channel === channel) this.watchDirect("closed"); };
      if (channel.readyState === "open") open();
    }

    watchDirect(connection) {
      if (this.phase === "linking") {
        if (connection === "failed" && this.isHost) this.directFailed();
      } else if (this.phase === "ready" && this.way === "direct") {
        this.disconnected = connection === "disconnected";
        if (connection === "connected") this.stopTimer("lost");
        else if (connection === "disconnected" && !this.timers.has("lost")) this.after("lost", this.otherLeft ? CLOSED_MS : LOST_MS, () => this.directLost());
        else if (connection === "failed" || connection === "closed") this.after("lost", CLOSED_MS, () => this.directLost());
      }
    }
    /** It never opened. The host decides what comes next. */
    directFailed() {
      if (this.phase !== "linking") return;
      if (this.relayLimit !== 0 && this.socket) this.switchToRelay();
      else this.end("noRoute", { usedUp: this.usedUp });
    }
    directLost() {
      if (this.otherLeft) this.end("left");
      else if (this.relayLimit === 0 || !this.socket) this.end("lost");
      else if (this.isHost) this.switchToRelay();
      else {
        this.closeDirect();
        this.after("direct", DIRECT_MS + FOLLOW_MS, () => this.end("lost"));
      }
    }
    switchToRelay() {
      this.sendSealed({ op: "relay" });
      this.useWay("relay");
    }
    closeDirect() {
      const { peer } = this;
      this.peer = this.channel = null;
      if (!peer) return;
      peer.onicecandidate = peer.onconnectionstatechange = peer.ondatachannel = null;
      try {
        peer.close();
      } catch (error) {
        // Closed already.
      }
    }

    useWay(way) {
      for (const name of ["direct", "lost", "back", "away", "return"]) this.stopTimer(name);
      if (this.isOffline) this.hangUp(); // Only the two of them now. The server would not know what for.
      this.isOffline = this.isAway = false;
      const changedWay = this.phase === "ready";
      if (way === "relay") this.closeDirect();
      this.way = way;
      this.phase = "ready";
      if (changedWay) {
        // Nobody knows which records still arrived. Texts are sent again, the other side knows their numbers.
        for (const transfer of [this.sending, this.receiving]) if (isActive(transfer)) this.finish(transfer, "failed", null, "interrupted");
        for (const record of this.texts.values()) this.sendRecord(record);
      }
      this.changed();
    }

    sendRecord(record) {
      if (this.way === "relay") {
        this.relayUsed += Math.max(record.length + RELAY_TAG, SMALLEST_RELAY_COST);
        this.send(() => this.relayOut.seal(record));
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
      if (this.way !== "relay") throw new Error("Nothing should come this way");
      this.relayUsed += Math.max(bytes.length, SMALLEST_RELAY_COST);
      await this.onRecord(await this.relayIn.open(bytes));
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
          this.tellTransfer(transfer);
          this.sendFiles(transfer).catch(() => this.stop(transfer, "failed", "error"));
          return;
        }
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
          this.wake();
          this.tellTransfer(transfer);
          return;
        }
        case "saved": {
          const transfer = this.outgoing(message.t, "finishing");
          if (!transfer) return;
          transfer.moved = transfer.total;
          transfer.kept = message.kept === true; // Older devices do not say.
          this.finish(transfer, "done");
          return;
        }
        case "file": return this.onFile(message);
        case "sent": return this.onSent(message);
        case "cancel": {
          const mine = message.t % 2 === (this.isHost ? 0 : 1);
          const transfer = mine ? this.outgoing(message.t, "offered", "moving", "finishing") : this.incoming(message.t, "offered", "moving", "finishing");
          const reason = ["error", "space"].includes(message.reason) ? message.reason : "user";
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
      Object.assign(transfer, { status, by, reason, sink: null, sources: null });
      this.wake();
      if (sink && status !== "done") Promise.resolve().then(() => sink.abort()).catch(() => {});
      this.tellTransfer(transfer);
    }

    /* ---- Sending files ---- */
    async sendFiles(transfer) {
      const { t, sources } = transfer;
      for (let index = 0; index < sources.length; index++) {
        this.sendRecord(jsonRecord({ op: "file", t, index }));
        const { size } = sources[index];
        for (let offset = 0; offset < size;) {
          const length = Math.min(READ_BYTES, size - offset);
          let piece = null;
          try {
            piece = await sources[index].read(offset, length);
          } catch (error) {
            // Moved, deleted or changed since it was chosen.
          }
          if (transfer.status !== "moving") return;
          if (!piece || piece.length !== length) return this.stop(transfer, "failed", "error", "changed");
          for (let start = 0; start < length; start += DATA_BYTES) {
            const data = piece.subarray(start, start + DATA_BYTES);
            while (transfer.sent - transfer.moved + data.length > (this.way === "relay" ? RELAY_WINDOW : DIRECT_WINDOW) || this.buffered() > BUFFER_BYTES) {
              await this.sleep(50);
              if (transfer.status !== "moving") return;
            }
            transfer.sent += data.length;
            this.sendRecord(dataRecord(t, data));
          }
          offset += length;
        }
      }
      this.sendRecord(jsonRecord({ op: "sent", t }));
      transfer.status = "finishing";
      this.tellTransfer(transfer);
    }

    /* ---- Receiving files ---- */
    onOffer({ t, files }) {
      if (!Number.isSafeInteger(t) || t <= this.lastReceived || t > 0xffffffff || t % 2 !== (this.isHost ? 1 : 0) || isActive(this.receiving)) {
        throw new Error("Not a new transfer");
      }
      const list = readFiles(files);
      this.lastReceived = t;
      this.receiving = {
        t, direction: "in", status: "offered", by: null, reason: null, files: list, total: sizeOf(list), moved: 0,
        answered: 0, index: -1, left: 0, sink: null,
      };
      this.tellTransfer(this.receiving);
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

    async onFile({ t, index }) {
      const transfer = this.incoming(t, "moving");
      if (!transfer) return;
      if (transfer.left !== 0 || index !== transfer.index + 1 || index >= transfer.files.length) return this.stop(transfer, "failed", "error");
      if (index > 0 && !await this.save(transfer, (sink) => sink.end(index - 1))) return;
      transfer.index = index;
      transfer.left = transfer.files[index].size;
      await this.save(transfer, (sink) => sink.start(index, transfer.files[index]));
    }

    async onData(t, data) {
      const transfer = this.incoming(t, "moving");
      if (!transfer) return;
      if (data.length > transfer.left) return this.stop(transfer, "failed", "error");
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
      if (transfer.left !== 0 || transfer.index !== transfer.files.length - 1) return this.stop(transfer, "failed", "error");
      transfer.status = "finishing";
      this.tellTransfer(transfer);
      if (!await this.save(transfer, async (sink) => {
        await sink.end(transfer.index);
        if (isActive(transfer)) await sink.finish();
      })) return;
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
      this.asks = this.isOffline = this.isAway = false;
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
    VERSION, MAX_FILES, MAX_TEXT, Session, ShareProblem, webCrypto, makeLink, readLink, readCode, cleanName, cleanFileName,
    // For the tests and the vectors.
    internals: { concat, utf8, fromUtf8, toBase64Url, fromBase64Url, deriveKeys, SealedMessages, RelayRecords, jsonRecord, dataRecord, readRecord, relayCost },
  };
});
