/*
 * Two devices, a server and a network that only exist here, for the tests of share-core.js.
 * The server keeps to the rules of docs/v1/SHARE.md as far as two people can notice them.
 */
import {createRequire} from 'node:module';
import {webcrypto} from 'node:crypto';

export const share = createRequire(import.meta.url)('../ClipCascade_Backend/src/main/resources/static/assets/js/share-core.js');

/** Time that only passes when told to. */
export class Clock {
  now = 0;
  timers = new Map();
  next = 1;
  setTimeout = (run, ms) => { this.timers.set(this.next, {at: this.now + ms, run}); return this.next++; };
  clearTimeout = timer => { this.timers.delete(timer); };
  async pass(ms) {
    const end = this.now + ms;
    for (;;) {
      await settle();
      const due = [...this.timers].filter(([, {at}]) => at <= end).sort(([one, a], [other, b]) => a.at - b.at || one - other)[0];
      if (!due) break;
      this.timers.delete(due[0]);
      this.now = Math.max(this.now, due[1].at);
      due[1].run();
    }
    this.now = end;
    await settle();
  }
}

const breathe = () => new Promise(resolve => setImmediate(resolve));
/** Long enough for everything under way that needs no time to pass. */
export async function settle() { for (let i = 0; i < 40; i++) await breathe(); }
export async function until(condition, what = String(condition)) {
  for (let i = 0; i < 200000; i++) {
    if (condition()) return;
    await breathe();
  }
  throw new Error(`Waited too long for: ${what}`);
}

/* ---- The server ---- */
export class Server {
  constructor({relayLimit = -1, sendsTooMany = 0} = {}) { Object.assign(this, {relayLimit, sendsTooMany, rooms: new Map(), sockets: [], frames: [], seen: [], relayed: 0, count: 0}); }

  /** change(frame, from) can replace what is passed on: return a list of frames, or nothing to leave it as it is. */
  change = () => {};

  connect = () => {
    const socket = {
      bufferedAmount: 0, room: null, isOpen: true,
      send: data => { if (socket.isOpen) this.take(socket, data); },
      close: (code = 1005) => this.closed(socket, code),
      tell: data => queueMicrotask(() => { if (socket.isOpen) socket.onmessage?.({data: typeof data === 'string' || data instanceof ArrayBuffer ? data : JSON.stringify(data)}); }),
    };
    this.sockets.push(socket);
    queueMicrotask(() => socket.onopen?.());
    return socket;
  };
  /** forgets: like the server of 3.11.0, which kept nobody's place once the two had begun. */
  closed(socket, code) {
    if (!socket.isOpen) return;
    const {room} = socket;
    if (room?.holds && !room.relayed) { // Either one may come back.
      const [one, other] = room.host === socket ? ['host', room.guest] : ['guest', room.host];
      socket.room = room[one] = null;
      room[`${one}Away`] = true;
      other?.tell({type: 'AWAY', seconds: 60});
    } else if (room?.host === socket && !room.hostSpoke) { // It may come back.
      socket.room = room.host = null;
      room.guest?.tell({type: 'AWAY', seconds: 60});
    } else this.leave(socket);
    socket.isOpen = false;
    queueMicrotask(() => socket.onclose?.({code}));
  }
  leave(socket) {
    const {room} = socket;
    if (!room) return;
    socket.room = null;
    if (!room.host && !room.hostSpoke) { this.withoutGuest(room); return; }
    const other = room.host === socket ? room.guest : room.host;
    this.rooms.delete(room.code);
    if (other) { other.room = null; other.tell({type: 'LEFT'}); }
  }
  open(host) {
    const code = String(100000 + ++this.count);
    const id = Buffer.alloc(16, this.count).toString('base64url');
    host.room = {host, guest: null, code, id, resume: `resume ${id}`, hostSpoke: false};
    this.rooms.set(code, host.room);
    this.show(host.room);
  }
  show({host, code, id, resume}) { host.tell({type: 'ROOM', code, id, ...(this.isOld ? {} : {resume}), expiresInSeconds: 600}); }
  limit() { return {relayLimitBytes: this.relayLimit, ...(this.usedUp ? {usedUp: this.usedUp} : {})}; }
  introduce(room) {
    const {host, guest} = room;
    room.holds = !this.forgets && host.holds && guest.holds;
    room.guestResume = room.holds ? `guest ${room.id}` : null;
    host.tell({type: 'PEER', ...this.limit(), ...(room.holds ? {resume: room.resume} : {})});
    guest.tell({type: 'PEER', ...this.limit(), ...(room.holds ? {resume: room.guestResume} : {})});
  }
  withoutGuest(room) { Object.assign(room, {guest: null, guestAway: false, holds: false, guestResume: null}); }
  /** Someone is back on another line. */
  back(room, one, socket) {
    if (room[one]) { room[one].room = null; room[one].close(1001); }
    room[one] = socket;
    room[`${one}Away`] = false;
    socket.room = room;
    if (room.host && room.guest) for (const each of [room.host, room.guest]) each.tell({type: 'BACK', ...this.limit()});
    else socket.tell({type: 'AWAY', seconds: 60});
  }
  /** What the real server does after a minute. */
  waitedLongEnough() {
    for (const room of [...this.rooms.values()]) {
      const {host, guest} = room;
      if (!host && guest && !room.hostSpoke) { this.leave(guest); guest.tell({type: 'NO_ROOM', away: true}); }
      else if (!host && !guest && !room.hostSpoke) this.withoutGuest(room);
      else if (room.holds && (!host || !guest)) {
        this.rooms.delete(room.code);
        for (const one of [host, guest]) if (one) { one.room = null; one.tell({type: 'LEFT'}); }
      }
    }
  }
  take(socket, data) {
    const {room} = socket;
    const other = room && (room.host === socket ? room.guest : room.host);
    const from = room && room.host === socket ? 'host' : 'guest';
    if (typeof data !== 'string') {
      if (!other || socket.refused) return;
      const cost = Math.max(data.length, 256);
      if (this.relayLimit === 0 || this.relayLimit > 0 && this.relayed + cost > this.relayLimit * 1.001 + 65536) {
        for (const one of [socket, other]) {
          if (!one.refused) one.tell({type: 'RELAY_REFUSED', limitBytes: this.relayLimit, usedUp: this.usedUp ?? 'pair'});
          one.refused = true;
        }
        return;
      }
      this.relayed += cost;
      room.relayed = true;
      const bytes = Uint8Array.from(data).buffer;
      for (const frame of this.change(bytes, from) ?? [bytes]) { this.frames.push([from, frame]); other.tell(frame); }
      return;
    }
    const frame = JSON.parse(data);
    this.seen.push([from, frame]);
    if (frame.type === 'HOST' || frame.type === 'JOIN') socket.holds = frame.holds === true;
    if (frame.type === 'HOST' && !room) {
      const held = frame.paired && [...this.rooms.values()].find(({resume, holds}) => holds && frame.resume === resume);
      if (held) return this.back(held, 'host', socket);
      const before = [...this.rooms.values()].find(({resume, hostSpoke}) => frame.resume === resume && !hostSpoke);
      if (!before) return this.open(socket);
      if (before.host) { before.host.room = null; before.host.close(1001); }
      before.host = socket;
      socket.room = before;
      this.show(before);
      if (before.guest) this.introduce(before);
      return;
    }
    if (frame.type === 'JOIN' && !room) {
      if (frame.resume) {
        const held = [...this.rooms.values()].find(({guestResume}) => guestResume === frame.resume);
        return held ? this.back(held, 'guest', socket) : socket.tell({type: 'NO_ROOM'});
      }
      if (this.sendsTooMany) return socket.tell({type: 'TOO_MANY', minutes: this.sendsTooMany, reason: this.reason});
      const found = [...this.rooms.values()].find(({code, id, guest, guestAway}) => !guest && !guestAway && (frame.id ? id === frame.id : code === frame.code));
      if (!found) return socket.tell({type: 'NO_ROOM'});
      found.guest = socket;
      socket.room = found;
      if (found.host) this.introduce(found);
      else socket.tell({type: 'AWAY', seconds: 60});
      return;
    }
    if (frame.type === 'SIGNAL' && room && from === 'host') room.hostSpoke = true;
    if (frame.type === 'SIGNAL' && other) {
      const changed = this.change(frame.body, from); // Without a number, or the other device would only wait for what is missing.
      for (const one of changed ?? [frame.body]) other.tell({type: 'SIGNAL', ...(this.forgets || changed || frame.i === undefined ? {} : {i: frame.i}), body: one});
    }
    if (frame.type === 'REJECT' && (other || room?.guestAway) && from === 'host') {
      if (other) { other.room = null; other.tell({type: 'REJECTED'}); }
      this.rooms.delete(room.code);
      this.open(socket);
    }
    if (frame.type === 'LEAVE') this.leave(socket);
  }
}

/* ---- WebRTC ---- */
export class Network {
  peers = [];
  works = true;
  /** Records of this many bytes at most wait on the way, the rest in the sender's buffer. */
  createPeer = () => {
    const network = this;
    const peer = {
      connectionState: 'new', channel: null, isClosed: false,
      createDataChannel(label) { return this.channel = network.channel(label); },
      async createOffer() { return {type: 'offer', sdp: `offer ${network.peers.indexOf(peer)}`}; },
      async createAnswer() { return {type: 'answer', sdp: `answer ${network.peers.indexOf(peer)}`}; },
      async setLocalDescription(description) {
        this.localDescription = description;
        queueMicrotask(() => {
          peer.onicecandidate?.({candidate: {toJSON: () => ({candidate: `candidate of ${network.peers.indexOf(peer)}`, sdpMid: '0', sdpMLineIndex: 0})}});
          peer.onicecandidate?.({candidate: null});
        });
      },
      async setRemoteDescription({type, sdp}) {
        const [kind, index] = sdp.split(' ');
        if (kind !== type) throw new Error('wrong description');
        this.other = network.peers[Number(index)];
      },
      async addIceCandidate() {
        this.reachable = true;
        network.link(peer);
      },
      close() {
        if (this.isClosed) return;
        this.isClosed = true;
        if (network.works) queueMicrotask(() => peer.other?.channel && network.shut(peer.other));
      },
    };
    this.peers.push(peer);
    return peer;
  };
  link(peer) {
    const {other} = peer;
    if (!this.works || !peer.reachable || !other?.reachable || !other.other || peer.connectionState === 'connected') return;
    const [host, guest] = peer.channel ? [peer, other] : [other, peer];
    guest.channel = this.channel(host.channel.label);
    guest.channel.to = host.channel;
    host.channel.to = guest.channel;
    for (const one of [guest, host]) this.become(one, 'connected');
    guest.ondatachannel?.({channel: guest.channel});
    for (const {channel} of [host, guest]) { channel.readyState = 'open'; channel.onopen?.(); }
  }
  channel(label) {
    const network = this;
    return {
      label, readyState: 'connecting', bufferedAmount: 0, sent: 0,
      send(data) {
        if (this.readyState !== 'open') throw new Error('not open');
        if (!network.works) return;
        this.sent++;
        const copy = Uint8Array.from(data).buffer;
        this.bufferedAmount += copy.byteLength;
        setImmediate(() => {
          this.bufferedAmount -= copy.byteLength;
          if (this.bufferedAmount <= this.bufferedAmountLowThreshold) this.onbufferedamountlow?.();
          if (network.works) this.to.onmessage?.({data: copy});
        });
      },
    };
  }
  become(peer, state) { peer.connectionState = state; peer.onconnectionstatechange?.(); }
  shut(peer) {
    if (peer.channel.readyState === 'closed') return;
    peer.channel.readyState = 'closed';
    peer.channel.onclose?.();
  }
  /** The two devices no longer reach each other. */
  lose(state = 'disconnected') { this.works = false; for (const peer of this.peers) if (!peer.isClosed) this.become(peer, state); }
  recover() { this.works = true; for (const peer of this.peers) if (!peer.isClosed) this.become(peer, 'connected'); }
}

/* ---- A person with a device ---- */
export class Person {
  constructor(world, role, options = {}) {
    Object.assign(this, {world, events: [], texts: [], seen: [], unseen: [], transfers: new Map(), states: []});
    this.session = new share.Session({
      role, device: {name: `${role} device`, kind: 'browser'}, crypto: share.webCrypto(webcrypto), clock: world.clock,
      openSocket: world.server.connect, createPeer: world.network.createPeer, ...options,
      listener: event => {
        this.events.push(event);
        if (event.type === 'state') { this.state = event.state; this.states.push(event.state.phase); }
        if (event.type === 'text') this.texts.push(event.text);
        if (event.type === 'seen') this.seen.push(event.id);
        if (event.type === 'unseen') this.unseen.push(event.id);
        if (event.type === 'transfer') {
          this.transfers.set(event.transfer.t, event.transfer);
          this.onTransfer?.(event.transfer);
        }
      },
    });
    this.session.start();
  }
  get phase() { return this.state.phase; }
  get reason() { return this.state.ending?.reason; }
  is(phase) { return until(() => this.phase === phase, `${phase}, not ${this.phase} ${this.reason ?? ''} ${this.state.ending?.error?.stack ?? ''}`); }
  transfer(t, status) { return until(() => this.transfers.get(t)?.status === status, `transfer ${t} ${status}`); }
  /** Says yes to every offer, and keeps what comes. */
  takesEverything(more = {}) {
    this.saved = [];
    this.onTransfer = ({t, direction, status}) => {
      if (direction === 'in' && status === 'offered') queueMicrotask(() => this.session.accept(t, this.sink(more)));
    };
  }
  sink(more = {}) {
    const files = [];
    return {
      start: (index, {name}) => { files[index] = {name, parts: []}; },
      write: bytes => { files.at(-1).parts.push(Uint8Array.from(bytes)); },
      end: () => {}, finish: () => { this.saved.push(...files.map(({name, parts}) => ({name, bytes: Buffer.concat(parts)}))); },
      abort: () => { this.aborted = (this.aborted ?? 0) + 1; }, ...more,
    };
  }
}

export function world({relayLimit, sendsTooMany, ...more} = {}) {
  return {server: Object.assign(new Server({relayLimit, sendsTooMany}), more), network: new Network(), clock: new Clock()};
}

/** A host and a guest who scanned the code or typed the digits, up to where the host is asked. */
export async function meet(place, {scanned = true, host = {}, guest = {}} = {}) {
  const lan = new Person(place, 'host', host);
  await lan.is('waiting');
  const {id, code, secret} = lan.state.room;
  const minh = new Person(place, 'guest', {join: scanned ? {id, secret} : {code}, ...guest});
  return {lan, minh};
}
export async function pair(place, options) {
  const people = await meet(place, options);
  await people.lan.is('asking');
  await people.minh.is('confirming');
  people.lan.session.approve();
  people.minh.session.approve(); // Only asked with typed digits.
  await people.lan.is('ready');
  await people.minh.is('ready');
  return people;
}

export function file(name, bytes, more = {}) {
  const content = typeof bytes === 'number' ? Uint8Array.from({length: bytes}, (_, index) => index * 7 + (index >> 8)) : Uint8Array.from(Buffer.from(bytes));
  return {name, size: content.length, type: 'application/octet-stream', content, read: async (offset, length) => content.slice(offset, offset + length), ...more};
}
