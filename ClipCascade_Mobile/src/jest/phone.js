// The Android side of the app for Jest: just enough of a phone to run the real
// screens and the real sync service. Tests change and read this object.
const crypto = require('crypto');
const {DeviceEventEmitter, NativeModules} = require('react-native');
const {accountKey, packets} = require('./account-key');

// What AsyncStorage and the native modules share: one table of JSON texts.
const storage = new Map();
const read = key => (storage.has(key) ? JSON.parse(storage.get(key)) : null);
const write = (key, value) => { storage.set(key, JSON.stringify(value)); return true; };

const phone = {
  storage, read, write,
  // Values that Android encrypts, and whether it still has the key.
  secrets: {},
  keyLost: false,
  language: {override: 'system', language: 'en'},
  clipboard: [], // what the app put there
  pendingShare: null,
  finishedSends: {},
  files: {}, // uri → bytes
  links: {}, // see FileSharing below
  folders: {}, // uri → {name, size, files, leftOut}, or why it cannot be read
  history: {index: null, texts: {}, images: {}, kept: null, cleared: 0},
  snippets: null, // the encrypted list
  snippetsBroken: null, // 'read' or 'write' fails, or there is no 'key'
  pause: {end: 0, kept: 0, lost: 0}, // end: when it is over, Infinity without an end
  probes: {}, // address → what ServerTls.probe() finds
  runId: null,
  openedLink: null, // from another app, until the screen takes it
  camera: true,
  saved: {}, // what the Share tab has saved: name → bytes
  parts: 0, // files that are not finished
  full: false, // no space left
  held: {}, // pieces of files that are not in JavaScript: number → bytes
  lastHeld: 0,
  wire: null, // see share-server.js
  staying: null, // what the notification of the Share tab says, while it keeps the app running
};

const unreadable = () => {
  if (phone.keyLost) throw Object.assign(new Error('Could not read protected ClipCascade data'), {code: 'PROTECTED_STORAGE_READ'});
};
let streams = 0;
const open = new Map();
const sha256 = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const base64 = bytes => Buffer.from(bytes).toString('base64');

NativeModules.NativeBridgeModule = {
  readProtectedValue: jest.fn(async key => { unreadable(); return phone.secrets[key] ?? null; }),
  writeProtectedValue: jest.fn(async (key, value) => {
    if (value) unreadable();
    phone.secrets[key] = value;
  }),
  resetProtectedValues: jest.fn(async () => {
    phone.secrets = {password: '', hashed_password: '', csrf_token: '', accountKeyId: ''};
    phone.keyLost = false;
  }),
  getFlagsSync: keys => JSON.stringify(Object.fromEntries(keys.map(key => [key, read(key)]))),
  clearCookies: jest.fn(async () => {}),
  clearImageCache: jest.fn(async () => {}),
  setPasswordVisibility: jest.fn(async () => {}),
  startWorkManager: jest.fn(async () => {}),
  stopWorkManager: jest.fn(async () => {}),
  resetIdleServiceStateSync: () => write('wsIsRunning', 'false'),

  // ServiceRunRegistry.kt
  getServiceRunIdSync: () => phone.runId,
  claimServiceRunSync: () => {
    phone.runId = 'run';
    write('wsIsRunning', 'true');
    return phone.runId;
  },
  activateServiceRunSync: id => id === phone.runId,
  isServiceRunCurrentSync: id => id === phone.runId && read('wsIsRunning') === 'true',
  setServiceRunValueSync: (id, key, value) => write(key, value),
  requestServiceRunStopSync: () => write('wsIsRunning', 'false'),
  releaseServiceRunSync: () => { phone.runId = null; return true; },

  // Clipboard and shares
  cancelClipboardReadsSync: () => 0,
  copyTextToClipboard: jest.fn(async text => { phone.clipboard.push(text); }),
  copySensitiveTextToClipboard: jest.fn(async text => { phone.clipboard.push(text); }),
  copyBase64ImageToClipboardUsingCache: jest.fn(async () => {}),
  copyHistoryImageToClipboard: jest.fn(async () => {}),
  forgetClipboardImage: jest.fn(async () => {}),
  discardPendingShare: async () => { phone.pendingShare = null; },
  takePendingShare: async () => {
    const share = phone.pendingShare;
    phone.pendingShare = null;
    return share;
  },
  getFileName: async uri => uri.split('/').pop(),
  getFileSize: async uri => String(phone.files[uri].length),
  openClipboardBytes: async uri => {
    open.set(String(++streams), phone.files[uri]);
    return String(streams);
  },
  readClipboardBytes: async id => {
    const bytes = open.get(id);
    open.set(id, new Uint8Array(0));
    return base64(bytes);
  },
  closeClipboardBytes: async id => { open.delete(id); },
};

// keys/AndroidAccountKeyModule.kt. What fetch() answers here is what it gets, without following a redirect.
NativeModules.AccountKey = accountKey(() => phone.secrets, async (method, url, headers, body) => {
  const answer = await global.fetch(url, {method, headers, body: body ?? undefined, redirect: 'manual'});
  return {status: answer.status, location: answer.headers?.get?.('location') ?? null, body: answer.text ? await answer.text() : JSON.stringify(await answer.json())};
});
NativeModules.AccountKey.hasKey = jest.fn(async () => { unreadable(); return !!phone.secrets.accountKey; });
Object.assign(NativeModules.NativeBridgeModule, packets(NativeModules.AccountKey.lines, bytes => {
  open.set(String(++streams), bytes);
  return String(streams);
}));

NativeModules.AppTools = {
  getLanguageSync: () => JSON.stringify(phone.language),
  setLanguage: jest.fn(async () => {}),
  sendClipboard: jest.fn(async () => 'sent'),
  finishSend: (id, result) => { phone.finishedSends[id] = result; },
  setScreenPrivate: jest.fn(),
  requestAddTile: jest.fn(async () => 'added'),
  readLicences: jest.fn(async () => phone.licences),
};

// look/LookModule.kt. Tests send LOOK_EDGES and LOOK_EFFECTS themselves.
NativeModules.AppLook = {
  getEdgesSync: () => '{}',
  getEffectsSync: () => '{"less":false,"byItself":false}',
  setFewerEffects: jest.fn(less => DeviceEventEmitter.emit('LOOK_EFFECTS', JSON.stringify({less, byItself: false}))),
};

// AndroidFileSharingModule.kt. Tests send its state as FILE_SHARING events.
NativeModules.FileSharing = {
  getStateSync: () => null,
  getModelSync: () => 'Pixel 5',
  start: jest.fn(),
  stop: jest.fn(async () => {}),
  rename: jest.fn(),
  describe: jest.fn(async uris => JSON.stringify(uris.map(uri => ({
    uri, name: uri.split('/').pop(), size: phone.files[uri]?.length ?? -1,
  })))),
  sendPins: jest.fn(async () => true),
  send: jest.fn(async () => {}),
  countFolder: jest.fn(async uri => {
    const folder = phone.folders[uri];
    if (folder instanceof Error) throw folder;
    return JSON.stringify({uri, ...folder});
  }),
  stopCounting: jest.fn(),
  sendFolder: jest.fn(async () => {}),
  hold: jest.fn(async () => {}),
  holdFolder: jest.fn(async () => {}),
  lookAtHeld: jest.fn(),
  // Links. phone.links: id → what others get
  linkFiles: jest.fn(async () => 'link-id'),
  linkFolder: jest.fn(async () => 'link-id'),
  makeReceiveLink: jest.fn(async () => 'inbox-id'),
  linkAddress: jest.fn(async id => phone.links[id] ?? null),
  removeLink: jest.fn(),
  removeAllLinks: jest.fn(),
  linksSeen: jest.fn(),
  answerRequest: jest.fn(),
  forgetReceiveLinks: jest.fn(async () => {}),
  openFolder: jest.fn(async () => {}),
  forget: jest.fn(),
  cancel: jest.fn(),
  dismiss: jest.fn(),
  openDownloads: jest.fn(async () => {}),
};

// scan/AndroidScannerModule.kt. Tests send the events of the picture themselves.
NativeModules.CodeScanner = {hasCameraSync: () => phone.camera};

// find/AndroidHomeServer.kt. The guard of every connection is tested in HomeServerTest.kt.
phone.home = {state: 'free', networks: '192.168.1.7/24', found: null, nearby: []};
NativeModules.HomeServer = {
  check: jest.fn(async () => phone.home.state),
  learn: jest.fn(async () => {}),
  forget: jest.fn(async () => { phone.home.state = 'free'; }),
  checkAt: jest.fn(async url => (phone.home.at ?? {})[url] ?? 'free'),
  networks: jest.fn(async () => phone.home.networks),
  findAgain: jest.fn(async () => phone.home.found),
  moveTo: jest.fn(async url => { write('server_url', url); write('server_moved', 'true'); phone.home.state = 'proven'; }),
  nearby: jest.fn(async () => phone.home.nearby),
};

NativeModules.ServerTlsModule = {
  configure: jest.fn(async () => {}),
  probe: jest.fn(async address => phone.probes[address] ?? 'ok'),
  importBundle: jest.fn(async () => ''),
};

// link/LinkCrypto.kt, written once more from docs/v1/LINK.md.
const hkdf = (secret, info) => Buffer.from(crypto.hkdfSync('sha256', Buffer.from(secret, 'base64url'), Buffer.alloc(32), info, 32));
NativeModules.DeviceLink = {
  take: async () => {
    const text = phone.openedLink;
    phone.openedLink = null;
    return text;
  },
  start: jest.fn(async secret => JSON.stringify({
    claimKey: hkdf(secret, 'clipcascade link claim v1').toString('base64url'),
    ticket: crypto.randomBytes(32).toString('base64url'),
    publicKey: (phone.linkPair = crypto.createECDH('prime256v1')).generateKeys('base64url'),
  })),
  openAccountBox: jest.fn(async (secret, ticket, publicKey, box) => {
    const [theirs, bytes] = [publicKey, box].map(text => Buffer.from(text, 'base64url'));
    const shared = phone.linkPair.computeSecret(theirs);
    const key = Buffer.from(crypto.hkdfSync('sha256', Buffer.concat([shared, Buffer.from(secret, 'base64url')]), Buffer.alloc(32), 'clipcascade link box v2', 32));
    const cipher = crypto.createDecipheriv('aes-256-gcm', key, bytes.subarray(0, 12));
    cipher.setAAD(Buffer.concat([Buffer.from('clipcascade link v2'), phone.linkPair.getPublicKey(), theirs])).setAuthTag(bytes.subarray(-16));
    const account = JSON.parse(Buffer.concat([cipher.update(bytes.subarray(12, -16)), cipher.final()]).toString());
    if (account.v !== 2) throw new Error('newer');
    return JSON.stringify({username: account.username, keyId: account.keyId, id: NativeModules.AccountKey.scanned(Buffer.from(account.key, 'base64url'))});
  }),
  openBox: jest.fn(async (secret, box) => {
    const bytes = Buffer.from(box, 'base64url');
    const cipher = crypto.createDecipheriv('aes-256-gcm', hkdf(secret, 'clipcascade link box v1'), bytes.subarray(0, 12));
    cipher.setAAD(Buffer.from('clipcascade link v1')).setAuthTag(bytes.subarray(-16));
    const {v, ...account} = JSON.parse(Buffer.concat([cipher.update(bytes.subarray(12, -16)), cipher.final()]).toString());
    if (v !== 1) throw new Error('newer');
    return JSON.stringify(account);
  }),
};

// share/AndroidShareModule.kt, made of Node's own cryptography.
const sharing = {next: 0, all: {}, lines: {}, keep: value => { sharing.all[++sharing.next] = value; return sharing.next; }};
const bytesOf = text => Buffer.from(text, 'base64');
const gcm = (id, nonce) => [sharing.all[id], bytesOf(nonce)];
const sealWith = (id, nonce, plain) => {
  const cipher = crypto.createCipheriv('aes-256-gcm', ...gcm(id, nonce));
  return Buffer.concat([cipher.update(plain), cipher.final(), cipher.getAuthTag()]);
};
const openWith = (id, nonce, sealed) => {
  const cipher = crypto.createDecipheriv('aes-256-gcm', ...gcm(id, nonce)).setAuthTag(sealed.subarray(-16));
  return Buffer.concat([cipher.update(sealed.subarray(0, -16)), cipher.final()]);
};
const hold = bytes => {
  phone.held[++phone.lastHeld] = bytes;
  return phone.lastHeld;
};
const take = number => {
  if (!phone.held[number]) throw new Error(`${number} is gone`);
  return phone.held[number];
};
phone.say = (line, what, more) => DeviceEventEmitter.emit('SHARE_LINE', {line, what, ...more});
phone.receive = (line, bytes) => {
  if (bytes[0] === 2) phone.say(line, 'data', {record: hold(bytes), length: bytes.length, transfer: bytes.readUInt32BE(1)});
  else phone.say(line, 'bytes', {bytes: bytes.toString('base64')});
};
NativeModules.ShareTools = {
  randomSync: length => crypto.randomBytes(length).toString('base64'),
  sha256: async input => crypto.createHash('sha256').update(bytesOf(input)).digest('base64'),
  hkdf: async (input, salt, info, length) => Buffer.from(crypto.hkdfSync('sha256', bytesOf(input), bytesOf(salt), info, length)).toString('base64'),
  newKeyPair: async () => {
    const pair = crypto.createECDH('prime256v1');
    return {publicKey: pair.generateKeys('base64'), id: sharing.keep(pair)};
  },
  agree: async (id, theirs) => sharing.all[id].computeSecret(bytesOf(theirs)).toString('base64'),
  newCipher: async key => sharing.keep(bytesOf(key)),
  seal: async (id, nonce, plain) => sealWith(id, nonce, bytesOf(plain)).toString('base64'),
  open: async (id, nonce, sealed) => openWith(id, nonce, bytesOf(sealed)).toString('base64'),
  forgetKeys: jest.fn(ids => ids.forEach(id => { delete sharing.all[id]; })),
  openFile: async uri => sharing.keep(phone.files[uri]),
  readFile: async (id, offset, length) => hold(Buffer.from(sharing.all[id].subarray(offset, offset + length))),
  drop: jest.fn(numbers => numbers.forEach(number => { delete phone.held[number]; })),
  closeFile: jest.fn(id => { delete sharing.all[id]; }),
  // phone.folders: address → {name, leftOut, files: {path: bytes}}
  listFolder: jest.fn(async (address, limit) => {
    const {name, leftOut = 0, files} = phone.folders[address];
    return {name, leftOut, files: Object.entries(files).slice(0, limit + 1).flatMap(([path, bytes]) => {
      phone.files[`${address}/${path}`] = bytes;
      return [`${address}/${path}`, path, bytes.length];
    })};
  }),
  openSaver: async () => sharing.keep({name: null, parts: []}),
  startSaving: async (id, name) => { // or a path
    if (phone.full) throw Object.assign(new Error('full'), {code: 'SPACE'});
    sharing.all[id] = {name, parts: []};
    phone.parts += 1;
    return name.includes('/') ? `downloads/${name.split('/')[0]} (1)` : 'downloads';
  },
  save: async (id, record) => {
    sharing.all[id].parts.push(take(record).subarray(5));
    delete phone.held[record];
  },

  // The connection to the server.
  openSocket: (line, url) => {
    const socket = sharing.lines[line] = new global.WebSocket(url);
    const say = (what, more) => phone.say(line, what, more);
    socket.onopen = () => say('open');
    socket.onclose = ({code}) => say('closed', {code});
    socket.onmessage = ({data}) => (typeof data === 'string' ? say('text', {text: data})
      : say('sealed', {record: hold(Buffer.from(data)), length: data.byteLength}));
  },
  // The direct one, when the test has put a wire there.
  openPeer: line => {
    if (!phone.wire) {
      setTimeout(() => phone.say(line, 'closed', {code: 1006}), 0);
      return;
    }
    sharing.lines[line] = phone.wire.join(line);
  },
  createChannel: line => { sharing.lines[line]?.madeHere(); },
  createOffer: async line => {
    if (!phone.wire) throw new Error('No WebRTC');
    phone.say(line, 'candidate', {candidate: 'candidate:1', sdpMid: '0', sdpMLineIndex: 0});
    return 'an offer';
  },
  createAnswer: async () => 'an answer',
  setLocal: async (line, type, sdp) => sdp,
  setRemote: async (line, type) => { if (type === 'answer') setTimeout(sharing.lines[line].open, 0); },
  addCandidate: async () => {},
  sendText: (line, text) => sharing.lines[line].send(text),
  sendBytes: (line, data) => sharing.lines[line].send(Uint8Array.from(bytesOf(data))),
  sendPiece: (line, cipher, nonce, transfer, piece, start, length) => {
    const record = Buffer.concat([Buffer.from([2, 0, 0, 0, transfer]), piece ? take(piece).subarray(start, start + length) : Buffer.alloc(length)]);
    sharing.lines[line].send(Uint8Array.from(cipher ? sealWith(cipher, nonce, record) : record));
  },
  getWaitingSync: () => -1e15,
  openRecord: async (cipher, nonce, record) => {
    const plain = openWith(cipher, nonce, take(record));
    if (plain[0] === 2) {
      phone.held[record] = plain;
      return {transfer: plain.readUInt32BE(1), length: plain.length};
    }
    delete phone.held[record];
    return {bytes: plain.toString('base64')};
  },
  closeLine: jest.fn(line => { sharing.lines[line]?.close(); }),

  endSaving: async id => {
    const {name, parts} = sharing.all[id];
    sharing.all[id].name = null;
    phone.saved[name] = Buffer.concat(parts);
    phone.parts -= 1;
  },
  closeSaver: jest.fn(async id => {
    if (sharing.all[id]?.name) phone.parts -= 1;
    delete sharing.all[id];
  }),
  stay: jest.fn(async (isRunning, title) => { phone.staying = title; }),
};

NativeModules.ClipboardListener = {
  startListening: jest.fn(),
  stopListening: jest.fn(async () => {}),
  addListener: () => {},
  removeListeners: () => {},
};

NativeModules.ClipboardHistory = {
  readIndex: async () => phone.history.index,
  writeIndex: async json => { phone.history.index = json; },
  putText: async (id, text) => {
    phone.history.texts[id] = text;
    return {hash: sha256(text), bytes: Buffer.byteLength(text)};
  },
  readText: async id => phone.history.texts[id],
  putImage: async (id, base64Text) => {
    const bytes = Buffer.from(base64Text, 'base64');
    if (bytes.toString() === 'broken') throw Object.assign(new Error('This is not an image'), {code: 'NOT_AN_IMAGE'});
    phone.history.images[id] = bytes;
    return {hash: sha256(bytes), bytes: bytes.length, width: 1, height: 1};
  },
  readPiece: async (id, type, text, offset, length) => {
    const all = Buffer.from(text ?? (type === 'text' ? phone.history.texts[id] : phone.history.images[id]));
    return {data: all.subarray(offset, offset + length).toString('base64'), size: all.length, hash: sha256(all)};
  },
  readArrived: async base64Text => {
    const bytes = Buffer.from(base64Text, 'base64');
    const text = bytes.toString();
    return {hash: sha256(bytes), text: Buffer.from(text).equals(bytes) ? text : null};
  },
  readThumbnail: async () => '',
  deleteItems: jest.fn(async () => {}),
  deleteItemsExcept: jest.fn(async ids => { phone.history.kept = ids; }),
  findInTexts: jest.fn(async (ids, needle) => ids.filter(id => phone.history.texts[id].toLowerCase().includes(needle))),
  prepareSearch: jest.fn(async () => {}),
  measured: () => {},
  clear: jest.fn(async () => { phone.history.index = null; phone.history.cleared += 1; }),
};

// Answers like AndroidReadingModule.kt. `phone.onPicture` is what a picture says: {state, text}, or a promise of it.
NativeModules.PictureReading = {
  read: jest.fn(async () => phone.onPicture),
  stop: jest.fn(),
};

NativeModules.Snippets = {
  read: async () => {
    if (phone.snippetsBroken === 'read') throw new Error('Snippets are unavailable');
    return phone.snippets;
  },
  write: async json => {
    if (phone.snippetsBroken) {
      throw Object.assign(new Error('Snippets are unavailable'), {code: phone.snippetsBroken === 'key' ? 'SNIPPETS_KEY' : 'SNIPPETS_DISK'});
    }
    phone.snippets = json;
  },
  clear: async () => { phone.snippets = null; phone.snippetsBroken = null; },
};

// pause/AndroidSyncPause.kt
const isPaused = () => Date.now() < phone.pause.end;
const pauseChanged = change => async (...args) => {
  change(...args);
  DeviceEventEmitter.emit('SYNC_PAUSE');
};
NativeModules.SyncPause = {
  isPausedSync: isPaused,
  getStateSync: () => {
    const {end, kept, lost} = phone.pause;
    const open = end === Infinity;
    return JSON.stringify({
      paused: isPaused(), left: open ? -1 : Math.max(0, end - Date.now()), until: isPaused() && !open ? '14:35' : '', kept, lost,
    });
  },
  start: pauseChanged(minutes => { phone.pause = {end: minutes ? Date.now() + minutes * 60000 : Infinity, kept: 0, lost: 0}; }),
  end: pauseChanged(() => { phone.pause.end = 0; }),
  arrived: pauseChanged(kept => { phone.pause[kept ? 'kept' : 'lost'] += 1; }),
  forgetArrived: pauseChanged(() => { Object.assign(phone.pause, {kept: 0, lost: 0}); }),
};

// report/AndroidReportModule.kt
phone.about = {release: '14', api: 34, maker: 'Google', freeBytes: 5e9, permissions: {notifications: true, battery: false, overlay: false, readLogs: false, camera: true}};
phone.log = [];
phone.report = null;
NativeModules.FaultReport = {
  readPhone: jest.fn(async () => JSON.stringify(phone.about)),
  readLog: jest.fn(async () => phone.log),
  put: jest.fn(async (name, text) => { phone.report = text; return `content://com.clipcascade.fileprovider/my_cache/report/${name}`; }),
  share: jest.fn(async () => {}),
};

NativeModules.ShizukuPermissions = {addListener: () => {}, removeListeners: () => {}};

module.exports = phone;
