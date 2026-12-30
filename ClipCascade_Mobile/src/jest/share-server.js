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
    for (const one of [host, guest]) {
      const resume = room.holds ? (one === host ? room.resume : `guest ${room.resume}`) : undefined;
      one.tell({type: 'PEER', relayLimitBytes: this.relayLimit, usedUp: this.usedUp, resume});
    }
  }
  // Someone is with the other one again, on another line.
  back(room, side, socket) {
    if (room[side]) room[side].room = null;
    room[side] = socket;
    socket.room = room;
    if (room.host && room.guest) for (const one of [room.host, room.guest]) one.tell({type: 'BACK', relayLimitBytes: this.relayLimit});
    else socket.tell({type: 'AWAY', seconds: 60});
  }

  // Without a goodbye the room of a host stays until it comes back.
  lose(socket) {
    const {room} = socket;
    if (room?.holds && !room.relayed) {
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
      if (room) room.relayed = true;
      other?.tell(Uint8Array.from(data).buffer);
      return;
    }
    const frame = JSON.parse(data);
    if (frame.type === 'HOST' || frame.type === 'JOIN') {
      socket.holds = frame.holds;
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
  somebody(role, join, wire = null) {
    const person = {texts: [], transfers: [], saved: [], state: {}};
    person.session = new core.Session({
      role, join, clock, device: {name: 'Chrome, Windows', kind: 'browser'}, crypto: core.webCrypto(webcrypto),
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
        start: () => { parts = []; }, write: bytes => { parts.push(Uint8Array.from(bytes)); },
        end: () => { person.saved.push(Buffer.concat(parts)); }, finish: () => {}, abort: () => {},
      };
    };
    person.session.start();
    return person;
  }
}

// A direct connection between that somebody and the native half of the phone:
// phone.js calls the methods whose names start with "native".
class Wire {
  constructor(phone) { this.phone = phone; }

  peer() {
    const wire = this;
    this.channel = {
      label: 'clipcascade', readyState: 'connecting', bufferedAmount: 0,
      send(data) {
        const bytes = Buffer.from(data);
        setTimeout(() => wire.phone.receive(wire.line, bytes), 0);
      },
    };
    this.other = {
      createDataChannel: () => this.channel,
      createOffer: async () => ({type: 'offer', sdp: 'an offer'}),
      createAnswer: async () => ({type: 'answer', sdp: 'an answer'}),
      setLocalDescription: async description => {
        this.other.localDescription = description;
        if (description.type === 'answer') setTimeout(() => this.open(), 0);
      },
      setRemoteDescription: async ({type}) => { if (type === 'answer') setTimeout(() => this.open(), 0); },
      addIceCandidate: async candidate => { this.heard = candidate; },
      close: () => { if (this.line) this.phone.say(this.line, 'closed'); },
    };
    return this.other;
  }

  // Which side made the channel shows in who hears about it.
  open() {
    const {line, phone, other, channel} = this;
    if (this.madeByPhone) other.ondatachannel({channel});
    else phone.say(line, 'channel', {label: channel.label});
    phone.say(line, 'connection', {state: 'connected'});
    phone.say(line, 'open');
    channel.readyState = 'open';
    channel.onopen?.();
  }

  nativeSend(bytes) { setTimeout(() => this.channel.onmessage?.({data: Uint8Array.from(bytes).buffer}), 0); }
}

module.exports = ShareServer;
module.exports.Wire = Wire;
