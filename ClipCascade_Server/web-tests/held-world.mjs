/*
 * For the tests of the pages of links: the owner of a link, written with Node's own cryptography from docs/v1/HELD.md
 * alone, and a server that only exists here and answers as section 6 says.
 */
import {createCipheriv, createDecipheriv, createECDH, createHmac, randomBytes, timingSafeEqual} from 'node:crypto';

const PIECE = 1024 * 1024;
export const random = length => new Uint8Array(randomBytes(length));
export const b64u = bytes => Buffer.from(bytes).toString('base64url');
const heldBytes = plainBytes => plainBytes + 28 * Math.ceil(plainBytes / PIECE);

/* ---- The owner ---- */
function hkdf(input, info) {
  const secret = createHmac('sha256', Buffer.alloc(32)).update(input).digest();
  return createHmac('sha256', secret).update(info).update(Buffer.from([1])).digest();
}
function seal(key, plain, additionalData) {
  const nonce = randomBytes(12);
  const cipher = createCipheriv('aes-256-gcm', key, nonce).setAAD(additionalData);
  return Buffer.concat([nonce, cipher.update(plain), cipher.final(), cipher.getAuthTag()]);
}
function unseal(key, sealed, additionalData) {
  const cipher = createDecipheriv('aes-256-gcm', key, sealed.subarray(0, 12)).setAAD(additionalData).setAuthTag(sealed.subarray(-16));
  return Buffer.concat([cipher.update(sealed.subarray(12, -16)), cipher.final()]);
}
const placeOf = (number, isLast) => {
  const place = Buffer.alloc(9);
  place.writeBigUInt64BE(BigInt(number));
  place[8] = isLast ? 1 : 0;
  return Buffer.concat([Buffer.from('clipcascade held v1'), place]);
};

/**
 * {id, hash, note, plainBytes, count, record(number)} for files as share-save.js gives them. Whatever the paths are, so
 * that a test can send bad ones. read() of a file is asked for one piece after the other, so it can be a large one.
 */
export function linkOf(files, {name = 'Ảnh Đà Lạt', folders = 1, from = 'Máy của Lan', ...lies} = {}) {
  const [id, secret, key] = [randomBytes(16), randomBytes(32), randomBytes(32)];
  const list = Buffer.from(JSON.stringify(files.map(({path, size}) => [path, size])));
  const length = Buffer.alloc(4);
  length.writeUInt32BE(list.length);
  const parts = [{size: list.length + 4, read: async (offset, bytes) => Buffer.concat([length, list]).subarray(offset, offset + bytes)}, ...files];
  const plainBytes = parts.reduce((sum, {size}) => sum + size, 0);
  const count = Math.ceil(plainBytes / PIECE);
  async function piece(number) {
    const [from, to] = [number * PIECE, Math.min(plainBytes, (number + 1) * PIECE)];
    const found = [];
    let start = 0;
    for (const {size, read} of parts) {
      const [first, end] = [Math.max(from, start), Math.min(to, start + size)];
      if (first < end) found.push(await read(first - start, end - first));
      start += size;
    }
    return Buffer.concat(found);
  }
  const note = {v: 1, key: b64u(key), name, count: files.length, folders, bytes: files.reduce((sum, {size}) => sum + size, 0), from, ...lies};
  const own = Buffer.from('clipcascade link v1');
  return {
    id: b64u(id), hash: `#1,${b64u(id)},${b64u(secret)}`, plainBytes, count,
    note: b64u(seal(hkdf(secret, own), Buffer.from(JSON.stringify(note)), Buffer.concat([own, id]))),
    record: async number => seal(key, await piece(number), placeOf(number, number === count - 1)),
  };
}
/** The same with all records at once. */
export async function sealedLink(files, more) {
  const link = linkOf(files, more);
  return {...link, records: await Promise.all(Array.from({length: link.count}, (_, number) => link.record(number)))};
}

/** {id, hash, key} of a link to send with. */
export function newInbox() {
  const key = createECDH('prime256v1');
  key.generateKeys();
  const id = b64u(randomBytes(16));
  return {id, key, hash: `#1,${id},${b64u(key.getPublicKey())}`};
}
export function openInboxNote({id, key}, parcel, note) {
  const sealed = Buffer.from(note, 'base64url');
  const [point, own] = [sealed.subarray(0, 65), Buffer.from('clipcascade inbox v1')];
  const secret = hkdf(key.computeSecret(point), Buffer.concat([own, point, key.getPublicKey()]));
  return JSON.parse(unseal(secret, sealed.subarray(65), Buffer.concat([own, Buffer.from(parcel, 'base64url'), Buffer.from(id, 'base64url')])));
}
/** [[path, content]] of these records. */
export function openRecords(note, records) {
  const key = Buffer.from(note.key, 'base64url');
  const plain = Buffer.concat(records.map((record, number) => unseal(key, record, placeOf(number, number === records.length - 1))));
  let at = 4 + plain.readUInt32BE(0);
  return JSON.parse(plain.subarray(4, at)).map(([path, size]) => [path, plain.subarray(at, at += size)]);
}

/* ---- The server ---- */
class Refused {
  constructor(status, reason, more = {}) { Object.assign(this, {status, body: {reason, ...more}}); }
}
const gone = () => new Refused(404, 'gone');

export class HeldServer {
  links = new Map();
  inboxes = new Map();
  parcels = new Map();
  tickets = new Map(); // By ticket, what it is for.
  asked = [];
  requests = [];
  taken = 0;
  usedUp = null; // "day" or "month".
  /** "before", "after" and "middle" break the line, "proxy" is an answer of somebody else, "busy" and {status, reason} refuse. */
  fault = () => null;
  damage = () => false;

  addLink(link, {downloads = 0, secondsLeft = 86400} = {}) {
    this.links.set(link.id, {...link, downloads, secondsLeft});
  }
  addInbox({bytesLeft = 1024 * PIECE, secondsLeft = 86400} = {}) {
    const inbox = newInbox();
    this.inboxes.set(inbox.id, {bytesLeft, secondsLeft});
    return inbox;
  }

  fetch = async (address, options) => {
    const {method, headers, body, signal} = options;
    this.asked.push(`${method} ${address}`);
    this.requests.push(options);
    const fault = this.fault(method, address, this.asked.length);
    await new Promise(resolve => setImmediate(resolve));
    if (signal?.aborted || fault === 'before') throw new TypeError('Failed to fetch');
    if (fault === 'proxy') return new Response('<html>Bad gateway</html>', {status: 502});
    if (fault === 'busy') return Response.json({reason: 'busy'}, {status: 429});
    if (fault?.status) return Response.json({...fault, status: undefined}, {status: fault.status});
    let answer;
    try {
      answer = this.answer(method, new URL(address, 'https://clip.test'), headers['X-Ticket'], body);
    } catch (refused) {
      if (!(refused instanceof Refused)) throw refused;
      return Response.json(refused.body, {status: refused.status});
    }
    if (fault === 'after' || fault === 'middle') throw new TypeError('Failed to fetch');
    return answer === null ? new Response(null, {status: 204}) : answer instanceof Uint8Array ? new Response(answer) : Response.json(answer);
  };

  answer(method, {pathname, searchParams}, ticket, body) {
    const [, open, kind, id, , parcel, action, number] = pathname.split('/');
    if (open !== 'open') throw new Error(`The page asked for ${pathname}`);
    if (kind === 'links') return this.link(method, id, pathname.split('/').slice(4), searchParams, ticket);
    return this.inbox(method, id, parcel, action, Number(number), ticket, body);
  }

  ticketFor(what) {
    const ticket = b64u(randomBytes(16));
    this.tickets.set(ticket, what);
    return ticket;
  }
  need(ticket, what) {
    const [given, own] = [Buffer.from(String(this.tickets.get(ticket))), Buffer.from(what)];
    if (given.length !== own.length || !timingSafeEqual(given, own)) throw gone();
  }

  link(method, id, [what, number], query, ticket) {
    const link = this.links.get(id);
    if (!link) throw gone();
    const isOpen = link.downloads === 0 || this.taken < link.downloads;
    if (what === 'records') {
      this.need(ticket, id);
      const from = Number(number);
      return new Uint8Array(Buffer.concat(link.records.slice(from, from + Number(query.get('count'))).map((record, index) => {
        if (!this.damage(from + index)) return record;
        const damaged = Buffer.from(record);
        damaged[20] ^= 1;
        return damaged;
      })));
    }
    if (method === 'DELETE') {
      this.need(ticket, id);
      this.tickets.delete(ticket);
      return null;
    }
    if (!isOpen) throw gone();
    if (method === 'GET') return {note: link.note, plainBytes: link.plainBytes, secondsLeft: link.secondsLeft, ...(this.usedUp ? {usedUp: this.usedUp} : {})};
    if (this.usedUp) throw new Refused(429, 'usedUp', {until: this.usedUp});
    this.taken++;
    return {ticket: this.ticketFor(id)};
  }

  inbox(method, id, parcelId, action, number, ticket, body) {
    const inbox = this.inboxes.get(id);
    const parcel = this.parcels.get(parcelId);
    if (parcelId === undefined) {
      if (!inbox) throw gone();
      if (method === 'GET') return {...inbox, ...(this.usedUp ? {usedUp: this.usedUp} : {})};
      const announced = JSON.parse(body);
      const before = this.parcels.get(announced.id);
      if (before ? before.note !== announced.note : heldBytes(announced.plainBytes) > inbox.bytesLeft) throw before ? new Refused(409, 'exists') : new Refused(429, 'full');
      if (!before) this.parcels.set(announced.id, {...announced, records: [], isReady: false});
      const {records, plainBytes} = this.parcels.get(announced.id);
      return {ticket: this.ticketFor(announced.id), received: records.length, records: Math.ceil(plainBytes / PIECE)};
    }
    this.need(ticket, parcelId);
    if (!parcel) throw gone();
    if (action === 'ready') {
      if (parcel.records.length < Math.ceil(parcel.plainBytes / PIECE)) throw new Refused(409, 'other', {received: parcel.records.length});
      parcel.isReady = true;
      return null;
    }
    if (parcel.isReady) throw gone();
    if (method === 'GET') return {received: parcel.records.length};
    if (method === 'DELETE') {
      this.parcels.delete(parcelId);
      return null;
    }
    if (number !== parcel.records.length) throw new Refused(409, 'other', {received: parcel.records.length});
    const all = Buffer.from(body);
    for (let at = 0; at < all.length; at += PIECE + 28) parcel.records.push(all.subarray(at, at + PIECE + 28));
    return {received: parcel.records.length};
  }
}
