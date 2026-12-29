// The Android side of the app for Jest: just enough of a phone to run the real
// screens and the real sync service. Tests change and read this object.
const crypto = require('crypto');
const {NativeModules} = require('react-native');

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
  history: {index: null, texts: {}, kept: null, cleared: 0},
  probes: {}, // address → what ServerTls.probe() finds
  runId: null,
  openedLink: null, // from another app, until the screen takes it
  camera: true,
};

const unreadable = () => {
  if (phone.keyLost) throw Object.assign(new Error('Could not read protected ClipCascade data'), {code: 'PROTECTED_STORAGE_READ'});
};
let streams = 0;
const open = new Map();
const base64 = bytes => Buffer.from(bytes).toString('base64');

NativeModules.NativeBridgeModule = {
  readProtectedValue: jest.fn(async key => { unreadable(); return phone.secrets[key] ?? null; }),
  writeProtectedValue: jest.fn(async (key, value) => {
    if (value) unreadable();
    phone.secrets[key] = value;
  }),
  resetProtectedValues: jest.fn(async () => {
    phone.secrets = {password: '', hashed_password: '', csrf_token: ''};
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

NativeModules.AppTools = {
  getLanguageSync: () => JSON.stringify(phone.language),
  setLanguage: jest.fn(async () => {}),
  sendClipboard: jest.fn(async () => 'sent'),
  finishSend: (id, result) => { phone.finishedSends[id] = result; },
  requestAddTile: jest.fn(async () => 'added'),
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
  send: jest.fn(async () => {}),
  forget: jest.fn(),
  cancel: jest.fn(),
  dismiss: jest.fn(),
  openDownloads: jest.fn(async () => {}),
};

// scan/AndroidScannerModule.kt. Tests send the events of the picture themselves.
NativeModules.CodeScanner = {hasCameraSync: () => phone.camera};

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
  })),
  openBox: jest.fn(async (secret, box) => {
    const bytes = Buffer.from(box, 'base64url');
    const cipher = crypto.createDecipheriv('aes-256-gcm', hkdf(secret, 'clipcascade link box v1'), bytes.subarray(0, 12));
    cipher.setAAD(Buffer.from('clipcascade link v1')).setAuthTag(bytes.subarray(-16));
    const {v, ...account} = JSON.parse(Buffer.concat([cipher.update(bytes.subarray(12, -16)), cipher.final()]).toString());
    if (v !== 1) throw new Error('newer');
    return JSON.stringify(account);
  }),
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
    return {hash: `hash of ${text}`, bytes: text.length};
  },
  readText: async id => phone.history.texts[id],
  putImage: async () => ({hash: 'image', bytes: 1, width: 1, height: 1}),
  readThumbnail: async () => '',
  deleteItems: jest.fn(async () => {}),
  deleteItemsExcept: jest.fn(async ids => { phone.history.kept = ids; }),
  findInTexts: jest.fn(async (ids, needle) => ids.filter(id => phone.history.texts[id].toLowerCase().includes(needle))),
  clear: jest.fn(async () => { phone.history.index = null; phone.history.cleared += 1; }),
};

NativeModules.ShizukuPermissions = {addListener: () => {}, removeListeners: () => {}};

module.exports = phone;
