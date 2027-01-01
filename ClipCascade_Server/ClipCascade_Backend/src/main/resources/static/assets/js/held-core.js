/*
 * Files that the server keeps for a link, see docs/v1/HELD.md, sections 1, 2 and 6: how they are sealed and opened, and how
 * they get from the server and to it. There is no page code in here. Both Download and Upload take
 *
 *   crypto      window.crypto
 *   fetch       window.fetch
 *   clock       {setTimeout, clearTimeout, time}. time() gives milliseconds and never goes back
 *   listener    called without anything whenever moved, finished or isWaiting has changed
 *
 * run() is over when everything is there. It fails with a HeldProblem, and when that one says canGoOn, run() again goes on
 * from the same place. hurry() ends a pause between two tries, for when the network is back.
 *
 * A file to send is {name, path, size, read(offset, length) -> Promise<Uint8Array>}, one that arrives goes to a sink as in
 * share-core.js.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory(require("./share-core.js"));
  else root.ClipCascadeHeld = factory(root.ClipCascadeShare);
})(typeof globalThis !== "undefined" ? globalThis : this, function (share) {
  "use strict";
  const { concat, toBase64Url, fromBase64Url } = share.internals;
  const PIECE = 1024 * 1024;
  const NONCE = 12;
  const SEAL = 28; // Nonce and tag.
  const RECORD = PIECE + SEAL;
  const MAX_FILES = 20000;
  const MAX_LIST_BYTES = 4 * PIECE;
  const MAX_NOTE_BYTES = 2900;
  const MAX_NAME_BYTES = 255;
  const MAX_FROM = 64;

  const MOST_AT_ONCE = 8; // Records in one request.
  const FAST_MS = 2000;
  const SLOW_MS = 20000;
  const ANSWER_MS = 30000;
  const RECORDS_MS = 130000; // The server ends such a request after 120 s.
  const PAUSES_MS = [1000, 2000, 5000, 10000, 15000];
  const GIVE_UP_MS = 600000; // After so long without anything getting through.
  const MOST_RENEWALS = 3; // New tickets in a row, without a record in between.

  const encoder = new TextEncoder();
  const decoder = new TextDecoder("utf-8", { fatal: true });

  /**
   * Why it does not go on. From the server: gone, usedUp {until}, wait {minutes}, full, tooMany, serverFull, off, and others
   * that a page never causes. From here: broken (the request got no answer), lost (that for 10 minutes), note (it does not
   * open), damaged, changed (a file to send), saving (with the error of the sink), stopped.
   */
  class HeldProblem extends Error {
    constructor(reason, detail = {}) {
      super(reason);
      this.reason = reason;
      this.detail = detail;
      this.canGoOn = ["lost", "usedUp", "wait", "full", "tooMany", "serverFull"].includes(reason);
    }
  }

  /* ---- Sizes ---- */
  const recordsOf = (plainBytes) => Math.ceil(plainBytes / PIECE);
  const heldBytes = (plainBytes) => plainBytes + SEAL * recordsOf(plainBytes);

  /* ---- The part of the address after the # ---- */
  /** {id, key} with the secret of a link to download or the public key of one to send with, or null. */
  function readAddress(hash, bytes) {
    const match = /^#1,([\w-]{22}),([\w-]+)$/.exec(hash);
    try {
      return match && { id: match[1], key: fromBase64Url(match[2], bytes) };
    } catch (error) {
      return null;
    }
  }
  const readLink = (hash) => readAddress(hash, 32);
  const readInbox = (hash) => readAddress(hash, 65);

  /* ---- Sealing ---- */
  async function hkdf(subtle, input, info) {
    const key = await subtle.importKey("raw", input, "HKDF", false, ["deriveBits"]);
    return subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt: new Uint8Array(0), info }, key, 256);
  }
  const aesKey = (subtle, bytes) => subtle.importKey("raw", bytes, "AES-GCM", false, ["encrypt", "decrypt"]);
  const randomBytes = (crypto, length) => crypto.getRandomValues(new Uint8Array(length));

  async function seal(crypto, key, plain, additionalData, nonce = randomBytes(crypto, NONCE)) {
    return concat(nonce, new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce, additionalData }, key, plain)));
  }
  /** Throws when anything was changed. */
  async function unseal(crypto, key, sealed, additionalData) {
    if (sealed.length < SEAL) throw new Error("Too short");
    return new Uint8Array(await crypto.subtle.decrypt({ name: "AES-GCM", iv: sealed.subarray(0, NONCE), additionalData }, key, sealed.subarray(NONCE)));
  }

  const CONTENT = encoder.encode("clipcascade held v1");
  function placeOf(number, isLast) {
    const place = new Uint8Array(9);
    new DataView(place.buffer).setBigUint64(0, BigInt(number));
    place[8] = isLast ? 1 : 0;
    return concat(CONTENT, place);
  }
  const sealRecord = (crypto, key, piece, number, isLast, nonce) => seal(crypto, key, piece, placeOf(number, isLast), nonce);
  const openRecord = (crypto, key, record, number, isLast) => unseal(crypto, key, record, placeOf(number, isLast));

  /* ---- Notes ---- */
  const LINK = encoder.encode("clipcascade link v1");
  const INBOX = encoder.encode("clipcascade inbox v1");
  const isCount = (value, least, most) => Number.isSafeInteger(value) && value >= least && value <= most;

  /** Throws a HeldProblem when the secret is another one, or when the note is not as it has to be. */
  async function openLinkNote(crypto, { id, key }, sealed) {
    try {
      const own = await aesKey(crypto.subtle, await hkdf(crypto.subtle, key, LINK));
      return readNote(decoder.decode(await unseal(crypto, own, fromBase64Url(sealed), concat(LINK, fromBase64Url(id, 16)))));
    } catch (error) {
      throw new HeldProblem("note");
    }
  }
  /** What stands in it is only for showing until the list is there. */
  function readNote(json) {
    const { v, key, name, count, folders, bytes, from } = JSON.parse(json);
    if (v !== 1 || !isCount(count, 1, MAX_FILES) || !isCount(folders, 0, count) || !isCount(bytes, 0, Number.MAX_SAFE_INTEGER)) throw new Error("Not a note");
    return { key: fromBase64Url(key, 32), name: share.cleanFileName(name, 120, true), count, folders, bytes, from: share.cleanName(from) };
  }

  const CURVE = { name: "ECDH", namedCurve: "P-256" };
  const isPublicKey = ({ subtle }, bytes) => subtle.importKey("raw", bytes, CURVE, false, []).then(() => bytes.length === 65, () => false);

  /** pair and nonce are only for the test vectors. */
  async function sealInboxNote(crypto, { id: inbox, key: publicKey }, id, note, pair = null, nonce = undefined) {
    const { subtle } = crypto;
    const own = pair ?? await subtle.generateKey(CURVE, false, ["deriveBits"]);
    const point = new Uint8Array(await subtle.exportKey("raw", own.publicKey));
    const theirs = await subtle.importKey("raw", publicKey, CURVE, false, []);
    const shared = await subtle.deriveBits({ name: "ECDH", public: theirs }, own.privateKey, 256);
    const key = await aesKey(subtle, await hkdf(subtle, shared, concat(INBOX, point, publicKey)));
    const place = concat(INBOX, fromBase64Url(id, 16), fromBase64Url(inbox, 16));
    return concat(point, await seal(crypto, key, encoder.encode(JSON.stringify(note)), place, nonce));
  }

  /** As much of a text as fits into so many bytes, cut at a whole character. */
  function cutToBytes(text, most) {
    let bytes = 0;
    let cut = "";
    for (const character of text) {
      bytes += encoder.encode(character).length;
      if (bytes > most) break;
      cut += character;
    }
    return cut;
  }

  /* ---- The list and the files behind it ---- */
  /**
   * {files: [[path, size]], start} with the place of the first file, or null when more bytes are needed. Throws a
   * HeldProblem for everything that nobody may send.
   */
  function readList(head, plainBytes) {
    const damaged = (why) => new HeldProblem("damaged", { why });
    if (head.length < 4) {
      if (plainBytes < 4) throw damaged("list");
      return null;
    }
    const length = new DataView(head.buffer, head.byteOffset).getUint32(0);
    const start = 4 + length;
    if (length === 0 || length > MAX_LIST_BYTES || start > plainBytes) throw damaged("list");
    if (head.length < start) return null;
    let files;
    try {
      files = JSON.parse(decoder.decode(head.subarray(4, start)));
    } catch (error) {
      throw damaged("list");
    }
    const isFile = (entry) => Array.isArray(entry) && entry.length === 2 && typeof entry[0] === "string" && isCount(entry[1], 0, Number.MAX_SAFE_INTEGER);
    if (!Array.isArray(files) || !isCount(files.length, 1, MAX_FILES) || !files.every(isFile)) throw damaged("list");
    if (start + files.reduce((sum, [, size]) => sum + size, 0) !== plainBytes) throw damaged("sum");
    return { files, start };
  }

  /** Takes the content piece by piece and gives the files to the sink, which was chosen after what the note says. */
  class Unpacker {
    constructor(sink, plainBytes, note) {
      this.sink = sink;
      this.plainBytes = plainBytes;
      this.note = note;
      this.head = new Uint8Array(0);
      this.files = null; // Until the whole list is there.
      this.index = -1;
      this.left = 0; // Of the file that is open.
      this.finished = 0;
    }

    async take(bytes) {
      if (this.files) return this.write(bytes);
      this.head = concat(this.head, bytes);
      const list = readList(this.head, this.plainBytes);
      if (!list) return undefined;
      const paths = list.files.map(([path]) => path);
      if (!share.arePaths(paths)) throw new HeldProblem("damaged", { why: "paths" });
      if (paths.length !== this.note.count || this.plainBytes - list.start !== this.note.bytes) throw new HeldProblem("damaged", { why: "note" });
      this.files = share.cleanPaths(paths).map((path, index) => ({ name: path.split("/").pop(), path, size: list.files[index][1] }));
      const rest = this.head.subarray(list.start);
      this.head = null;
      return this.write(rest);
    }

    async write(bytes) {
      let at = 0;
      while (this.finished < this.files.length) {
        if (this.left > 0) {
          if (at === bytes.length) return;
          const part = bytes.subarray(at, at + this.left);
          await this.sink.write(part);
          at += part.length;
          this.left -= part.length;
          continue;
        }
        if (this.index === this.finished) { // It is whole.
          await this.sink.end(this.index);
          this.finished++;
        } else {
          this.index++;
          this.left = this.files[this.index].size;
          await this.sink.start(this.index, this.files[this.index]);
        }
      }
    }
  }

  /** The content of these files. Any piece of it can be read again at any time. */
  class Packer {
    /** Throws a HeldProblem when they cannot go: tooManyFiles, badPaths, listTooLong. */
    constructor(files) {
      if (files.length > MAX_FILES) throw new HeldProblem("tooManyFiles", { max: MAX_FILES });
      const paths = share.cleanPaths(files.map(({ path, name }) => path || name));
      if (!share.arePaths(paths)) throw new HeldProblem("badPaths");
      const list = encoder.encode(JSON.stringify(files.map(({ size }, index) => [paths[index], size])));
      if (list.length > MAX_LIST_BYTES) throw new HeldProblem("tooManyFiles", { max: MAX_FILES });
      const length = new Uint8Array(4);
      new DataView(length.buffer).setUint32(0, list.length);
      this.head = concat(length, list);
      this.files = files;
      this.paths = paths;
      let at = this.head.length;
      this.starts = files.map(({ size }) => (at += size) - size);
      this.plainBytes = at;
      this.records = recordsOf(at);
    }

    async piece(number) {
      const from = number * PIECE;
      const piece = new Uint8Array(Math.min(PIECE, this.plainBytes - from));
      const to = from + piece.length;
      if (from < this.head.length) piece.set(this.head.subarray(from, to));
      // The last file that begins at this place or before it, then those behind it.
      let index = 0;
      for (let end = this.files.length; end - index > 1;) {
        const middle = (index + end) >> 1;
        if (this.starts[middle] <= from) index = middle;
        else end = middle;
      }
      for (; index < this.files.length && this.starts[index] < to; index++) {
        const start = this.starts[index];
        const first = Math.max(from, start);
        const length = Math.min(to, start + this.files[index].size) - first;
        if (length <= 0) continue;
        const bytes = await this.files[index].read(first - start, length).catch(() => null);
        if (bytes?.length !== length) throw new HeldProblem("changed"); // Or moved, or deleted.
        piece.set(bytes, first - from);
      }
      return piece;
    }
  }

  /* ---- Requests ---- */
  const nothingToSay = () => {};

  /** What both directions have in common: tries again, takes as many records at a time as the line can bear. */
  class Transfer {
    constructor({ crypto, fetch, clock, listener = nothingToSay }) {
      this.crypto = crypto;
      this.fetch = fetch;
      this.clock = clock;
      this.listener = listener;
      this.records = 0;
      this.next = 0;
      this.many = 1;
      this.ticket = null;
      this.renewals = 0;
      this.isWaiting = false;
      this.isStopped = false;
      this.request = null; // The one that is on its way.
      this.endPause = nothingToSay;
    }

    /** Bytes of the content that have got through. */
    get moved() {
      return Math.min(this.next * PIECE, this.plainBytes);
    }

    hurry() {
      this.endPause();
    }

    /** For good. run() then fails with "stopped". */
    stop() {
      if (this.isStopped) return; // What is on its way now is the goodbye.
      this.isStopped = true;
      this.request?.abort();
      this.endPause();
    }

    /** One request. Gives the JSON of the answer, or its bytes. Fails with a HeldProblem, "broken" when nobody has answered. */
    async ask(method, path, { body, type = "application/json", isFile = false, keepalive = false } = {}) {
      const { fetch } = this; // The one of the browser wants to be called without an object before it.
      const request = new AbortController();
      const late = this.clock.setTimeout(() => request.abort(), isFile || type !== "application/json" ? RECORDS_MS : ANSWER_MS);
      this.request = request;
      try {
        const answer = await fetch(path, {
          method, body, keepalive, signal: request.signal, cache: "no-store", credentials: "omit",
          headers: { ...(body ? { "Content-Type": type } : {}), ...(this.ticket ? { "X-Ticket": this.ticket } : {}) },
        });
        if (answer.ok) return isFile ? new Uint8Array(await answer.arrayBuffer()) : answer.status === 204 ? null : await answer.json();
        const { reason, ...detail } = await answer.json();
        // Without a reason it is not the server that speaks, but perhaps a proxy in front of it.
        throw typeof reason === "string" ? new HeldProblem(reason, detail) : new HeldProblem("broken");
      } catch (error) {
        throw error instanceof HeldProblem ? error : new HeldProblem("broken");
      } finally {
        this.clock.clearTimeout(late);
        this.request = null;
      }
    }

    /** Again and again until there is an answer. */
    async persist(step) {
      const began = this.clock.time();
      for (let tries = 0; ; tries++) {
        if (this.isStopped) throw new HeldProblem("stopped");
        try {
          const result = await step();
          this.waits(false);
          return result;
        } catch (error) {
          if (this.isStopped) throw new HeldProblem("stopped");
          const isBusy = error.reason === "busy";
          if (error.reason !== "broken" && !isBusy) throw error;
          if (this.clock.time() - began >= GIVE_UP_MS) throw new HeldProblem("lost");
          if (!isBusy || tries > 2) this.waits(true); // Being busy is over in a moment.
          await this.pause(isBusy ? PAUSES_MS[1] : PAUSES_MS[Math.min(tries, PAUSES_MS.length - 1)]);
        }
      }
    }
    waits(isWaiting) {
      if (isWaiting === this.isWaiting) return;
      this.isWaiting = isWaiting;
      this.listener();
    }
    pause(ms) {
      return new Promise((resolve) => {
        const timer = this.clock.setTimeout(resolve, ms);
        this.endPause = () => { this.clock.clearTimeout(timer); resolve(); };
      });
    }

    /** Runs a request with some records, and says how many the next one may have. */
    async measure(step) {
      const began = this.clock.time();
      try {
        const result = await step();
        const took = this.clock.time() - began;
        if (took < FAST_MS) this.many = Math.min(MOST_AT_ONCE, this.many * 2);
        else if (took > SLOW_MS) this.many = Math.max(1, this.many >> 1);
        return result;
      } catch (error) {
        this.many = 1;
        throw error;
      }
    }
    got(next) {
      this.next = next;
      this.renewals = 0;
      this.listener();
    }
  }

  /* ---- Downloading ---- */
  class Download extends Transfer {
    /** link: what readLink() gives. */
    constructor(options) {
      super(options);
      this.link = options.link;
      this.path = `/open/links/${this.link.id}`;
      this.note = null;
      this.unpacker = null;
      this.isWhole = false;
    }

    get finished() {
      return this.unpacker?.finished ?? 0;
    }

    /** Asks what there is, which costs none of the downloads. {note, plainBytes, secondsLeft, usedUp} */
    async look() {
      const found = await this.ask("GET", this.path);
      if (!isCount(found.plainBytes, 1, Number.MAX_SAFE_INTEGER)) throw new HeldProblem("damaged");
      this.note = await openLinkNote(this.crypto, this.link, found.note);
      this.plainBytes = found.plainBytes;
      this.records = recordsOf(found.plainBytes);
      return { note: this.note, plainBytes: found.plainBytes, secondsLeft: found.secondsLeft, usedUp: found.usedUp ?? null };
    }

    /** The sink is needed the first time. It is still open when this fails with a problem after which it can go on. */
    async run(sink) {
      this.key ??= await aesKey(this.crypto.subtle, this.note.key);
      if (!this.ticket) await this.begin();
      this.unpacker ??= new Unpacker(sink, this.plainBytes, this.note);
      let again = false;
      while (this.next < this.records) {
        const from = this.next;
        const count = Math.min(this.many, this.records - from);
        let bytes;
        try {
          bytes = await this.persist(() => this.measure(() => this.ask("GET", `${this.path}/records/${from}?count=${count}`, { isFile: true })));
        } catch (error) {
          if (error.reason !== "gone") throw error;
          await this.renew();
          continue;
        }
        const pieces = await this.open(bytes, from, count);
        if (!pieces) { // Once more, in case it was the way here.
          if (again) throw new HeldProblem("damaged", { why: "record" });
          again = true;
          continue;
        }
        again = false;
        for (const piece of pieces) {
          if (this.isStopped) throw new HeldProblem("stopped");
          await this.save(piece);
          this.got(this.next + 1);
        }
      }
      if (!this.isWhole) await this.saving(() => this.unpacker.sink.finish());
      this.isWhole = true;
      this.ask("DELETE", `${this.path}/downloads`).catch(nothingToSay); // Nothing is lost when nobody hears it.
    }

    async begin() {
      this.ticket = null;
      ({ ticket: this.ticket } = await this.persist(() => this.ask("POST", `${this.path}/downloads`)));
    }

    /** The server does not know the ticket any more, or there is nothing left to get. The link itself says which. */
    async renew() {
      if (++this.renewals > MOST_RENEWALS) throw new HeldProblem("gone");
      await this.persist(() => this.ask("GET", this.path));
      await this.begin();
    }

    /** The pieces in these records, or null when one of them is damaged. */
    async open(bytes, from, count) {
      const size = (number) => (number === this.records - 1 ? heldBytes(this.plainBytes) - number * RECORD : RECORD);
      const pieces = [];
      let at = 0;
      for (let number = from; number < from + count; number++) {
        const record = bytes.subarray(at, at += size(number));
        try {
          pieces.push(await openRecord(this.crypto, this.key, record, number, number === this.records - 1));
        } catch (error) {
          return null;
        }
      }
      return at === bytes.length ? pieces : null;
    }

    save(piece) {
      return this.saving(() => this.unpacker.take(piece));
    }
    async saving(step) {
      try {
        await step();
      } catch (error) {
        throw error instanceof HeldProblem ? error : new HeldProblem("saving", { error });
      }
    }
  }

  /* ---- Uploading ---- */
  /** What an inbox still takes, without beginning anything: {secondsLeft, bytesLeft, usedUp}. inbox: what readInbox() gives. */
  const lookAtInbox = (options) => new Transfer(options).ask("GET", `/open/inboxes/${options.inbox.id}`);
  /** How many bytes of that these files take up. Throws a HeldProblem when they cannot go, see Packer. */
  const roomFor = (files) => heldBytes(new Packer(files).plainBytes);

  class Upload extends Transfer {
    /**
     * inbox: what readInbox() gives. name: of the first file or folder. from: what the person calls themself. Throws a
     * HeldProblem when these files cannot go, see Packer.
     */
    constructor(options) {
      super(options);
      const { inbox, files, name, folders, from } = options;
      this.packer = new Packer(files);
      this.inbox = inbox;
      this.plainBytes = this.packer.plainBytes;
      this.records = this.packer.records;
      this.id = toBase64Url(randomBytes(this.crypto, 16));
      this.path = `/open/inboxes/${inbox.id}/parcels/${this.id}`;
      this.secret = randomBytes(this.crypto, 32);
      this.describes = {
        v: 1, key: toBase64Url(this.secret), name: cutToBytes(name.normalize("NFC"), MAX_NAME_BYTES), count: files.length, folders,
        bytes: files.reduce((sum, { size }) => sum + size, 0), from: Array.from(from.trim()).slice(0, MAX_FROM).join(""),
      };
      this.note = null;
      this.isWhole = false;
      this.isCancelled = false;
    }

    async run() {
      this.key ??= await aesKey(this.crypto.subtle, this.secret);
      this.note ??= toBase64Url(await sealInboxNote(this.crypto, this.inbox, this.id, this.describes));
      if (!this.ticket) await this.begin();
      while (!this.isWhole) {
        try {
          if (this.next < this.records) await this.send();
          else {
            await this.persist(() => this.ask("POST", `${this.path}/ready`));
            this.isWhole = true;
          }
        } catch (error) {
          if (error.reason === "other" && isCount(error.detail.received, 0, this.records)) this.next = error.detail.received;
          else if (error.reason === "gone") await this.renew();
          else throw error;
        }
      }
    }

    /** Some records. When the line breaks, the server says how far it has got, before all of them go again. */
    async send() {
      const from = this.next;
      const count = Math.min(this.many, this.records - from);
      const records = [];
      for (let number = from; number < from + count; number++) {
        records.push(await sealRecord(this.crypto, this.key, await this.packer.piece(number), number, number === this.records - 1));
      }
      const body = concat(...records);
      let isFirst = true;
      const received = await this.persist(async () => {
        if (!isFirst) {
          const there = (await this.ask("GET", this.path)).received;
          if (there !== from) return there;
        }
        isFirst = false;
        return (await this.measure(() => this.ask("PUT", `${this.path}/records/${from}`, { body, type: "application/octet-stream" }))).received;
      });
      if (!isCount(received, 0, this.records)) throw new HeldProblem("broken");
      this.got(received);
    }

    /** Also after the ticket was lost: the same words again give another one. */
    async begin() {
      this.ticket = null;
      const body = JSON.stringify({ id: this.id, note: this.note, plainBytes: this.plainBytes });
      const { ticket, received } = await this.persist(() => this.ask("POST", `/open/inboxes/${this.inbox.id}/parcels`, { body }));
      this.ticket = ticket;
      this.next = received;
    }

    async renew() {
      if (++this.renewals > MOST_RENEWALS) throw new HeldProblem("gone");
      await this.begin();
    }

    /** What is there already is deleted. isClosing: the page goes, and the browser sends this by itself. */
    async cancel(isClosing = false) {
      this.stop();
      if (!this.ticket || this.isWhole || this.isCancelled) return;
      this.isCancelled = true;
      await this.ask("DELETE", this.path, { keepalive: isClosing }).catch(nothingToSay); // Then it goes after an hour.
    }
  }

  return {
    HeldProblem, Download, Upload, readLink, readInbox, isPublicKey, lookAtInbox, roomFor, MAX_FILES,
    // For the tests and the vectors.
    internals: { heldBytes, recordsOf, PIECE, RECORD, MAX_NOTE_BYTES, sealRecord, openRecord, openLinkNote, sealInboxNote, readList, cutToBytes, Unpacker, Packer },
  };
});
