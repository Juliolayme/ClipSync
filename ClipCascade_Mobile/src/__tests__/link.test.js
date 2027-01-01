// Signing in with a code from the computer (docs/v1/LINK.md): the real app on
// the stand-in phone, against a server and a computer written here.
import React from 'react';
import {
  AccessibilityInfo, Alert, AppState, BackHandler, DeviceEventEmitter, Linking, NativeModules, PermissionsAndroid, Platform,
  TextInput,
} from 'react-native';
import notifee from '@notifee/react-native';
import ReactTestRenderer from 'react-test-renderer';

const crypto = require('crypto');
const phone = require('../jest/phone');
const App = require('../App').default;
const {STRINGS, translate} = require('../Strings');

const {act} = ReactTestRenderer;
const HOME = 'http://192.168.1.10:8080';
const OTHER = 'http://100.101.102.103:8080';
const PUBLIC = 'http://203.0.113.5:8080';
const KEY = Buffer.alloc(32, 1).toString('base64'); // what the stand-in pbkdf2 makes as well
const FAST = 20; // one second passes in 50 ms

const realTimeout = global.setTimeout;
const realNow = Date.now;
beforeAll(() => {
  const start = realNow();
  Date.now = () => Math.round(start + (realNow() - start) * FAST);
  global.setTimeout = (action, ms = 0, ...rest) => realTimeout(action, ms / FAST, ...rest);
});
afterAll(() => {
  Date.now = realNow;
  global.setTimeout = realTimeout;
});

const b64u = bytes => Buffer.from(bytes).toString('base64url');
const hkdf = (secret, info) => Buffer.from(crypto.hkdfSync('sha256', secret, Buffer.alloc(32), info, 32));

// The computer that shows the code.
const makeCode = (box = {}) => {
  const secret = crypto.randomBytes(32);
  const id = b64u(crypto.randomBytes(16));
  const nonce = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', hkdf(secret, 'clipcascade link box v1'), nonce);
  cipher.setAAD(Buffer.from('clipcascade link v1'));
  const plain = JSON.stringify({v: 1, username: 'lan', encryption: true, key: KEY, salt: '', hashRounds: 664937, ...box});
  const sealed = Buffer.concat([nonce, cipher.update(plain), cipher.final(), cipher.getAuthTag()]);
  return {
    id,
    secret: b64u(secret),
    claimKey: b64u(hkdf(secret, 'clipcascade link claim v1')),
    box: b64u(sealed),
    text: (address = HOME, ...hosts) =>
      `clipcascade://link?u=${encodeURIComponent(address)}#${['1', id, b64u(secret), ...hosts].join(',')}`,
  };
};

let app;
let server; // what the server knows and how it behaves
let requests;
let signedIn;

const answer = (status, body) => {
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  return {ok: status < 400, status, text: async () => text, json: async () => JSON.parse(text)};
};

beforeEach(() => {
  requests = [];
  signedIn = false;
  server = {at: new Set([HOME]), delay: {}, code: null, claims: [], tickets: [], lose: 0, left: 0};
  phone.storage.clear();
  phone.secrets = {};
  phone.probes = {};
  phone.openedLink = null;
  phone.runId = null;
  phone.language = {override: 'system', language: 'en'};
  phone.write('accountNotes', '{"an":{"v":1},"lan":{"v":1}}'); // Signed in here before, so nothing is asked.
  jest.clearAllMocks();
  NativeModules.NativeBridgeModule.clearCookies.mockImplementation(async () => { signedIn = false; });
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  jest.spyOn(BackHandler, 'addEventListener');
  // Jest's own stand-in answers with no time at all, and a notice would be gone at once.
  AccessibilityInfo.getRecommendedTimeoutMillis.mockImplementation(async ms => ms);
  global.fetch = jest.fn((url, init = {}) => new Promise((resolve, reject) => {
    const fail = () => reject(new TypeError('Network request failed'));
    if (url.includes('githubusercontent')) { fail(); return; }
    init.signal?.addEventListener('abort', () => reject(Object.assign(new Error('Aborted'), {name: 'AbortError'})));
    const base = /^https?:\/\/[^/]+/.exec(url)[0];
    requests.push(`${init.method || 'GET'} ${url}`);
    if (!server.at.has(base)) {
      if (!server.silent) fail();
      return;
    }
    setTimeout(() => {
      const result = respond(url.slice(base.length), init);
      if (result) resolve(result);
      else fail();
    }, server.delay[base] || 0);
  }));
});

const respond = (path, init) => {
  const link = /^\/device-links\/([\w-]{22})\/(claim|finish|leave)$/.exec(path);
  if (link) {
    const {code} = server;
    expect(init.method).toBe('POST');
    expect(init.headers).toEqual({'Content-Type': 'application/json', 'X-ClipCascade-Link': '1'});
    expect(link[1]).toBe(code.id);
    expect(init.credentials).toBe(link[2] === 'leave' ? 'omit' : 'include');
    // The server must never see the secret.
    expect(init.body).not.toContain(code.secret);
    const body = JSON.parse(init.body);
    if (link[2] === 'claim') {
      server.claims.push(body);
      expect(body).toEqual({claimKey: code.claimKey, ticket: expect.stringMatching(/^[\w-]{43}$/), name: expect.any(String), kind: 'android',
        publicKey: expect.stringMatching(/^B[\w-]{86}$/)});
      if (server.lose-- > 0) return null;
      return server.onClaim?.() ?? answer(200, {number: '0421', expiresInSeconds: 60});
    }
    expect(body).toEqual({ticket: server.claims[0].ticket});
    if (link[2] === 'leave') { server.left += 1; return answer(204, ''); }
    server.tickets.push(body.ticket);
    if (server.finish) return server.finish();
    return answer(202, {state: 'waiting'});
  }
  if (path.startsWith('/sign-in-parameters?')) return answer(200, {v: 1});
  if (path === '/ping') return answer(200, server.ping ?? 'pong');
  if (path === '/login' && init.method === 'POST') { signedIn = true; return answer(200, ''); }
  if (path === '/login') return answer(200, '<html><body><form><input name="_csrf" value="abc"/></form></body></html>');
  if (path === '/logout') { signedIn = false; return answer(200, ''); }
  if (path === '/validate-session') return answer(200, signedIn && !server.forgetful ? 'OK' : 'no');
  if (path === '/csrf-token') return signedIn ? answer(200, {token: 'abc'}) : answer(200, 'the sign-in page');
  if (path === '/server-mode') return server.mode?.() ?? answer(200, {mode: 'P2S'});
  if (path === '/max-size') return answer(200, {maxsize: 1000000});
  return answer(404, '');
};

const approve = (username = 'lan') => {
  server.finish = () => {
    signedIn = true;
    server.finish = () => answer(410, '');
    return answer(200, {username, box: server.code.box});
  };
};

afterEach(async () => {
  await act(async () => { phone.write('wsIsRunning', 'false'); app.unmount(); });
  // An app that ends while it waits still tells the computer so.
  await new Promise(resolve => realTimeout(resolve, 20 + (server.delay[HOME] || 0) / FAST));
});

const texts = () => app.root.findAll(node => typeof node.type === 'string')
  .flatMap(node => node.children.filter(child => typeof child === 'string'));
const shown = text => texts().includes(text);
const until = async (condition, what) => {
  for (let i = 0; i < 400; i++) {
    if (condition()) return;
    await act(async () => { await new Promise(resolve => realTimeout(resolve, 10)); });
  }
  throw new Error(`Never happened: ${what}. On screen: ${texts().join(' | ')}`);
};
const pass = seconds => act(async () => { await new Promise(resolve => realTimeout(resolve, seconds * 1000 / FAST)); });

const t = (key, values) => translate(phone.language.language, key, values);
const shows = (key, values) => until(() => shown(t(key, values)), key);
const start = async () => { await act(async () => { app = ReactTestRenderer.create(<App />); }); };
const open = async text => {
  phone.openedLink = text;
  await act(async () => DeviceEventEmitter.emit('LINK_AVAILABLE', null));
};
const button = key => app.root.findAll(node => node.props.accessibilityLabel === t(key) && node.props.onPress)[0];
const tap = key => act(async () => button(key).props.onPress());
// Android asks the listener that came last.
const pressBack = () => act(async () => {
  expect(BackHandler.addEventListener.mock.calls.at(-1)[1]()).toBe(true);
});
const linkRequests = () => requests.filter(request => request.includes('/device-links/'));

const signedInAlready = () => {
  phone.write('server_url', HOME);
  phone.write('username', 'an');
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
  signedIn = true;
};

const askFor = async (...where) => {
  server.code = makeCode(server.box);
  await start();
  await shows('login.intro');
  requests = [];
  await open(server.code.text(...where));
  await shows('link.title');
  await pass(1);
};
const agree = async (...where) => {
  await askFor(...where);
  await tap('login.submit');
};
const nothingKept = () => {
  const everything = [JSON.stringify([...phone.storage]), JSON.stringify(phone.secrets)].join();
  expect(everything).not.toContain(server.code.secret);
  expect(everything).not.toContain(server.code.id);
  expect(phone.secrets.hashed_password || '').toBe('');
  expect(phone.read('server_url')).toBeNull();
  expect(phone.runId).toBeNull();
};

test('asks first: the address is on screen and nothing has been sent', async () => {
  await askFor(HOME, '100.101.102.103');
  for (const text of [HOME, OTHER, t('link.warning')]) expect(shown(text)).toBe(true);
  expect(requests).toEqual([]);
  expect(NativeModules.NativeBridgeModule.clearCookies).not.toHaveBeenCalled();
  await tap('common.cancel');
  await shows('login.intro');
  await pass(3);
  expect(requests).toEqual([]);
  nothingKept();
});

test('the second half of a double tap does not answer the question', async () => {
  server.code = makeCode();
  await start();
  await shows('login.intro');
  requests = [];
  await open(server.code.text());
  await shows('link.title');
  const now = Date.now;
  Date.now = () => now() - 1e6; // as if it had only just appeared
  await tap('login.submit');
  Date.now = now;
  expect(shown(t('link.title'))).toBe(true);
  expect(requests).toEqual([]);
});

test('signs in after the yes on the computer and syncs, and leaves what a normal sign-in leaves', async () => {
  // A normal sign-in first, to compare.
  await start();
  await shows('login.intro');
  for (const [index, value] of [HOME, 'lan', 'mật khẩu'].entries()) {
    await act(async () => app.root.findAllByType(TextInput)[index].props.onChangeText(value));
  }
  await act(async () => app.root.findAllByType(TextInput)[2].props.onSubmitEditing());
  await shows('sync.start');
  await tap('sync.start');
  await shows('sync.stop');
  const saved = Object.fromEntries(phone.storage);
  const secrets = {...phone.secrets};
  await act(async () => { phone.write('wsIsRunning', 'false'); app.unmount(); });
  await pass(2);
  phone.runId = null;
  phone.storage.clear();
  phone.storage.set('accountNotes', saved.accountNotes);
  phone.secrets = {};
  signedIn = false;

  await agree();
  await shows('link.numberTitle');
  expect(shown('0421')).toBe(true);
  await pass(3);
  expect(server.tickets.length).toBeGreaterThan(1);
  nothingKept();
  approve();
  await shows('sync.stop');
  expect(phone.runId).not.toBeNull();
  expect(Object.fromEntries(phone.storage)).toEqual(saved);
  expect(phone.secrets).toEqual(secrets);
  expect(phone.secrets.hashed_password).toBe(KEY);
  expect(server.claims).toHaveLength(1);
  expect(server.claims[0].name).toBe('Pixel 5');
  expect(requests.some(request => request.includes('/logout'))).toBe(false);
  expect(NativeModules.NativeBridgeModule.clearCookies).toHaveBeenCalledTimes(2); // one for each sign-in
  expect(shown(t('link.numberTitle'))).toBe(false);
});

// Content v 2 of docs/v1/LINK.md: the computer makes the box at the yes, for the key in the phone's claim.
const approveMoved = (values = {}, answerWith = {}) => {
  const accountKey = values.accountKey ?? crypto.randomBytes(32);
  const keyId = crypto.hkdfSync('sha256', accountKey, Buffer.alloc(0), 'clipcascade v2 key id', 32).slice(0, 8);
  server.finish = () => {
    const computer = crypto.createECDH('prime256v1');
    const own = computer.generateKeys();
    const theirs = Buffer.from(server.claims[0].publicKey, 'base64url');
    const key = Buffer.from(crypto.hkdfSync('sha256', Buffer.concat([computer.computeSecret(theirs), Buffer.from(server.code.secret, 'base64url')]),
      Buffer.alloc(0), 'clipcascade link box v2', 32));
    const nonce = crypto.randomBytes(12);
    const cipher = crypto.createCipheriv('aes-256-gcm', key, nonce).setAAD(Buffer.concat([Buffer.from('clipcascade link v2'), theirs, own]));
    const plain = JSON.stringify({v: 2, username: 'lan', key: b64u(accountKey), keyId: b64u(Buffer.from(keyId))});
    const box = b64u(Buffer.concat([nonce, cipher.update(plain), cipher.final(), cipher.getAuthTag()]));
    signedIn = true;
    server.finish = () => answer(410, '');
    return answer(200, {username: 'lan', publicKey: b64u(own), box, ...answerWith});
  };
  return {accountKey: b64u(accountKey), keyId: b64u(Buffer.from(keyId))};
};

test('a code of an account with its own key signs in with that key', async () => {
  phone.write('cipher_enabled', 'false'); // Of an account before. It stays as it is.
  await agree();
  await shows('link.numberTitle');
  const {accountKey, keyId} = approveMoved();
  await shows('sync.stop');
  expect(phone.secrets).toEqual({csrf_token: 'abc', hashed_password: '', password: '', accountKey, accountKeyId: keyId});
  expect(phone.read('cipher_enabled')).toBe('false');
  expect(JSON.parse(phone.read('accountNotes')).lan).toEqual({v: 2, replaced: [], keys: {[HOME]: keyId}});
  expect(shown(t('account.notEncrypted'))).toBe(false);
  expect(NativeModules.AccountKey.all.size).toBe(0);
});

test.each([
  ['a box for somebody else', {box: 'A'.repeat(200)}],
  ['a key that is none', {publicKey: 'BAAA'}],
  ['no word about the key', {publicKey: null}],
  ['another name', {username: 'an'}],
])('content v 2 with %s cannot be read, and the session is given back', async (name, answerWith) => {
  await agree();
  await shows('link.numberTitle');
  approveMoved({}, answerWith);
  await shows('link.error.unreadable');
  await until(() => requests.some(request => request.includes('/logout')), 'the sign-out');
  expect(phone.secrets.accountKey).toBeFalsy();
  // The app lets go of the key once the server has answered the sign-out, a moment after it was asked.
  await until(() => NativeModules.AccountKey.all.size === 0, 'the key is forgotten');
});

test('a code of the older kind is refused for a name that has moved', async () => {
  phone.write('accountNotes', '{"lan":{"v":2,"replaced":[],"keys":{}}}');
  await agree();
  await shows('link.numberTitle');
  approve();
  await shows('link.error.olderCode');
  await until(() => requests.some(request => request.includes('/logout')), 'the sign-out');
  expect(phone.secrets.hashed_password).toBeFalsy();
});

test('a key that was replaced leaves the new password to a device with a keyboard', async () => {
  const accountKey = Buffer.alloc(32, 7);
  const keyId = b64u(Buffer.from(crypto.hkdfSync('sha256', accountKey, Buffer.alloc(0), 'clipcascade v2 key id', 32)).subarray(0, 8));
  phone.write('accountNotes', JSON.stringify({lan: {v: 2, replaced: [keyId], keys: {}}}));
  await agree();
  await shows('link.numberTitle');
  approveMoved({accountKey});
  await shows('link.error.replacedKey');
  await until(() => requests.some(request => request.includes('/logout')), 'the sign-out');
  expect(phone.secrets.accountKey).toBeFalsy();
  // The app lets go of the key once the server has answered the sign-out, a moment after it was asked.
  await until(() => NativeModules.AccountKey.all.size === 0, 'the key is forgotten');
});

test('takes over the settings of the computer, and forgets those of the server before', async () => {
  phone.write('server_url', 'http://192.168.1.99:8080');
  phone.write('websocket_url', 'ws://192.168.1.99:8080/clipsocket');
  phone.write('save_password', 'true');
  phone.write('file_device_name', 'Máy của Lan');
  phone.write('sync_requested', 'false');
  server.box = {encryption: false, key: '', salt: 'muối', hashRounds: 1000};
  approve();
  await agree();
  await shows('sync.stop');
  expect(['server_url', 'username', 'cipher_enabled', 'salt', 'hash_rounds', 'websocket_url', 'save_password'].map(phone.read))
    .toEqual([HOME, 'lan', 'false', 'muối', '1000', 'ws://192.168.1.10:8080/clipsocket', 'true']);
  expect(phone.secrets).toEqual({csrf_token: 'abc', hashed_password: '', password: '', accountKey: '', accountKeyId: ''});
  expect(server.claims[0].name).toBe('Máy của Lan');
  // Switched off for the account before; the yes on both devices is newer.
  expect(phone.runId).not.toBeNull();
});

test('starts sync the way the button does, and stays on the home screen when that fails', async () => {
  const version = jest.spyOn(Platform, 'Version', 'get').mockReturnValue(34);
  const asked = jest.spyOn(PermissionsAndroid, 'request').mockResolvedValue('denied');
  notifee.displayNotification.mockRejectedValue(new Error('No room for a notification'));
  try {
    approve();
    await agree();
    await shows('sync.detail.unknown');
    expect(shown(t('sync.start'))).toBe(true);
    expect(asked.mock.calls).toEqual([['android.permission.POST_NOTIFICATIONS']]);
    expect(phone.read('username')).toBe('lan');
  } finally {
    notifee.displayNotification.mockResolvedValue(undefined);
    asked.mockRestore();
    version.mockRestore();
  }
});

describe.each(['en', 'vi'])('every end says what to do (%s)', language => {
  beforeEach(() => { phone.language = {override: language, language}; });
  const ends = async (key, ...where) => {
    await agree(...where);
    await shows(key);
    expect(t(key)).toBe(STRINGS[language][key]);
    expect(shown(t('link.endedTitle'))).toBe(true);
    nothingKept();
    await tap('common.close');
    await shows('login.intro');
    await until(() => !button('login.submit')?.props.disabled && button('login.submit'), 'the form is free again');
  };

  test('used by another device', async () => {
    server.onClaim = () => answer(409, '');
    await ends('link.error.taken');
  });
  test('expired before the phone came', async () => {
    server.onClaim = () => answer(410, '');
    await ends('link.error.expired');
  });
  test('nobody said yes in time', async () => {
    let first;
    server.finish = () => {
      first = first ?? Date.now();
      return Date.now() - first < 60000 ? answer(202, {state: 'waiting'}) : answer(410, '');
    };
    await ends('link.error.expired');
  });
  test('refused on the computer', async () => {
    server.finish = () => answer(410, '');
    await ends('link.error.refused');
  });
  test('the only yes got lost', async () => {
    server.finish = () => {
      signedIn = true; // the cookie came, the rest did not
      server.finish = () => answer(410, '');
      return null;
    };
    await ends('link.error.interrupted');
    expect(requests.at(-1)).toBe(`POST ${HOME}/logout`);
    expect(signedIn).toBe(false);
  });
  test('the server restarts behind another web server', async () => {
    let asked = 0;
    server.finish = () => {
      asked += 1;
      return answer(asked === 1 ? 202 : asked < 4 ? 502 : 410, asked === 1 ? {state: 'waiting'} : '');
    };
    await ends('link.error.interrupted');
  });
  test('a code of another secret, a box that does not open, and another name', async () => {
    server.onClaim = () => answer(403, '');
    await ends('link.error.unreadable');
    await act(async () => app.unmount());
    server.onClaim = null;
    server.claims = [];
    const {box} = makeCode();
    server.finish = () => { signedIn = true; return answer(200, {username: 'lan', box}); };
    await ends('link.error.unreadable');
    expect(requests.at(-1)).toBe(`POST ${HOME}/logout`);
    expect(signedIn).toBe(false);
    await act(async () => app.unmount());
    server.claims = [];
    approve('somebody else');
    await ends('link.error.unreadable');
    expect(signedIn).toBe(false);
  });
  test('no connection at home', async () => {
    server.at.clear();
    phone.probes[HOME] = 'refused';
    await ends('link.error.unreachableAtHome');
  });
  test('no connection to a server on the internet', async () => {
    server.at.clear();
    server.silent = true;
    phone.probes['https://clip.example.com'] = 'timeout';
    await ends('link.error.unreachable', 'https://clip.example.com');
  });
  test('no network at all, and a certificate the phone does not trust', async () => {
    server.at.clear();
    phone.probes[HOME] = 'offline';
    await ends('login.error.offline');
    await act(async () => app.unmount());
    phone.probes['https://clip.example.com'] = 'tlsUntrusted';
    await ends('login.error.tlsUntrusted', 'https://clip.example.com');
  });
  test('something else answers there, or an older server', async () => {
    server.ping = '<h1>Router</h1>';
    await ends('link.error.notClipCascade');
    expect(linkRequests()).toEqual([]);
    await act(async () => app.unmount());
    server.ping = 'pong';
    server.onClaim = () => answer(404, '');
    await ends('link.error.notClipCascade');
  });
  test('the server is ill, or has had enough', async () => {
    server.onClaim = () => answer(503, '');
    await ends('login.error.serverError');
    expect(server.claims.length).toBeGreaterThan(2);
    await act(async () => app.unmount());
    server.claims = [];
    server.onClaim = () => answer(429, '');
    await ends('login.error.tooMany');
    expect(server.claims).toHaveLength(1);
  });
  test('the server forgets the session at once', async () => {
    server.forgetful = true;
    approve();
    await ends('login.error.unverified');
    expect(signedIn).toBe(false);
  });
  test('a code that is not complete, opened from outside', async () => {
    server.code = makeCode();
    await start();
    await shows('login.intro');
    await open(server.code.text().slice(0, -1));
    await shows('link.error.incomplete');
    expect(texts().join()).not.toContain(server.code.id);
    await tap('common.close');
    await shows('login.intro');
  });
});

test('asks for a lost answer again with the same ticket', async () => {
  server.lose = 2;
  await agree();
  await shows('link.numberTitle');
  expect(server.claims).toHaveLength(3);
  expect(new Set(server.claims.map(claim => claim.ticket)).size).toBe(1);
});

test('a server that stumbles while the person decides does not end it', async () => {
  let count = 0;
  server.finish = () => {
    count += 1;
    if (count < 4) return [null, answer(503, ''), answer(429, '')][count - 1];
    approve();
    return answer(202, {state: 'waiting'});
  };
  await agree();
  await shows('sync.stop');
});

test('prefers the main address, but takes another one when only that answers', async () => {
  server.at.add(OTHER);
  server.delay[HOME] = 200;
  await agree(HOME, '100.101.102.103');
  await shows('link.numberTitle');
  expect(linkRequests()[0]).toContain(`${HOME}/`);
  await act(async () => app.unmount());
  await until(() => server.left === 1, 'the computer is told');

  server.at.delete(HOME);
  server.claims = [];
  approve();
  await agree(HOME, '100.101.102.103');
  await shows('sync.stop');
  expect(phone.read('server_url')).toBe(OTHER);
  expect(phone.read('websocket_url')).toBe('ws://100.101.102.103:8080/clipsocket');
});

const alertButton = async key => {
  const buttons = Alert.alert.mock.calls.at(-1)[2];
  await act(async () => buttons.find(one => one.text === t(key)).onPress());
};

test('http:// on the internet needs its own yes, before anything is sent', async () => {
  server.at.add(PUBLIC);
  await agree(PUBLIC);
  await until(() => Alert.alert.mock.calls.length === 1, 'the question');
  expect(Alert.alert.mock.calls[0][0]).toBe(t('login.plainTitle'));
  expect(requests).toEqual([]);
  await alertButton('common.cancel');
  await shows('login.intro');
  expect(requests).toEqual([]);
  nothingKept();

  await open(server.code.text(PUBLIC));
  await shows('link.title');
  await pass(1);
  await tap('login.submit');
  await until(() => Alert.alert.mock.calls.length === 2, 'the question again');
  approve();
  await alertButton('login.plainAction');
  await shows('sync.stop');
});

test('another address on the internet gets nothing but a ping without its own yes', async () => {
  server.at = new Set([PUBLIC]);
  await agree(HOME, '203.0.113.5');
  await until(() => Alert.alert.mock.calls.length === 1, 'the question');
  expect(Alert.alert.mock.calls[0][1]).toContain(PUBLIC);
  expect(linkRequests()).toEqual([]);
  await alertButton('common.cancel');
  await shows('login.intro');
  expect(linkRequests()).toEqual([]);
});

test('Cancel and Back work while waiting, and a yes that comes too late signs nobody in', async () => {
  for (const leave of [() => tap('common.cancel'), pressBack]) {
    server.claims = [];
    server.finish = null;
    await agree();
    await shows('link.numberTitle');
    await leave();
    await shows('login.intro');
    await until(() => server.left === 1, 'the computer is told');
    approve();
    const before = linkRequests().length;
    await pass(5);
    expect(linkRequests()).toHaveLength(before);
    server.left = 0;
    nothingKept();
    expect(button('login.submit').props.disabled).toBe(false);
    await act(async () => app.unmount());
  }
  await start(); // for afterEach
});

test('Cancel in the very moment of the yes gives the session back', async () => {
  let reached = false;
  server.mode = () => { reached = true; return answer(200, {mode: 'P2S'}); };
  server.delay[HOME] = 2000;
  approve();
  await agree();
  await until(() => requests.some(request => request.endsWith('/validate-session')), 'the session');
  await tap('common.cancel');
  await shows('login.intro');
  await until(() => requests.at(-1) === `POST ${HOME}/logout` && !signedIn, 'signed out again');
  await until(() => !button('login.submit').props.disabled, 'the form is free again');
  expect(reached).toBe(true);
  nothingKept();
});

test('leaving the app ends it', async () => {
  await agree();
  await shows('link.numberTitle');
  await act(async () => app.unmount());
  await until(() => server.left === 1, 'the computer is told');
  const before = linkRequests().length;
  approve();
  await pass(5);
  expect(linkRequests()).toHaveLength(before);
  nothingKept();
  // Opened again: no code, no question.
  await start();
  await shows('login.intro');
  await pass(2);
  expect(shown(t('link.title'))).toBe(false);
});

test('a signed-in phone keeps everything until the person signs out', async () => {
  signedInAlready();
  server.code = makeCode();
  await start();
  await shows('sync.start');
  const before = JSON.stringify([...phone.storage]);
  requests = [];
  await open(server.code.text());
  await shows('link.signedInTitle');
  expect(shown(t('link.signedInText', {username: 'an', server: '192.168.1.10:8080'}))).toBe(true);
  await pass(1);
  await tap('link.keep');
  await shows('sync.start');
  expect(requests).toEqual([]);
  expect(JSON.stringify([...phone.storage])).toBe(before);
  expect(phone.secrets.hashed_password).toBe('key');

  await open(server.code.text());
  await shows('link.signedInTitle');
  await pass(1);
  await tap('link.signOut');
  // Signed out, and still asked about the server.
  await shows('link.title');
  expect(phone.secrets.hashed_password).toBe('');
  expect(linkRequests()).toEqual([]);
  approve();
  await pass(1);
  await tap('login.submit');
  await shows('sync.stop');
  expect(phone.read('username')).toBe('lan');
});

test('a code that opened the app waits until it has started', async () => {
  server.code = makeCode();
  phone.openedLink = server.code.text();
  phone.write('server_url', HOME);
  phone.write('username', 'an');
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
  server.delay[HOME] = 3000; // the check of the old session takes a while
  await start();
  await pass(1);
  expect(shown(t('start.checkingSignIn'))).toBe(true);
  expect(shown(t('link.title'))).toBe(false);
  await shows('link.title');
  expect(linkRequests()).toEqual([]);
});

test('a code that comes during a normal sign-in waits for its end', async () => {
  server.code = makeCode();
  await start();
  await shows('login.intro');
  for (const [index, value] of [HOME, 'an', 'mật khẩu'].entries()) {
    await act(async () => app.root.findAllByType(TextInput)[index].props.onChangeText(value));
  }
  server.delay[HOME] = 2000;
  await act(async () => { app.root.findAllByType(TextInput)[2].props.onSubmitEditing(); });
  await open(server.code.text());
  expect(shown(t('login.busy'))).toBe(true);
  expect(shown(t('link.title'))).toBe(false);
  await shows('link.signedInTitle');
  expect(phone.read('username')).toBe('an');
  expect(linkRequests()).toEqual([]);
});

test('a newer code replaces the question, but not a sign-in under way', async () => {
  await askFor();
  const newer = makeCode();
  await open(newer.text('http://192.168.1.77:8080'));
  await shows('link.title');
  expect(shown(HOME)).toBe(false);
  expect(shown('http://192.168.1.77:8080')).toBe(true);
  await open(server.code.text());
  await pass(1);
  await tap('login.submit');
  await shows('link.numberTitle');
  await open(server.code.text()); // the page's button once more
  expect(shown(t('link.busy'))).toBe(false);
  expect(shown('0421')).toBe(true);
  await open(newer.text('http://192.168.1.77:8080'));
  await shows('link.busy');
  expect(shown('0421')).toBe(true);
  approve();
  await shows('sync.stop');
  expect(phone.read('server_url')).toBe(HOME);
});

describe('scanning in the app', () => {
  const CAMERA = 'android.permission.CAMERA';
  const {GRANTED, DENIED, NEVER_ASK_AGAIN} = PermissionsAndroid.RESULTS;
  let allowed;
  let answers; // of the person to Android's question, in turn
  let mocks;
  beforeEach(() => {
    phone.camera = true;
    allowed = false;
    answers = [];
    mocks = [
      jest.spyOn(PermissionsAndroid, 'check').mockImplementation(async () => allowed),
      jest.spyOn(PermissionsAndroid, 'request').mockImplementation(async () => {
        const reply = answers.shift();
        allowed = reply === GRANTED;
        return reply;
      }),
      jest.spyOn(Linking, 'openSettings').mockResolvedValue(undefined),
      jest.spyOn(AccessibilityInfo, 'announceForAccessibility').mockImplementation(() => {}),
    ];
  });
  afterEach(() => mocks.forEach(mock => mock.mockRestore()));
  // One of Jest's own stand-ins, which must stay.
  beforeEach(() => AppState.addEventListener.mockImplementation(() => ({remove: () => {}})));

  const picture = () => app.root.findAll(node => node.type === 'CodeScannerView')[0];
  const camera = (event, data = {}) => act(async () => picture().props[`on${event}`]({nativeEvent: data}));
  const comeBack = () => act(async () => {
    AppState.addEventListener.mock.calls.filter(([name]) => name === 'change').forEach(([, listener]) => listener('active'));
  });
  const openScanner = async () => {
    server.code = makeCode();
    await start();
    await shows('login.intro');
    requests = [];
    await tap('scan.action');
  };
  const scannedText = () => {
    const [front, fragment] = server.code.text().split('#');
    return `${decodeURIComponent(front.split('u=')[1])}/link#${fragment}`;
  };

  test('is the first thing on the sign-in screen, and says where the code is', async () => {
    await start();
    await shows('login.codeText');
    const order = texts();
    expect(order.indexOf(t('scan.action'))).toBeLessThan(order.indexOf(t('login.server')));
    expect(PermissionsAndroid.check).not.toHaveBeenCalled();
    expect(PermissionsAndroid.request).not.toHaveBeenCalled();
  });

  test('is not offered without a camera', async () => {
    phone.camera = false;
    await start();
    await shows('login.server');
    for (const key of ['scan.action', 'login.codeTitle', 'login.formTitle']) expect(shown(t(key))).toBe(false);
  });

  test('says why before Android asks, then scans and signs in', async () => {
    await openScanner();
    await shows('scan.why');
    expect(PermissionsAndroid.request).not.toHaveBeenCalled();
    expect(picture()).toBeUndefined();
    answers = [GRANTED];
    await tap('scan.continue');
    await until(picture, 'the picture');
    expect(PermissionsAndroid.request.mock.calls).toEqual([[CAMERA]]);
    expect(shown(t('link.scanText'))).toBe(true);
    await camera('CodeRead', {text: scannedText()});
    await shows('link.title');
    expect(shown(HOME)).toBe(true);
    expect(picture()).toBeUndefined(); // so the camera is closed
    expect(AccessibilityInfo.announceForAccessibility).toHaveBeenCalledWith(t('scan.found'));
    expect(requests).toEqual([]);
    approve();
    await pass(1);
    await tap('login.submit');
    await shows('sync.stop');
    expect(phone.read('username')).toBe('lan');
  });

  test('Cancel after a scan leads back to the form', async () => {
    allowed = true;
    await openScanner();
    await until(picture, 'the picture');
    expect(PermissionsAndroid.request).not.toHaveBeenCalled();
    await camera('CodeRead', {text: scannedText()});
    await shows('link.title');
    await tap('common.cancel');
    await shows('login.intro');
    expect(picture()).toBeUndefined();
    expect(requests).toEqual([]);
  });

  test('another code is named as such, never shown, and scanning goes on', async () => {
    allowed = true;
    await openScanner();
    await until(picture, 'the picture');
    const others = ['https://evil.example/pay?x=1', 'WIFI:S:Quán;T:WPA;P:matkhau;;', '', 'javascript:alert(1)',
      scannedText().slice(0, -1), scannedText().replace('#1,', '#2,'), 'http://192.168.1.10:8080/share#1,abc,def'];
    for (const text of others) {
      await camera('CodeRead', {text});
      expect(shown(t('link.scanForeign'))).toBe(true);
      expect(picture()).toBeDefined();
      if (text) expect(texts().join()).not.toContain(text.slice(0, 12));
    }
    await pass(5);
    expect(shown(t('link.scanForeign'))).toBe(false);
    expect(requests).toEqual([]);
    await camera('CodeRead', {text: scannedText()});
    await shows('link.title');
  });

  test('refused: says how else to sign in, and can ask again', async () => {
    await openScanner();
    answers = [DENIED, GRANTED];
    await tap('scan.continue');
    await shows('link.scanRefused');
    expect(shown(t('scan.blocked'))).toBe(false);
    expect(picture()).toBeUndefined();
    await tap('scan.askAgain');
    await until(picture, 'the picture');
  });

  test('refused for good: opens the settings, and scans after coming back', async () => {
    await openScanner();
    answers = [NEVER_ASK_AGAIN];
    await tap('scan.continue');
    await shows('scan.blocked');
    expect(shown(t('link.scanRefused'))).toBe(true);
    await tap('scan.settings');
    expect(Linking.openSettings).toHaveBeenCalledTimes(1);
    await comeBack(); // without having changed it
    expect(shown(t('scan.blocked'))).toBe(true);
    allowed = true;
    await comeBack();
    await until(picture, 'the picture');
    allowed = false; // taken back while the app was away
    await comeBack();
    await shows('scan.why');
    expect(picture()).toBeUndefined();
  });

  test('Cancel and Back close the camera', async () => {
    allowed = true;
    for (const leave of [() => tap('common.cancel'), pressBack]) {
      await openScanner();
      await until(picture, 'the picture');
      await leave();
      await shows('login.intro');
      expect(picture()).toBeUndefined();
      await act(async () => app.unmount());
    }
    await start(); // for afterEach
  });

  test('a light only where there is one', async () => {
    allowed = true;
    await openScanner();
    await until(picture, 'the picture');
    await camera('CameraReady', {torch: false});
    expect(button('scan.torchOn')).toBeUndefined();
    await camera('CameraReady', {torch: true});
    expect(picture().props.torch).toBe(false);
    await tap('scan.torchOn');
    expect(picture().props.torch).toBe(true);
    await tap('scan.torchOff');
    expect(picture().props.torch).toBe(false);
  });

  test('a camera that does not work is explained, and can be tried again', async () => {
    allowed = true;
    await openScanner();
    await until(picture, 'the picture');
    const first = picture();
    await camera('CameraFailed');
    expect(shown(t('scan.failed'))).toBe(true);
    await tap('scan.tryAgain');
    expect(shown(t('scan.failed'))).toBe(false);
    expect(picture()).not.toBe(first); // a new one, which opens the camera again
    // Coming back opens it as well.
    await camera('CameraFailed');
    await camera('CameraReady', {torch: false});
    expect(shown(t('scan.failed'))).toBe(false);
  });

  test('a link that is opened meanwhile takes over', async () => {
    allowed = true;
    await openScanner();
    await until(picture, 'the picture');
    await open(server.code.text());
    await shows('link.title');
    expect(picture()).toBeUndefined();
    await tap('common.cancel');
    await shows('login.intro');
    expect(picture()).toBeUndefined();
  });
});
