// What share-core.js asks for, made of what the phone has (android/…/share).
//
// The content of files never comes to JavaScript, because turning it into text
// for the bridge and back is far too slow. share-core.js gets stand-ins of the
// same length instead: it decides what is sent, counted and saved, and the
// native half does that with the real bytes.
import {DeviceEventEmitter, NativeModules} from 'react-native';
import {fromBase64, toBase64} from './BinaryProtocol';
import core from './share/share-core';

const tools = NativeModules.ShareTools;
const DATA = 2; // the first byte of a record with a piece of a file
const HEAD = 5; // that byte and the number of the transfer
const TAG = 16;

const transferOf = record => new DataView(record.buffer, record.byteOffset).getUint32(1);

// The errors of the native half say why with a code.
const withReason = promise => promise.catch(error => {
  if (error?.code === 'SPACE') error.reason = 'space';
  throw error;
});

/* ---- What comes ---- */

const arrived = new WeakMap(); // a stand-in's buffer → the number of the real record
let kept = []; // records that the native half keeps, in the order they came

const standIn = (transfer, length, record) => {
  const bytes = new Uint8Array(length);
  bytes[0] = DATA;
  new DataView(bytes.buffer).setUint32(1, transfer);
  arrived.set(bytes.buffer, record);
  return bytes;
};

// share-core.js takes one record after the other, so it did not want those before this one.
const takeRecord = bytes => {
  const record = arrived.get(bytes.buffer);
  const position = kept.indexOf(record);
  if (position < 0) throw new Error('Not a record that has arrived');
  if (position > 0) tools.drop(kept.slice(0, position));
  kept.splice(0, position + 1);
  return record;
};

const dropRecords = () => {
  if (kept.length) tools.drop(kept);
  kept = [];
};

/* ---- What goes ---- */

// Pieces that were read and not sent yet: number of a transfer → [{piece, start, left}]
const pieces = new Map();

// Where the next bytes of a transfer are. Piece 0 when it is over already.
const nextPiece = (transfer, length) => {
  const waiting = pieces.get(transfer);
  if (!waiting?.length) return {piece: 0, start: 0, isLast: false};
  const [first] = waiting;
  const {piece, start} = first;
  first.start += length;
  first.left -= length;
  const isLast = first.left <= 0;
  if (isLast) waiting.shift();
  return {piece, start, isLast};
};

const sealedLater = new WeakMap(); // a stand-in's buffer → how to make the real record

const sendData = (line, record, cipher = 0, nonce = '') => {
  const length = record.length - HEAD;
  const {piece, start, isLast} = record.place;
  tools.sendPiece(line, cipher, nonce, record.transfer, piece, start, length);
  if (isLast) tools.drop([piece]);
};
const describe = record => {
  const transfer = transferOf(record);
  return {length: record.length, transfer, place: nextPiece(transfer, record.length - HEAD)};
};

/* ---- The two ways ---- */

let lastLine = 0;
const lines = new Map(); // number → what hears about it
DeviceEventEmitter.addListener('SHARE_LINE', event => {
  const line = lines.get(event.line);
  if (event.record !== undefined) {
    if (line) kept.push(event.record);
    else tools.drop([event.record]); // It came while the line was being closed.
  }
  line?.hear(event);
});

class Line {
  constructor() {
    lastLine += 1;
    this.id = lastLine;
    this.given = 0;
    lines.set(this.id, this);
  }

  get bufferedAmount() {
    return lines.has(this.id) ? Math.max(0, this.given + tools.getWaitingSync(this.id)) : 0;
  }

  close() {
    if (lines.delete(this.id)) tools.closeLine(this.id);
  }
}

// The WebSocket to the server. The session cookie goes along.
class Socket extends Line {
  constructor(url) {
    super();
    tools.openSocket(this.id, url);
  }

  send(message) {
    if (typeof message === 'string') {
      tools.sendText(this.id, message);
      return;
    }
    this.given += message.length;
    const later = sealedLater.get(message.buffer);
    if (later) sendData(this.id, later.record, later.cipher, later.nonce);
    else tools.sendBytes(this.id, toBase64(message));
  }

  hear({what, text, record, length, code}) {
    if (what === 'open') this.onopen?.();
    if (what === 'text') this.onmessage?.({data: text});
    if (what === 'sealed') {
      const data = new ArrayBuffer(length);
      arrived.set(data, record);
      this.onmessage?.({data});
    }
    if (what === 'closed') {
      this.close();
      this.onclose?.({code});
    }
  }
}
export const openSocket = server => new Socket(`${server.replace(/^http/, 'ws')}/sharing`);

// As much of RTCPeerConnection as share-core.js uses, with its one channel.
class Peer extends Line {
  connectionState = 'new';
  localDescription = null;

  constructor(stunUrl) {
    super();
    tools.openPeer(this.id, stunUrl);
    const line = this;
    this.channel = {
      label: '',
      readyState: 'connecting',
      get bufferedAmount() { return line.bufferedAmount; },
      send(record) {
        line.given += record.length;
        if (record[0] === DATA) sendData(line.id, describe(record));
        else tools.sendBytes(line.id, toBase64(record));
      },
    };
  }

  createDataChannel(label) {
    this.channel.label = label;
    tools.createChannel(this.id, label);
    return this.channel;
  }
  async createOffer() { return {type: 'offer', sdp: await tools.createOffer(this.id)}; }
  async createAnswer() { return {type: 'answer', sdp: await tools.createAnswer(this.id)}; }
  async setLocalDescription({type, sdp}) {
    this.localDescription = {type, sdp: await tools.setLocal(this.id, type, sdp)};
  }
  setRemoteDescription({type, sdp}) { return tools.setRemote(this.id, type, sdp); }
  async addIceCandidate({candidate, sdpMid, sdpMLineIndex}) {
    // An empty one says that there are no more.
    if (candidate) await tools.addCandidate(this.id, candidate, sdpMid ?? null, sdpMLineIndex ?? 0);
  }

  hear({what, state, label, bytes, transfer, length, record, candidate, sdpMid, sdpMLineIndex}) {
    const {channel} = this;
    switch (what) {
      case 'candidate': this.onicecandidate?.({candidate: {candidate, sdpMid, sdpMLineIndex}}); break;
      case 'connection':
        this.connectionState = state;
        this.onconnectionstatechange?.();
        break;
      case 'channel':
        channel.label = label;
        this.ondatachannel?.({channel});
        break;
      case 'open':
        if (channel.readyState === 'open') break;
        channel.readyState = 'open';
        channel.onopen?.();
        break;
      case 'bytes': channel.onmessage?.({data: fromBase64(bytes).buffer}); break;
      case 'data': channel.onmessage?.({data: standIn(transfer, length, record).buffer}); break;
      case 'closed':
        channel.readyState = 'closed';
        channel.onclose?.();
        break;
      default:
    }
  }
}
export const createPeer = stunUrl => new Peer(stunUrl);

/* ---- Cryptography ---- */

// `forget` drops the keys, and what still waits, once the two devices are done.
export const phoneCrypto = () => {
  const ids = [];
  const keep = id => {
    ids.push(id);
    return id;
  };
  return {
    random: length => fromBase64(tools.randomSync(length)),
    sha256: async bytes => fromBase64(await tools.sha256(toBase64(bytes))),
    keyPair: async () => {
      const {id, publicKey} = await tools.newKeyPair();
      keep(id);
      return {
        publicKey: fromBase64(publicKey),
        agree: async theirs => fromBase64(await tools.agree(id, toBase64(theirs))),
      };
    },
    hkdf: async (input, salt, info, length) =>
      fromBase64(await tools.hkdf(toBase64(input), toBase64(salt), core.internals.fromUtf8(info), length)),
    cipher: async key => {
      const id = keep(await tools.newCipher(toBase64(key)));
      return {
        // Everything but data is JSON or starts with a 1.
        seal: async (nonce, plain) => {
          if (plain[0] !== DATA) return fromBase64(await tools.seal(id, toBase64(nonce), toBase64(plain)));
          const sealed = new Uint8Array(plain.length + TAG);
          sealedLater.set(sealed.buffer, {cipher: id, nonce: toBase64(nonce), record: describe(plain)});
          return sealed;
        },
        open: async (nonce, sealed) => {
          const record = arrived.get(sealed.buffer);
          if (record === undefined) return fromBase64(await tools.open(id, toBase64(nonce), toBase64(sealed)));
          const {bytes, transfer, length} = await tools.openRecord(id, toBase64(nonce), record);
          if (bytes === undefined) return standIn(transfer, length, record);
          kept = kept.filter(one => one !== record);
          return fromBase64(bytes);
        },
      };
    },
    forget: () => {
      tools.forgetKeys(ids.splice(0));
      dropRecords();
    },
  };
};

/* ---- Files ---- */

// A chosen file, {uri, name, size}, as share-core.js wants it. It is opened only
// once it is needed. `transfer` has to be set before that.
export const sourceOf = ({uri, name, size}) => {
  let opened = null;
  const source = {
    name, size, type: '', transfer: null,
    read: async (offset, length) => {
      opened = opened || tools.openFile(uri, name, size);
      const piece = await tools.readFile(await opened, offset, length);
      const waiting = pieces.get(source.transfer);
      if (waiting) waiting.push({piece, start: 0, left: length});
      else tools.drop([piece]); // Stopped meanwhile.
      return new Uint8Array(length);
    },
    close: () => {
      opened?.then(id => tools.closeFile(id), () => {});
      opened = null;
    },
  };
  return source;
};

export const startTransfer = (transfer, sources) => {
  pieces.set(transfer, []);
  sources.forEach(source => { source.transfer = transfer; });
};
export const endTransfer = (transfer, sources) => {
  const left = (pieces.get(transfer) ?? []).map(({piece}) => piece);
  pieces.delete(transfer);
  if (left.length) tools.drop(left);
  sources.forEach(source => source.close());
};

// Where received files go. `onFolder` hears which folder that is.
export const openSaver = async (total, onFolder) => {
  const id = await tools.openSaver(total);
  return {
    start: async (index, file) => onFolder(await withReason(tools.startSaving(id, file.name))),
    write: bytes => withReason(tools.save(id, takeRecord(bytes))),
    end: () => withReason(tools.endSaving(id)),
    finish: () => tools.closeSaver(id),
    abort: () => tools.closeSaver(id),
    keeps: true, // The phone has written the files itself.
  };
};

export const stay = (isRunning, title, text, end) => tools.stay(isRunning, title, text, end);
