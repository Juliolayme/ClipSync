// Servers at home (docs/v1/GROUP3.md) in the real app and the real sync
// service, on the stand-in phone. Who gets a proof and who does not is tested
// in HomeServerTest.kt; here the phone says so (jest/phone.js, `home`).
import React from 'react';
import {AccessibilityInfo, Alert, NativeModules, TextInput} from 'react-native';
import notifee from '@notifee/react-native';
import ReactTestRenderer from 'react-test-renderer';

const phone = require('../jest/phone');

let mockClient;
jest.mock('@stomp/stompjs', () => ({
  Client: class {
    constructor(options) { Object.assign(this, options, {connected: false}); }
    activate() { mockClient = this; }
    subscribe() {}
    publish() {}
    async deactivate() { this.connected = false; }
  },
}));
jest.mock('../StompSocket', () => ({StompSocket: class { readyState = 1; async flush() {} }}));

const App = require('../App').default;
const startService = require('../StartForegroundService');
const {STRINGS} = require('../Strings');

const {act} = ReactTestRenderer;
const {HomeServer, NativeBridgeModule} = NativeModules;
const OLD = 'http://192.168.1.10:8080';
const NEW = 'http://192.168.1.23:8080';
const FAST = 100; // one second passes in 10 ms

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

let app;
let requests;
let at; // where a server answers

const answer = (status, body) => ({ok: status < 400, status, text: async () => body, json: async () => JSON.parse(body)});
const ANSWERS = {
  '/server-mode': '{"mode":"P2S"}', '/max-size': '{"maxsize":1000000}', '/csrf-token': '{"token":"abc"}', '/validate-session': 'OK',
  '/sign-in-parameters': '{"v":1}',
  '/login': '<html><body><form><input name="_csrf" value="abc"/></form></body></html>',
};

beforeEach(() => {
  phone.storage.clear();
  phone.secrets = {};
  phone.keyLost = false;
  phone.runId = null;
  phone.home = {state: 'free', networks: '192.168.1.7/24', found: null, nearby: []};
  phone.language = {override: 'system', language: 'en'};
  phone.write('accountNotes', '{"an":{"v":1},"lan":{"v":1}}'); // Signed in here before, so nothing is asked.
  jest.clearAllMocks();
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  AccessibilityInfo.getRecommendedTimeoutMillis.mockImplementation(async ms => ms * 20);
  requests = [];
  at = new Set([OLD]);
  app = null;
  mockClient = null;
  global.fetch = jest.fn(async (url, init = {}) => {
    const base = /^https?:\/\/[^/]+/.exec(url)[0];
    if (!base.includes('githubusercontent')) requests.push(`${init.method || 'GET'} ${url}`);
    if (!at.has(base)) throw new TypeError('Network request failed');
    const body = ANSWERS[url.slice(base.length).split('?')[0]];
    return answer(body ? 200 : 404, body ?? '');
  });
});

afterEach(async () => {
  phone.write('wsIsRunning', 'false');
  if (app) await act(async () => app.unmount());
});

const until = async (condition, what) => {
  for (let i = 0; i < 300; i++) {
    const value = condition();
    if (value) return value;
    await act(async () => { await new Promise(resolve => realTimeout(resolve, 10)); });
  }
  throw new Error(`Never happened: ${what}. Status: ${phone.read('wsStatusMessage')}`);
};
const pass = seconds => act(async () => { await new Promise(resolve => realTimeout(resolve, seconds * 1000 / FAST)); });
const texts = () => app.root.findAll(node => typeof node.type === 'string')
  .flatMap(node => node.children.filter(child => typeof child === 'string'));
const shows = text => until(() => texts().includes(text), text);
const start = () => act(async () => { app = ReactTestRenderer.create(<App />); });
const field = index => app.root.findAllByType(TextInput)[index].props;

describe('the sign-in screen', () => {
  const nearby = [
    {name: 'Máy của Lan', url: NEW, known: true},
    {name: 'Lan (you used it before)', url: 'http://192.168.1.66:8080', known: false},
    {name: '', url: 'https://192.168.1.8:8443', known: false},
  ];

  test('offers what is there and fills in only what is pressed', async () => {
    phone.home.nearby = nearby;
    await start();
    await shows(STRINGS.en['login.found']);
    expect(texts()).toEqual(expect.arrayContaining(
      ['Máy của Lan', '192.168.1.23:8080 · you used it before', 'Lan (you used it before)', '192.168.1.66:8080', 'A server', 'https://192.168.1.8:8443', STRINGS.en['login.foundAdvice']]));
    expect(field(0).value).toBe('');
    expect(requests).toEqual([]);
    const offer = app.root.findAll(node => node.props.accessibilityLabel === 'Use Máy của Lan at 192.168.1.23:8080' && node.props.onPress)[0];
    await act(async () => offer.props.onPress());
    expect(field(0).value).toBe(NEW);
    expect(texts()).toEqual(expect.arrayContaining(['Máy của Lan', '192.168.1.23:8080 · you used it before · already filled in', 'https://192.168.1.8:8443']));
    expect(app.root.findAll(node => node.props.accessibilityLabel === 'Use Máy của Lan at 192.168.1.23:8080')).toHaveLength(0);
  });

  // Trial 3.12.0: the address was there from before, so the server was left out, and finding seemed not to work.
  test('shows the server whose address is there already, with nothing to press', async () => {
    phone.write('server_url', NEW);
    phone.home.nearby = nearby.slice(0, 1);
    await start();
    await shows(STRINGS.en['login.found']);
    expect(field(0).value).toBe(NEW);
    expect(texts()).toEqual(expect.arrayContaining(['Máy của Lan', '192.168.1.23:8080 · you used it before · already filled in']));
    expect(app.root.findAll(node => /^Use /.test(node.props.accessibilityLabel ?? ''))).toHaveLength(0);
  });

  test('stays as it is without any, looks five times and then rests', async () => {
    await start();
    await shows(STRINGS.en['login.intro']);
    await pass(300);
    expect(HomeServer.nearby).toHaveBeenCalledTimes(5);
    expect(texts()).not.toContain(STRINGS.en['login.found']);
  });

  test('a problem while looking is nobody’s problem', async () => {
    HomeServer.nearby.mockRejectedValueOnce(new Error('EPERM'));
    await start();
    await shows(STRINGS.en['login.intro']);
    await pass(5);
    expect(app.toJSON()).toBeTruthy();
  });

  test('signing in forgets the server before', async () => {
    phone.home.state = 'stranger';
    await start();
    await shows(STRINGS.en['login.intro']);
    for (const [index, value] of ['192.168.1.10:8080', 'an', 'mật khẩu'].entries()) {
      await act(async () => field(index).onChangeText(value));
    }
    await act(async () => { field(2).onSubmitEditing(); });
    await shows(STRINGS.en['sync.start']);
    expect(HomeServer.forget).toHaveBeenCalledTimes(1);
    expect(HomeServer.forget.mock.invocationCallOrder[0]).toBeLessThan(NativeBridgeModule.clearCookies.mock.invocationCallOrder[0]);
  });

  test('another server at the address used before is asked about first', async () => {
    phone.home.at = {[OLD]: 'stranger'};
    await start();
    await shows(STRINGS.en['login.intro']);
    for (const [index, value] of ['192.168.1.10:8080', 'an', 'mật khẩu'].entries()) {
      await act(async () => field(index).onChangeText(value));
    }
    const press = async label => {
      await until(() => Alert.alert.mock.calls.length, 'the question');
      const [title, , buttons] = Alert.alert.mock.calls.pop();
      expect(title).toBe(STRINGS.en['login.strangerTitle']);
      await act(async () => buttons.find(({text}) => text === label).onPress());
    };
    await act(async () => { field(2).onSubmitEditing(); });
    await press(STRINGS.en['common.cancel']);
    await pass(5);
    expect(requests).toEqual([]);
    expect(HomeServer.forget).not.toHaveBeenCalled();
    await act(async () => { field(2).onSubmitEditing(); });
    phone.home.at = {[OLD]: 'unreachable'}; // It could show its sign-in page a moment later.
    phone.probes = {[OLD]: 'refused'};
    await press(STRINGS.en['common.cancel']);
    await act(async () => { field(2).onSubmitEditing(); });
    await shows(STRINGS.en['login.error.refused']);
    expect(requests).toEqual([]);
    phone.home.at = {[OLD]: 'stranger'};
    await act(async () => { field(2).onSubmitEditing(); });
    await press(STRINGS.en['login.strangerAction']);
    await shows(STRINGS.en['sync.start']);
  });

  const signedOutWithRememberedPassword = async () => {
    phone.write('server_url', OLD);
    phone.write('username', 'an');
    phone.write('cipher_enabled', 'false');
    phone.write('save_password', 'true');
    phone.secrets = {password: 'hash of the password'};
    ANSWERS['/validate-session'] = 'no';
    try {
      await start();
      await until(() => app.root.findAllByType(TextInput).length && field(2).placeholder === STRINGS.en['login.remembered'], 'the form');
    } finally {
      ANSWERS['/validate-session'] = 'OK';
    }
    requests = [];
  };

  test('a remembered password goes to nobody who did not prove to be the server', async () => {
    await signedOutWithRememberedPassword();
    for (const [state, reason] of [['stranger', 'stranger'], ['unreachable', 'refused']]) {
      phone.home.at = {[OLD]: state};
      phone.probes = {[OLD]: 'refused'};
      await act(async () => { field(2).onSubmitEditing(); });
      await shows(STRINGS.en[`login.error.${reason}`]);
    }
    expect(requests).toEqual([]);
    expect(HomeServer.forget).not.toHaveBeenCalled();
    expect(Alert.alert).not.toHaveBeenCalled();
    // Only a password that is typed now can go to a server that was set up anew.
    phone.home.at = {[OLD]: 'stranger'};
    await act(async () => field(2).onChangeText('mật khẩu'));
    await act(async () => { field(2).onSubmitEditing(); });
    await until(() => Alert.alert.mock.calls.length, 'the question');
    expect(Alert.alert.mock.calls[0][0]).toBe(STRINGS.en['login.strangerTitle']);
    expect(requests).toEqual([]);
  });

  test('the server that proved itself has to go on doing so while signing in', async () => {
    await signedOutWithRememberedPassword();
    phone.home.at = {[OLD]: 'proven'};
    await act(async () => { field(2).onSubmitEditing(); });
    await shows(STRINGS.en['sync.start']);
    expect(NativeBridgeModule.clearCookies).toHaveBeenCalled();
    expect(HomeServer.forget).not.toHaveBeenCalled(); // The guard in HomeServer.kt goes by what is kept.
  });
});

describe('the sync service', () => {
  let running;
  const service = async () => {
    notifee.registerForegroundService.mockImplementation(run => {
      notifee.displayNotification.mockImplementationOnce(async () => { running = run({}); });
    });
    await startService();
  };
  beforeEach(() => {
    phone.write('server_url', OLD);
    phone.write('username', 'an');
    phone.write('cipher_enabled', 'false');
    phone.secrets = {csrf_token: 'abc'};
  });
  afterEach(async () => {
    phone.write('wsIsRunning', 'false');
    await running;
  });

  test('keeps the server in mind once it has taken the sign-in', async () => {
    await service();
    await until(() => mockClient, 'the connection');
    await until(() => HomeServer.learn.mock.calls.length, 'the question who it is');
    expect(HomeServer.findAgain).not.toHaveBeenCalled();
  });

  test('sends nothing before the proof, finds the server again and connects there', async () => {
    phone.home.state = 'stranger';
    at = new Set([OLD, NEW]);
    await service();
    await until(() => phone.read('wsStatusMessage')?.startsWith('❌ Network request failed'), 'the first try');
    await until(() => /Another device answers/.test(phone.read('wsStatusMessage')), 'the stranger');
    expect(requests).toEqual([]);
    expect(mockClient).toBeNull();

    phone.home.found = NEW;
    await until(() => mockClient, 'the connection');
    expect(HomeServer.moveTo).toHaveBeenCalledWith(NEW);
    expect(mockClient.brokerURL).toBe('ws://192.168.1.23:8080/clipsocket');
    expect(phone.read('websocket_url')).toBe('ws://192.168.1.23:8080/clipsocket');
    expect(requests.every(request => request.startsWith(`GET ${NEW}/`))).toBe(true);
  });

  test('a server that moves while it is connected gets a new connection, and the person hears of it', async () => {
    phone.write('sync_requested', 'true');
    notifee.registerForegroundService.mockImplementation(run => {
      notifee.displayNotification.mockImplementationOnce(async () => { running = run({}); });
    });
    await start();
    const first = await until(() => mockClient, 'the connection');
    expect(first.brokerURL).toBe('ws://192.168.1.10:8080/clipsocket');
    phone.home.state = 'unreachable';
    phone.home.found = NEW;
    at = new Set([NEW]);
    requests = [];
    mockClient = null;
    first.beforeConnect(); // What it does after the connection broke.
    await until(() => mockClient, 'the new connection');
    expect(mockClient.brokerURL).toBe('ws://192.168.1.23:8080/clipsocket');
    await shows('Your server was found again. Its new address is 192.168.1.23:8080.');
    expect(phone.read('server_moved')).toBe('false');
    expect(requests.filter(request => request.includes(OLD))).toEqual([]);
  });

  test('signing out right after a move speaks of the new address', async () => {
    await start();
    await shows(STRINGS.en['sync.start']);
    phone.write('server_url', NEW); // The service has just found it, and the screen has not heard of that.
    at = new Set([OLD, NEW]);
    requests = [];
    await act(async () => app.root.find(node => node.props.accessibilityRole === 'tab' && node.props.onPress
      && node.findAll(child => child.props.children === STRINGS.en['tab.settings']).length > 0).props.onPress());
    const button = await until(() => app.root.findAll(node => node.props.label === STRINGS.en['signOut.action'] && node.props.onPress)[0], 'the button');
    await act(async () => button.props.onPress());
    await until(() => Alert.alert.mock.calls.length, 'the question');
    await act(async () => Alert.alert.mock.calls.pop()[2].find(({text}) => text === STRINGS.en['signOut.action']).onPress());
    await shows(STRINGS.en['login.intro']);
    expect(requests).toContain(`POST ${NEW}/logout`);
    expect(requests.filter(request => request.includes(OLD))).toEqual([]);
    expect(field(0).value).toBe(NEW);
  });
});
