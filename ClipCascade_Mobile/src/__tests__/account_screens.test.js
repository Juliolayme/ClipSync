// What a person sees of the account's key (docs/v1/KEYS.md, sections 6, 8 and 10), with the real screens and a small
// server in memory. The steps themselves are in account_key.test.mjs.
import React from 'react';
import {Alert, BackHandler, NativeModules, TextInput} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

const crypto = require('crypto');
const phone = require('../jest/phone');
const App = require('../App').default;
const {STRINGS, translate} = require('../Strings');

const {act} = ReactTestRenderer;
const HOME = 'http://192.168.1.10:8080';
const OLD = 'mật khẩu cũ';
const NEW = 'mật khẩu mới của Lan';

let app;
let server;
let requests;

const answer = (status, body = '', location) => {
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  return {ok: status < 400, status, headers: {get: () => location ?? null}, text: async () => text, json: async () => JSON.parse(text)};
};
const refuse = (status, reason, more) => answer(status, {reason, ...more});
const fast = password => crypto.createHash('sha3-512').update(password).digest('hex');

// {password, salt, rounds, keyId, wrapped}, where password is what the form has to say.
const respond = (path, init) => {
  const {account} = server;
  const body = init.body && path !== '/login' ? JSON.parse(init.body) : null;
  if (server.broken[path]) return server.broken[path]();
  if (path === '/sign-in-parameters?username=lan') return answer(200, account.salt ? {v: 2, salt: account.salt, rounds: account.rounds} : {v: 1});
  if (path === '/login' && init.method === 'POST') {
    const right = new URLSearchParams(init.body).get('password') === account.password;
    if (right) server.signedIn = true;
    return answer(200, right ? '' : 'Bad credentials');
  }
  if (path === '/login') return answer(200, '<html><body><form><input name="_csrf" value="abc"/></form></body></html>');
  if (path === '/logout') { server.signedIn = false; return answer(200); }
  if (path === '/validate-session') return answer(200, server.signedIn ? 'OK' : 'no');
  if (path === '/csrf-token') return answer(200, {token: 'abc'});
  if (path === '/server-mode') return answer(200, {mode: 'P2S'});
  if (path === '/max-size') return answer(200, {maxsize: 1000000});
  if (path === '/account-protection') return server.signedIn ? answer(200, {v: account.salt ? 2 : 1, keyId: account.keyId ?? null}) : answer(302, '', `${HOME}/login`);
  if (path === '/account-key/open') return body.proof === account.password ? answer(200, {keyId: account.keyId ?? null, wrapped: account.wrapped ?? null}) : refuse(403, 'wrongPassword');
  if (path === '/account-key') { Object.assign(account, {keyId: body.keyId, wrapped: body.wrapped}); return answer(204); }
  if (path === '/account-key/move') {
    if (body.currentPassword !== account.password) return refuse(403, 'wrongPassword');
    server.account = {password: body.proof, salt: body.salt, rounds: body.rounds, keyId: body.keyId, wrapped: body.wrapped};
    return answer(204);
  }
  if (path === '/update-password') {
    server.account = {password: body.newPassword, salt: body.salt, rounds: body.rounds};
    server.signedIn = false;
    return answer(200, 'Password updated successfully');
  }
  return answer(404);
};

beforeEach(() => {
  requests = [];
  server = {account: {password: fast(OLD)}, signedIn: false, broken: {}};
  phone.storage.clear();
  phone.secrets = {};
  phone.keyLost = false;
  phone.runId = null;
  phone.language = {override: 'system', language: 'vi'};
  jest.clearAllMocks();
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  jest.spyOn(BackHandler, 'addEventListener');
  global.fetch = jest.fn(async (url, init = {}) => {
    if (!url.startsWith(HOME)) throw new TypeError('Network request failed');
    requests.push(`${init.method || 'GET'} ${url.slice(HOME.length)}`);
    return respond(url.slice(HOME.length), init);
  });
});
afterEach(async () => {
  await act(async () => { phone.write('wsIsRunning', 'false'); phone.runId = null; app.unmount(); });
  expect(NativeModules.AccountKey.all.size).toBe(0); // Nothing of a password is left.
});

const texts = () => app.root.findAll(node => typeof node.type === 'string').flatMap(node => node.children.filter(child => typeof child === 'string'));
const t = (key, values) => translate(phone.language.language, key, values);
const shown = (key, values) => texts().includes(t(key, values));
const until = async (condition, what) => {
  for (let i = 0; i < 300; i++) {
    if (condition()) return;
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
  }
  throw new Error(`Never happened: ${what}. On screen: ${texts().join(' | ')}`);
};
const shows = (key, values) => until(() => shown(key, values), key);
const start = async () => { await act(async () => { app = ReactTestRenderer.create(<App />); }); };
const boxes = () => app.root.findAllByType(TextInput);
const type = (index, value) => act(async () => boxes()[index].props.onChangeText(value));
const tap = async key => {
  const found = app.root.findAll(node => node.props.accessibilityRole === 'button' && node.props.onPress
    && (node.props.accessibilityLabel === t(key) || node.findAll(child => child.props.children === t(key)).length > 0));
  if (!found.length) throw new Error(`No button "${t(key)}". On screen: ${texts().join(' | ')}`);
  await act(async () => { found.at(-1).props.onPress(); });
};
const asks = async key => {
  await until(() => Alert.alert.mock.calls.at(-1)?.[1] === t(key), key);
  return label => act(async () => {
    const [, , buttons] = Alert.alert.mock.calls.at(-1);
    Alert.alert.mockClear();
    buttons.find(({text}) => text === t(label)).onPress();
  });
};
const signIn = async (password = OLD) => {
  await shows('login.intro');
  for (const [index, value] of [HOME, 'lan', password].entries()) await type(index, value);
  await tap('login.submit');
};
const signedInTheOlderWay = () => {
  server.signedIn = true;
  phone.write('server_url', HOME);
  phone.write('username', 'lan');
  phone.write('cipher_enabled', 'true');
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key', password: ''};
};
const fill = async (current, next, repeated = next) => {
  for (const [index, value] of [current, next, repeated].entries()) await type(index, value);
};

test('moving: the line, the fields and their mistakes, and the end', async () => {
  signedInTheOlderWay();
  await start();
  await shows('account.line');
  expect(JSON.parse(phone.read('accountNotes'))).toEqual({lan: {v: 1}}); // A sign-in from before this version.
  await tap('account.line');
  expect(shown('newKey.text')).toBe(true);
  expect(boxes()).toHaveLength(3);
  for (const [fields, error] of [
    [['', NEW], 'missing'], [[OLD, 'ngắn'], 'short'], [[OLD, 'matkhau123456'], 'common'], [[OLD, NEW, `${NEW} `], 'different'],
    [[NEW, NEW.normalize('NFD')], 'same'], [['sai', NEW], 'wrong'],
  ]) {
    await fill(...fields);
    await tap('newKey.action');
    await shows(`newKey.error.${error}`);
  }
  expect(requests.filter(request => request.includes('/account-key/move'))).toHaveLength(1); // Only the last one was sent.
  await act(async () => boxes()[1].props.onEndEditing());
  await shows('newKey.warning');

  await fill(OLD, NEW);
  await tap('newKey.action');
  await shows('newKey.done');
  expect(shown('account.line')).toBe(false);
  expect(phone.secrets).toEqual({csrf_token: 'abc', hashed_password: '', password: '', accountKey: expect.any(String), accountKeyId: server.account.keyId});
  expect(JSON.parse(phone.read('accountNotes')).lan).toEqual({v: 2, replaced: [], keys: {[HOME]: server.account.keyId}});
  expect(phone.runId).toBeNull(); // Sync was off, and stays off.
  const all = [...phone.storage.values()].join();
  for (const secret of [phone.secrets.accountKey, server.account.password, NEW, fast(OLD)]) expect(all).not.toContain(secret);
});

test('moving with sync on: it goes on with the new key', async () => {
  signedInTheOlderWay();
  phone.write('sync_requested', 'true');
  await start();
  await shows('sync.stop');
  await shows('account.line');
  await tap('account.line');
  await fill(OLD, NEW);
  // The stand-in for the service ends as soon as it is asked to.
  const stopping = setInterval(() => { if (phone.read('wsIsRunning') === 'false') phone.runId = null; }, 5);
  await tap('newKey.action');
  await until(() => phone.secrets.accountKeyId && phone.runId !== null && phone.read('wsIsRunning') === 'true', 'sync to go on');
  clearInterval(stopping);
  await shows('sync.stop');
});

test('a password that the app makes is shown, and can be used', async () => {
  signedInTheOlderWay();
  await start();
  await shows('account.line');
  await tap('account.line');
  await type(0, OLD);
  await tap('newKey.make');
  await shows('newKey.made');
  const [, next, repeated] = boxes().map(box => box.props.value);
  expect(next).toMatch(/^[a-hjkmnp-z2-9]{16}$/);
  expect(repeated).toBe(next);
  expect(NativeModules.NativeBridgeModule.setPasswordVisibility).toBeDefined();
  await tap('newKey.action');
  await shows('newKey.done');
});

test('moving: another device was first, or nobody knows', async () => {
  signedInTheOlderWay();
  await start();
  await shows('account.line');
  await tap('account.line');
  await fill(OLD, NEW);
  server.broken['/account-key/move'] = () => { throw new TypeError('Network request failed'); };
  server.broken['/sign-in-parameters?username=lan'] = () => answer(502);
  await tap('newKey.action');
  await shows('newKey.unknown');
  // Another password must not take the place of one that may count already.
  expect(boxes().map(box => box.props.editable)).toEqual([false, false, false]);
  server.broken = {'/account-key/move': () => refuse(409, 'moved')};
  server.account = {password: 'v2.another', salt: 'AAECAwQFBgcICQoLDA0ODw', rounds: 1000000, keyId: 'Nwix7FSfz74', wrapped: ''};
  await tap('newKey.action');
  await shows('login.error.movedElsewhere');
  expect(shown('login.intro')).toBe(true);
});

test('Android’s way back closes the form', async () => {
  signedInTheOlderWay();
  await start();
  await shows('account.line');
  await tap('account.line');
  await act(async () => { expect(BackHandler.addEventListener.mock.calls.at(-1)[1]()).toBe(true); });
  await shows('account.line');
});

test('the line is not there for an older server', async () => {
  signedInTheOlderWay();
  server.broken['/account-protection'] = () => answer(404);
  await start();
  await shows('sync.start');
  await until(() => requests.includes('GET /account-protection'), 'the question');
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 50)); });
  expect(shown('account.line')).toBe(false);
});

test('encryption that is off is said on the first screen', async () => {
  signedInTheOlderWay();
  phone.write('cipher_enabled', 'false');
  await start();
  await shows('account.notEncrypted');
});

test('signing in to a moved account, and that its password was changed on another device', async () => {
  server.account = {};
  phone.write('accountNotes', '{"lan":{"v":2,"replaced":[],"keys":{}}}');
  await start();
  // Somebody has moved it with this password.
  const made = JSON.parse(await NativeModules.AccountKey.stretch(Buffer.from(NEW).toString('base64'), null, 0));
  NativeModules.AccountKey.forget(made.id);
  server.account = {password: made.proof, salt: made.salt, rounds: made.rounds};
  await signIn('không đúng');
  await shows('login.error.credentials');
  await type(2, NEW);
  await tap('login.submit');
  await shows('sync.start');
  expect(phone.secrets.accountKeyId).toBe(server.account.keyId);
  expect(shown('account.line')).toBe(false);
  expect(Alert.alert).not.toHaveBeenCalled();
  expect(global.fetch.mock.calls.map(([, init]) => init?.body).join()).not.toMatch(/[0-9a-f]{128}/);

  const first = server.account.keyId;
  Object.assign(server.account, {keyId: 'Nwix7FSfz74'});
  await act(async () => app.unmount());
  await start();
  await shows('sync.detail.accountChanged');
  // This app was signed in with the first key, and now the server has it again after another one.
  server.account.keyId = null;
  await tap('sync.signInAgain');
  expect(phone.secrets.accountKey).toBe('');
  await signIn(NEW);
  await shows('sync.start');
  expect(JSON.parse(phone.read('accountNotes')).lan.replaced).toEqual([first]);
});

test('a key that came back from a backup wants a new password', async () => {
  phone.write('accountNotes', '{"lan":{"v":2,"replaced":["Nwix7FSfz74"],"keys":{}}}');
  const made = JSON.parse(await NativeModules.AccountKey.stretch(Buffer.from(NEW).toString('base64'), null, 0));
  NativeModules.AccountKey.forget(made.id);
  server.account = {password: made.proof, salt: made.salt, rounds: made.rounds, keyId: 'Nwix7FSfz74', wrapped: 'x'};
  await start();
  await signIn(NEW);
  await shows('newKey.replacedText');
  expect(boxes()).toHaveLength(2);
  await type(0, NEW);
  await type(1, NEW);
  await tap('newKey.replacedAction');
  await shows('newKey.error.same');
  // Closed: signed out.
  await tap('common.cancel');
  await shows('login.intro');
  await until(() => requests.includes('POST /logout'), 'the sign-out');
  await signIn(NEW);
  await shows('newKey.replacedText');
  await type(0, 'k7mvq2xw9thc4npz');
  await type(1, 'k7mvq2xw9thc4npz');
  await tap('newKey.replacedAction');
  await shows('sync.start');
  expect(phone.secrets.accountKeyId).toBe(server.account.keyId);
  expect(server.account.keyId).not.toBe('Nwix7FSfz74');
});

test('the older way for a name that has moved is asked about each time', async () => {
  phone.write('accountNotes', '{"lan":{"v":2,"replaced":[],"keys":{}}}');
  await start();
  await signIn();
  await (await asks('login.olderWayText'))('common.cancel');
  await until(() => !shown('login.busy'), 'the end');
  expect(requests).toEqual(['GET /sign-in-parameters?username=lan']);
  await tap('login.submit');
  await (await asks('login.olderWayText'))('login.anyway');
  await shows('sync.start');
  expect(phone.secrets.accountKeyId).toBe('');
});

test('signing out takes the key along and keeps the notes', async () => {
  signedInTheOlderWay();
  Object.assign(phone.secrets, {hashed_password: '', accountKey: 'x', accountKeyId: 'Nwix7FSfz74'});
  phone.write('accountNotes', '{"lan":{"v":2,"replaced":[],"keys":{}}}');
  server.account = {salt: 'AAECAwQFBgcICQoLDA0ODw', rounds: 1000000, keyId: 'Nwix7FSfz74'};
  await start();
  await shows('sync.start');
  await act(async () => { app.root.find(node => node.props.accessibilityRole === 'tab' && node.props.onPress
    && node.findAll(child => child.props.children === t('tab.settings')).length > 0).props.onPress(); });
  expect(shown('account.older')).toBe(false);
  await tap('signOut.action');
  await act(async () => Alert.alert.mock.calls.at(-1)[2].at(-1).onPress());
  await shows('login.intro');
  expect(phone.secrets).toMatchObject({accountKey: '', accountKeyId: ''});
  expect(JSON.parse(phone.read('accountNotes')).lan.v).toBe(2);
});

test('a phone whose key went with its sign-in asks for the password at the start', async () => {
  signedInTheOlderWay();
  Object.assign(phone.secrets, {hashed_password: '', accountKey: '', accountKeyId: 'Nwix7FSfz74'});
  await start();
  await shows('login.error.accountChanged');
});

test('the page of a hotel in place of the server does not cost the key', async () => {
  signedInTheOlderWay();
  Object.assign(phone.secrets, {hashed_password: '', accountKey: 'x', accountKeyId: 'Nwix7FSfz74'});
  server.account = {salt: 'AAECAwQFBgcICQoLDA0ODw', rounds: 1000000, keyId: 'Nwix7FSfz74'};
  for (const path of ['/validate-session', '/account-protection']) server.broken[path] = () => answer(200, '<html>Hotel</html>');
  await start();
  await shows('sync.start');
  expect(phone.secrets.accountKey).toBe('x');
});
