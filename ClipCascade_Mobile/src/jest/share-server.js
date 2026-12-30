// The server's part of docs/v1/SHARE.md for Jest: rooms for two, reached
// through a stand-in for WebSocket. And somebody on the other side, who runs the
// same share-core.js as the web page.
const {webcrypto} = require('crypto');
const core = require('../share/share-core');

// Nobody has to wait for somebody whose code is still good for ten minutes.
const clock = {setTimeout: (run, ms) => { const timer = setTimeout(run, ms); timer.unref?.(); return timer; }, clearTimeout};

class ShareServer {
  rooms = [];
  sockets = [];
  relayLimit = -1;
  usedUp = undefined;
  codes = 100000;
  refuses = false; // nobody answers

  // Takes the place of the global WebSocket.
  get WebSocket() {
    const server = this;
    return class {
      constructor(url) {
        this.url = url;
        server.sockets.push(this);
        setTimeout(() => (server.refuses ? this.onclose?.({code: 1006}) : this.onopen?.()), 0);
      }
      send(data) { server.take(this, data); }
      close() { server.lose(this); }
      // The network is gone, and the phone hears it.
      drop() {
        server.lose(this);
        setTimeout(() => this.onclose?.({code: 1006}), 0);
      }
      tell(data) {
        const message = typeof data === 'object' && !(data instanceof ArrayBuffer) ? JSON.stringify(data) : data;
        setTimeout(() => this.onmessage?.({data: message}), 0);
      }
    };
  }

  open(host) {
    this.codes += 1;
    host.room = {host, code: String(this.codes), id: Buffer.alloc(16, this.codes % 256).toString('base64url'), resume: `resume ${this.codes}`};
    this.rooms.push(host.room);
    this.show(host.room);
  }
  show({host, code, id, resume}) { host.tell({type: 'ROOM', code, id, resume, expiresInSeconds: 600}); }
  introduce(room) {
    const {host, guest} = room;
    room.holds = host.holds && guest.holds;
    room.stays = room.holds && host.stays && guest.stays;
    room.bytes = 0;
    for (const one of [host, guest]) {
      const resume = room.holds ? (one === host ? room.resume : `guest ${room.resume}`) : undefined;
      one.tell({type: 'PEER', relayLimitBytes: this.relayLimit, usedUp: this.usedUp, resume, ...(room.stays ? {seconds: 120} : {})});
    }
  }
  // Someone is with the other one again, on another line.
  back(room, side, socket) {
    if (room[side]) room[side].room = null;
    room[side] = socket;
    socket.room = room;
    const more = room.stays ? {relayedBytes: room.bytes, signalsLeft: 128 * 1024} : {};
    if (room.host && room.guest) for (const one of [room.host, room.guest]) one.tell({type: 'BACK', relayLimitBytes: this.relayLimit, ...more});
    else socket.tell({type: 'AWAY', seconds: 60});
  }

  // Without a goodbye the room of a host stays until it comes back.
  lose(socket) {
    const {room} = socket;
    if (room?.holds && (room.stays || !room.relayed)) {
      const side = room.host === socket ? 'host' : 'guest';
      socket.room = null;
      room[side] = null;
      (room.host ?? room.guest)?.tell({type: 'AWAY', seconds: 60});
      return;
    }
    if (room?.host !== socket || room.hostSpoke) {
      this.leave(socket);
      return;
    }
    socket.room = null;
    room.host = null;
    room.guest?.tell({type: 'AWAY', seconds: 60});
  }

  leave(socket) {
    const {room} = socket;
    if (!room) return;
    socket.room = null;
    if (!room.host) {
      room.guest = null;
      return;
    }
    this.rooms = this.rooms.filter(one => one !== room);
    const other = room.host === socket ? room.guest : room.host;
    if (!other) return;
    other.room = null;
    other.tell({type: 'LEFT'});
  }

  take(socket, data) {
    const {room} = socket;
    const other = room && (room.host === socket ? room.guest : room.host);
    if (typeof data !== 'string') {
      if (room) {
        room.relayed = true;
        room.bytes += Math.max(256, data.length);
        this.onRelay?.(room.bytes);
      }
      other?.tell(Uint8Array.from(data).buffer);
      return;
    }
    const frame = JSON.parse(data);
    if (frame.type === 'HOST' || frame.type === 'JOIN') {
      socket.holds = frame.holds;
      socket.stays = frame.stays;
      const side = frame.type === 'HOST' ? 'host' : 'guest';
      const held = (frame.paired || side === 'guest') && frame.resume &&
        this.rooms.find(({holds, resume}) => holds && frame.resume === (side === 'host' ? resume : `guest ${resume}`));
      if (held) {
        this.back(held, side, socket);
        return;
      }
    }
    if (frame.type === 'HOST') {
      const before = this.rooms.find(({resume}) => resume === frame.resume);
      if (before) {
        if (before.host) before.host.room = null;
        before.host = socket;
        socket.room = before;
        this.show(before);
        if (before.guest) this.introduce(before);
      } else this.open(socket);
    }
    if (frame.type === 'LEAVE') this.leave(socket);
    if (frame.type === 'SIGNAL') {
      if (room?.host === socket) room.hostSpoke = true;
      other?.tell(frame);
    }
    if (frame.type === 'REJECT' && other) {
      other.room = null;
      other.tell({type: 'REJECTED'});
      this.rooms = this.rooms.filter(one => one !== room);
      this.open(socket);
    }
    if (frame.type === 'JOIN') {
      const found = this.rooms.find(({id, code, guest}) => !guest && (frame.id ? frame.id === id : frame.code === code));
      if (!found) {
        socket.tell({type: 'NO_ROOM'});
        return;
      }
      found.guest = socket;
      socket.room = found;
      if (found.host) this.introduce(found);
      else socket.tell({type: 'AWAY', seconds: 60});
    }
  }

  // {session, state, texts, transfers, saved}. Without a wire all goes through the server.
  // theirs: another version of share-core.js.
  somebody(role, join, wire = null, theirs = core) {
    const person = {texts: [], transfers: [], saved: [], paths: [], state: {}};
    person.session = new theirs.Session({
      role, join, clock, device: {name: 'Chrome, Windows', kind: 'browser'}, crypto: theirs.webCrypto(webcrypto),
      createPeer: () => wire?.peer() ?? null, openSocket: () => new this.WebSocket('other'),
      listener: event => {
        if (event.type === 'state') person.state = event.state;
        if (event.type === 'text') person.texts.push(event.text);
        if (event.type === 'transfer') person.transfers.push(event.transfer);
      },
    });
    person.sink = () => {
      let parts;
      return {
        start: (index, {path}) => { parts = []; person.paths.push(path); }, write: bytes => { parts.push(Uint8Array.from(bytes)); },
        end: () => { person.saved.push(Buffer.concat(parts)); }, finish: () => {}, abort: () => {},
      };
    };
    person.session.start();
    return person;
  }
}

// A direct connection between that somebody and the native half of the phone:
// phone.js calls join() and the methods whose names start with "native". After a
// break the two make another one.
class Wire {
  constructor(phone) { this.phone = phone; }

  // Whoever comes first waits here for the other one.
  meet(side, value) {
    if (!this.next || side in this.next) this.next = {};
    this.next[side] = value;
    return this.next;
  }
  join(line) {
    const pair = this.meet('line', line);
    return {
      send: bytes => { setTimeout(() => pair.channel?.onmessage?.({data: Uint8Array.from(bytes).buffer}), 0); },
      close: () => { pair.channel?.onclose?.(); },
      madeHere: () => { pair.madeByPhone = this.madeByPhone = true; },
      open: () => this.open(pair),
    };
  }

  peer() {
    const {phone} = this;
    const channel = {
      label: 'clipcascade', readyState: 'connecting', bufferedAmount: 0,
      send(data) {
        const bytes = Buffer.from(data);
        setTimeout(() => { if (!pair.isCut) phone.receive(pair.line, bytes); }, 0);
      },
    };
    const other = {
      connectionState: 'new',
      createDataChannel: () => channel,
      createOffer: async () => ({type: 'offer', sdp: 'an offer'}),
      createAnswer: async () => ({type: 'answer', sdp: 'an answer'}),
      setLocalDescription: async description => { other.localDescription = description; },
      setRemoteDescription: async ({type}) => { if (type === 'answer') setTimeout(() => this.open(pair), 0); },
      addIceCandidate: async candidate => { this.heard = candidate; },
      close: () => { if (pair.line && !pair.isCut) phone.say(pair.line, 'closed'); },
    };
    const pair = this.meet('other', other);
    pair.channel = channel;
    return other;
  }

  // Which side made the channel shows in who hears about it.
  open(pair) {
    if (this.isBlocked || !pair.line || !pair.other) return;
    const {phone} = this;
    const {line, other, channel, madeByPhone} = pair;
    this.pair = pair;
    if (madeByPhone) other.ondatachannel({channel});
    else phone.say(line, 'channel', {label: channel.label});
    phone.say(line, 'connection', {state: 'connected'});
    phone.say(line, 'open');
    channel.readyState = 'open';
    channel.onopen?.();
  }

  // The network is gone, and both hear it. While it isBlocked they cannot make another one.
  cut() {
    const {pair} = this;
    pair.isCut = true;
    pair.channel.readyState = 'closed';
    this.phone.say(pair.line, 'closed');
    pair.channel.onclose?.();
  }
}

module.exports = ShareServer;
module.exports.Wire = Wire;
