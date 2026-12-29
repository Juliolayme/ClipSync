/**
 * The real app, rendered on the stand-in phone from jest/phone.js.
 *
 * @format
 */

import React from 'react';
import {Alert, TextInput} from 'react-native';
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
  (global as any).fetch = jest.fn(async (url: string, init: any = {}) => {
    const base = /^https?:\/\/[^/]+/.exec(url)![0];
    if (!servers.has(base)) {
      if (!base.includes('githubusercontent')) requests.push(`${init.method || 'GET'} ${url}`);
      throw new TypeError('Network request failed');
    }
    requests.push(`${init.method || 'GET'} ${url}`);
    const path = url.slice(base.length);
    if (path === '/login' && init.method === 'POST') {
      signedIn = true;
      return answer(200, '');
    }
    if (path === '/login') return answer(200, '<html><body><form><input name="_csrf" value="abc"/></form></body></html>');
    if (path === '/validate-session') return answer(200, signedIn ? 'OK' : 'no');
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
  expect(phone.secrets).toEqual({password: '', hashed_password: '', csrf_token: ''});
  expect(app.root.findAllByType(TextInput)[1].props.value).toBe('an');
});

test('a server at home is used without questions', async () => {
  servers.add('http://192.168.1.10:8080');
  await signInTo('192.168.1.10:8080');
  await shows(STRINGS.en['sync.start']);
  expect(asked()).toBe(0);
  expect(requests.every(request => request.includes(' http://192.168.1.10:8080/'))).toBe(true);
});

test('a public address with a port is tried over https first, and http waits for a yes', async () => {
  servers.add('http://clip.example.com:8080');
  phone.probes['https://clip.example.com:8080'] = 'tlsNotSupported';
  await signInTo('clip.example.com:8080');
  await until(() => asked() === 1, 'the question');
  expect(requests).toEqual(['GET https://clip.example.com:8080/login']);
  await press(STRINGS.en['common.cancel']);
  await shows(STRINGS.en['login.error.notSecure']);
  expect(requests).toHaveLength(1);
  expect(app.root.findAllByType(TextInput)[0].props.value).toBe('clip.example.com:8080');

  await act(async () => { app.root.findAllByType(TextInput)[2].props.onSubmitEditing(); });
  await until(() => asked() === 2, 'the question again');
  await press(PLAIN_YES);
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
  await shows(STRINGS.en['sync.start']);

  // The session has ended; the same address is used again.
  await act(async () => app.unmount());
  signedIn = false;
  await signInTo('http://203.0.113.5:8080');
  await shows(STRINGS.en['sync.start']);
  expect(asked()).toBe(1);
});
