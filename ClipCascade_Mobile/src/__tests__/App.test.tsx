/**
 * The real app, rendered on the stand-in phone from jest/phone.js.
 *
 * @format
 */

import React from 'react';
import {Alert, BackHandler, TextInput} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

const {act} = ReactTestRenderer;
const phone = require('../jest/phone');
const App = require('../App').default;
const {STRINGS} = require('../Strings');

let app: any;
let requests: string[];
// Each address answers like a ClipCascade server, or not at all.
let servers: Set<string>;
let signedIn: boolean;
let devices: any[];
let refused: boolean;
let parameters: string;

const answer = (status: number, body: string) => ({
  ok: status < 400, status, text: async () => body, json: async () => JSON.parse(body),
});

beforeEach(() => {
  requests = [];
  servers = new Set();
  phone.storage.clear();
  phone.secrets = {};
  phone.keyLost = false;
  phone.probes = {};
  phone.language = {override: 'system', language: 'en'};
  jest.clearAllMocks();
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  signedIn = false;
  devices = [];
  refused = false;
  parameters = '{"v":1}';
  (global as any).fetch = jest.fn(async (url: string, init: any = {}) => {
    const base = /^https?:\/\/[^/]+/.exec(url)![0];
    if (!servers.has(base)) {
      if (!base.includes('githubusercontent')) requests.push(`${init.method || 'GET'} ${url}`);
      throw new TypeError('Network request failed');
    }
    requests.push(`${init.method || 'GET'} ${url}`);
    const path = url.slice(base.length);
    if (path === '/login' && init.method === 'POST') {
      signedIn = !refused;
      return answer(200, refused ? 'Bad credentials' : '');
    }
    if (path === '/login') return answer(200, '<html><body><form><input name="_csrf" value="abc"/></form></body></html>');
    if (path === '/validate-session') return answer(200, signedIn ? 'OK' : 'no');
    if (path.startsWith('/my-devices')) {
      if (!signedIn) return init.method === 'DELETE' ? answer(403, '') : answer(200, '<html>');
      if (init.method !== 'DELETE') return answer(200, JSON.stringify({version: 1, now: Date.now(), devices}));
      devices = devices.filter(device => device.current || (path !== '/my-devices' && path !== `/my-devices/${device.id}`));
      return answer(204, '');
    }
    if (path.startsWith('/sign-in-parameters?username=')) return answer(200, parameters);
    if (path === '/csrf-token') return answer(200, '{"token":"abc"}');
    if (path === '/server-mode') return answer(200, '{"mode":"P2S"}');
    if (path === '/max-size') return answer(200, '{"maxsize":1000000}');
    return answer(404, '');
  });
});

afterEach(async () => {
  await act(async () => app.unmount());
});

const texts = () => app.root.findAll((node: any) => typeof node.type === 'string')
  .flatMap((node: any) => node.children.filter((child: any) => typeof child === 'string'));

const until = async (condition: () => boolean, what: string) => {
  for (let i = 0; i < 100; i++) {
    if (condition()) return;
    await act(async () => { await new Promise<void>(resolve => setTimeout(resolve, 20)); });
  }
  throw new Error(`Never happened: ${what}. On screen: ${texts().join(' | ')}`);
};
const shows = (text: string) => until(() => texts().includes(text), text);

const start = async () => {
  await act(async () => { app = ReactTestRenderer.create(<App />); });
};

const signInTo = async (server: string) => {
  await start();
  await shows(STRINGS.en['login.intro']);
  for (const [index, value] of [server, 'an', 'mật khẩu'].entries()) {
    await act(async () => app.root.findAllByType(TextInput)[index].props.onChangeText(value));
  }
  await act(async () => { app.root.findAllByType(TextInput)[2].props.onSubmitEditing(); });
};

const asked = () => (Alert.alert as jest.Mock).mock.calls.length;
const press = async (label: string) => {
  const buttons = (Alert.alert as jest.Mock).mock.calls.at(-1)[2];
  await act(async () => buttons.find((button: any) => button.text === label).onPress());
};
const PLAIN_YES = STRINGS.en['login.plainAction'];
// On http:// the app asks once whether an account that uses the older way may sign in (docs/v1/KEYS.md, T12).
const OLDER_YES = STRINGS.en['login.anyway'];

test('a new phone shows the sign-in screen', async () => {
  await start();
  await shows(STRINGS.en['login.intro']);
  expect(texts()).toContain(STRINGS.en['login.server']);
});

test('uses a language that changed while no screen was open', async () => {
  phone.language = {override: 'vi', language: 'vi'};
  await start();
  await shows(STRINGS.vi['login.intro']);
});

test('a signed-in phone opens on the sync screen', async () => {
  phone.write('server_url', 'http://192.168.1.10:8080');
  phone.write('username', 'an');
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
  await start();
  await shows(STRINGS.en['sync.start']);
});

test('sync that Android ended goes on when the app is opened', async () => {
  phone.write('server_url', 'http://192.168.1.10:8080');
  phone.write('username', 'an');
  phone.write('sync_requested', 'true');
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
  await start();
  await shows(STRINGS.en['sync.stop']);
  await act(async () => { phone.write('wsIsRunning', 'false'); phone.runId = null; });
});

test('sync that the person stopped stays off', async () => {
  phone.write('server_url', 'http://192.168.1.10:8080');
  phone.write('username', 'an');
  phone.write('sync_requested', 'false');
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
  await start();
  await shows(STRINGS.en['sync.start']);
  expect(phone.runId).toBeNull();
});

test('a sign-in that can no longer be decrypted leads to the sign-in screen, not to a dead end', async () => {
  phone.write('server_url', 'http://192.168.1.10:8080');
  phone.write('username', 'an');
  phone.secrets = {csrf_token: 'locked', hashed_password: 'locked'};
  phone.keyLost = true;
  await start();
  await shows(STRINGS.en['login.error.signInLost']);
  expect(phone.secrets).toEqual({password: '', hashed_password: '', csrf_token: '', accountKeyId: '', accountKey: ''});
  expect(app.root.findAllByType(TextInput)[1].props.value).toBe('an');
});

test('a server at home is used after one question, and the next time without', async () => {
  servers.add('http://192.168.1.10:8080');
  await signInTo('192.168.1.10:8080');
  await until(() => asked() === 1, 'the question');
  expect((Alert.alert as jest.Mock).mock.calls[0][1]).toBe(STRINGS.en['login.unprotectedText']);
  expect(requests).toEqual(['GET http://192.168.1.10:8080/sign-in-parameters?username=an']);
  await press(OLDER_YES);
  await shows(STRINGS.en['sync.start']);
  await act(async () => app.unmount());
  signedIn = false;
  await signInTo('192.168.1.10:8080');
  await shows(STRINGS.en['sync.start']);
  expect(asked()).toBe(1);
  expect(requests.every(request => request.includes(' http://192.168.1.10:8080/'))).toBe(true);
});

test('a public address with a port is tried over https first, and http waits for a yes', async () => {
  servers.add('http://clip.example.com:8080');
  phone.probes['https://clip.example.com:8080'] = 'tlsNotSupported';
  await signInTo('clip.example.com:8080');
  await until(() => asked() === 1, 'the question');
  expect(requests).toEqual(['GET https://clip.example.com:8080/sign-in-parameters?username=an']);
  await press(STRINGS.en['common.cancel']);
  await shows(STRINGS.en['login.error.notSecure']);
  expect(requests).toHaveLength(1);
  expect(app.root.findAllByType(TextInput)[0].props.value).toBe('clip.example.com:8080');

  await act(async () => { app.root.findAllByType(TextInput)[2].props.onSubmitEditing(); });
  await until(() => asked() === 2, 'the question again');
  await press(PLAIN_YES);
  await until(() => asked() === 3, 'the question about the older way');
  await press(OLDER_YES);
  await shows(STRINGS.en['sync.start']);
  expect(phone.read('server_url')).toBe('http://clip.example.com:8080');
});

test('a bad certificate never leads to http', async () => {
  servers.add('http://clip.example.com');
  phone.probes['https://clip.example.com'] = 'tlsUntrusted';
  await signInTo('clip.example.com');
  await shows(STRINGS.en['login.error.tlsUntrusted']);
  expect(asked()).toBe(0);
  expect(requests.some(request => request.includes(' http://'))).toBe(false);
});

test('http:// typed for a public server is questioned once, before anything is sent', async () => {
  servers.add('http://203.0.113.5:8080');
  await signInTo('http://203.0.113.5:8080');
  await until(() => asked() === 1, 'the question');
  expect(requests).toEqual([]);
  await press(PLAIN_YES);
  await until(() => asked() === 2, 'the question about the older way');
  await press(OLDER_YES);
  await shows(STRINGS.en['sync.start']);

  // The session has ended; the same address is used again.
  await act(async () => app.unmount());
  signedIn = false;
  await signInTo('http://203.0.113.5:8080');
  await shows(STRINGS.en['sync.start']);
  expect(asked()).toBe(2);
});

/* The devices that are signed in */

const SERVER = 'http://192.168.1.10:8080';
const keepSignIn = () => {
  servers.add(SERVER);
  phone.write('server_url', SERVER);
  phone.write('username', 'an');
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
};
const tap = async (label: string) => {
  const found = app.root.findAll((node: any) => node.props.accessibilityRole === 'button' && node.props.onPress
    && (node.props.accessibilityLabel === label || node.findAll((child: any) => child.props.children === label).length > 0));
  if (!found.length) throw new Error(`No button "${label}". On screen: ${texts().join(' | ')}`);
  await act(async () => { found.at(-1).props.onPress(); });
};
const device = (id: string, name: string, values = {}) => ({
  id, name, kind: 'windows', system: '', signedInAt: Date.now(), lastUsedAt: Date.now(), connected: false, current: false, ...values,
});

test('the list of devices, signing out one and then all others', async () => {
  keepSignIn();
  signedIn = true;
  devices = [
    device('own', 'Pixel 5', {kind: 'android', current: true, connected: true}),
    device('pc', 'Máy bàn', {connected: true}),
    device('web', 'Chrome', {kind: 'browser', system: 'windows'}),
    device('old', ''),
  ];
  await start();
  await shows(STRINGS.en['sync.start']);
  await act(async () => { app.root.find((node: any) => node.props.accessibilityRole === 'tab' && node.props.onPress
    && node.findAll((child: any) => child.props.children === STRINGS.en['tab.settings']).length > 0).props.onPress(); });
  await tap(STRINGS.en['devices.open']);
  await shows('Máy bàn');
  expect(texts()).toEqual(expect.arrayContaining([
    'Pixel 5', STRINGS.en['devices.this'], 'Chrome on Windows', STRINGS.en['devices.unnamed.windows'], 'Windows computer · Connected',
  ]));
  expect(texts().filter((text: string) => text === STRINGS.en['devices.signOut'])).toHaveLength(3); // Not for this phone.

  await tap(STRINGS.en['devices.signOutNamed'].replace('{name}', 'Máy bàn'));
  expect((Alert.alert as jest.Mock).mock.calls.at(-1).slice(0, 2)).toEqual(['Sign out Máy bàn?', STRINGS.en['devices.askText']]);
  expect(requests.some(request => request.startsWith('DELETE'))).toBe(false);
  await press(STRINGS.en['devices.signOut']);
  await shows('Máy bàn is signed out.');
  expect(requests).toContain(`DELETE ${SERVER}/my-devices/pc`);
  expect(texts()).not.toContain('Máy bàn');
  expect(texts()).toContain(STRINGS.en['devices.lost']);

  await tap(STRINGS.en['devices.signOutOthers']);
  await press(STRINGS.en['devices.signOutOthers']);
  await shows(STRINGS.en['devices.alone']);
  expect(texts()).toContain('Pixel 5');

  // Somebody signs this phone out while its list is open.
  signedIn = false;
  await tap(STRINGS.en['common.back']);
  await tap(STRINGS.en['devices.open']);
  await shows(STRINGS.en['devices.error.signIn']);
  expect(texts()).not.toContain('Pixel 5');
  await tap(STRINGS.en['sync.signInAgain']);
  await shows(STRINGS.en['login.intro']);
});

test('a phone that was signed out says so and does not sign in by itself, also with a remembered password', async () => {
  keepSignIn();
  phone.write('save_password', 'true');
  phone.write('cipher_enabled', 'false');
  phone.write('sync_requested', 'true');
  phone.secrets.password = 'hash';
  await start();
  await shows(STRINGS.en['login.error.signedOut']);
  await until(() => app.root.findAllByType(TextInput)[2].props.placeholder === STRINGS.en['login.remembered'], 'the remembered password');
  expect(requests.some(request => request.includes('/login'))).toBe(false);

  // Never for another server or another name.
  await act(async () => app.root.findAllByType(TextInput)[0].props.onChangeText('http://192.168.1.11:8080'));
  expect(app.root.findAllByType(TextInput)[2].props.placeholder).toBeUndefined();
  await tap(STRINGS.en['login.submit']);
  await until(() => !texts().includes(STRINGS.en['login.error.signedOut']), 'another reason');
  expect(requests.some(request => request.includes('/login'))).toBe(false);
  await act(async () => app.root.findAllByType(TextInput)[0].props.onChangeText(SERVER));

  await tap(STRINGS.en['login.submit']);
  await shows(STRINGS.en['sync.start']);
  const sent = (global as any).fetch.mock.calls.find(([url, init]: any[]) => url === `${SERVER}/login` && init.method === 'POST')[1].body;
  expect(sent).toContain('password=hash');
});

test('a remembered password that the server no longer takes is forgotten', async () => {
  keepSignIn();
  phone.write('save_password', 'true');
  phone.write('cipher_enabled', 'false');
  phone.secrets.password = 'hash';
  refused = true;
  await start();
  await shows(STRINGS.en['login.error.signedOut']);
  await tap(STRINGS.en['login.submit']);
  await shows(STRINGS.en['login.error.credentials']);
  expect(app.root.findAllByType(TextInput)[2].props.placeholder).toBeUndefined();
});

test('a server in trouble does not look like a sign-out', async () => {
  keepSignIn();
  const {fetch} = global as any;
  (global as any).fetch = jest.fn(async (url: string, init: any) => (url.endsWith('/validate-session') ? answer(503, '') : fetch(url, init)));
  await start();
  await shows(STRINGS.en['sync.start']);
});

test('somebody who cannot sign in can make a fault report that says why', async () => {
  const back = jest.spyOn(BackHandler, 'addEventListener').mockImplementation(() => ({remove() {}}) as any);
  const report = () => texts().find((text: string) => text.startsWith('== '));
  phone.probes['http://192.168.1.77:9000'] = 'refused';
  await signInTo('192.168.1.77:9000');
  await shows(STRINGS.en['login.error.refused']);
  await tap(STRINGS.en['report.open']);
  await until(() => !!report(), 'the report');
  expect(report()).toMatch(/ signIn\.refused\n/);
  // What was typed in the form and is not saved yet, but only what kind of address it is.
  expect(report()).toContain('server: http, home network, another port');
  expect(report()).not.toMatch(/192\.168|mật khẩu|\ban\b/);
  await tap(STRINGS.en['report.share']);
  await until(() => phone.report === report(), 'the file');

  // Back leads to the form as it was left.
  await act(async () => { expect(back.mock.calls.at(-1)![1]()).toBe(true); });
  await shows(STRINGS.en['login.intro']);
  expect(app.root.findAllByType(TextInput).map((field: any) => field.props.value)).toEqual(['http://192.168.1.77:9000', 'an', 'mật khẩu']);
});
