// The server's part of docs/v1/SHARE.md for Jest: rooms for two, reached
// through a stand-in for WebSocket. And somebody on the other side, who runs the
// same share-core.js as the web page.
const {webcrypto} = require('crypto');
const core = require('../share/share-core');

class ShareServer {
  rooms = [];
  sockets = [];
  relayLimit = -1;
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
      close() { server.leave(this); }
      tell(data) {
        const message = typeof data === 'object' && !(data instanceof ArrayBuffer) ? JSON.stringify(data) : data;
        setTimeout(() => this.onmessage?.({data: message}), 0);
      }
    };
  }

  open(host) {
    this.codes += 1;
    host.room = {host, code: String(this.codes), id: Buffer.alloc(16, this.codes % 256).toString('base64url')};
    this.rooms.push(host.room);
    host.tell({type: 'ROOM', code: host.room.code, id: host.room.id, expiresInSeconds: 600});
  }

  leave(socket) {
    const {room} = socket;
    if (!room) return;
    socket.room = null;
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
      other?.tell(Uint8Array.from(data).buffer);
      return;
    }
    const frame = JSON.parse(data);
    if (frame.type === 'HOST') this.open(socket);
    if (frame.type === 'LEAVE') this.leave(socket);
    if (frame.type === 'SIGNAL') other?.tell(frame);
    if (frame.type === 'REJECT' && other) {
      other.room = null;
      other.tell({type: 'REJECTED'});
      this.open(socket);
    }
    if (frame.type === 'JOIN') {
      const found = this.rooms.find(({id, code}) => (frame.id ? frame.id === id : frame.code === code));
      if (!found) {
        socket.tell({type: 'NO_ROOM'});
        return;
      }
      this.rooms = this.rooms.filter(one => one !== found);
      found.guest = socket;
      socket.room = found;
      for (const one of [found.host, socket]) one.tell({type: 'PEER', relayLimitBytes: this.relayLimit});
    }
  }

  // {session, state, texts, transfers, saved}; without WebRTC, so all goes through the server.
  somebody(role, join) {
    const person = {texts: [], transfers: [], saved: [], state: {}};
    person.session = new core.Session({
      role, join, device: {name: 'Chrome, Windows', kind: 'browser'}, crypto: core.webCrypto(webcrypto),
      createPeer: () => null, openSocket: () => new this.WebSocket('other'),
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

module.exports = ShareServer;
