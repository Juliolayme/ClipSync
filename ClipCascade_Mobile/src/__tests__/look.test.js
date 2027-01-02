// The switch for fewer effects, and what it does to movement. Glass itself is native, see look/Look.kt and PaceTest.kt.
import React from 'react';
import {Animated, DeviceEventEmitter, NativeModules} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

const {act} = ReactTestRenderer;
const phone = require('../jest/phone');
const App = require('../App').default;
const {STRINGS} = require('../Strings');
const en = STRINGS.en;

let app;
const texts = () => app.root.findAll(node => typeof node.type === 'string')
  .flatMap(node => node.children.filter(child => typeof child === 'string'));
const shows = async text => {
  for (let i = 0; i < 100 && !texts().includes(text); i++) await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
  expect(texts()).toContain(text);
};
const tab = async name => {
  await act(async () => {
    app.root.find(node => node.props.accessibilityRole === 'tab' && typeof node.props.onPress === 'function'
      && node.findAll(child => child.props.children === en[`tab.${name}`]).length > 0).props.onPress();
  });
};
const effects = state => act(async () => { DeviceEventEmitter.emit('LOOK_EFFECTS', JSON.stringify(state)); });
const row = () => app.root.findAll(node => node.props.accessibilityRole === 'switch' && node.props.accessibilityLabel === en['settings.fewerEffects']
  && typeof node.props.onPress === 'function')[0];

beforeEach(async () => {
  phone.storage.clear();
  phone.language = {override: 'system', language: 'en'};
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
  jest.clearAllMocks();
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  global.fetch = jest.fn(async () => { throw new TypeError('Network request failed'); });
  phone.write('server_url', 'http://192.168.1.10:8080');
  phone.write('username', 'an');
  await act(async () => { app = ReactTestRenderer.create(<App />); });
  await shows(en['tab.settings']);
});

afterEach(async () => {
  await effects({less: false, byItself: false});
  await act(async () => app.unmount());
});

test('fewer effects is a switch in the settings, and nothing moves while it is on', async () => {
  await tab('settings');
  await shows(en['settings.fewerEffects']);
  expect(texts()).toContain(en['settings.fewerEffectsHelp']);
  expect(row().props.accessibilityState.checked).toBe(false);
  await act(async () => { row().props.onPress(); });
  expect(NativeModules.AppLook.setFewerEffects).toHaveBeenCalledWith(true);
  expect(row().props.accessibilityState.checked).toBe(true);

  const moves = jest.spyOn(Animated, 'timing');
  const moved = () => moves.mock.calls.some(([, {duration}]) => duration > 0);
  await tab('home');
  await tab('settings');
  expect(moved()).toBe(false);
  await act(async () => { row().props.onPress(); });
  moves.mockClear();
  await tab('home');
  expect(moved()).toBe(true);
  moves.mockRestore();
});

test('a phone that turned it on by itself says so, and the person can still turn it off', async () => {
  await effects({less: true, byItself: true});
  await tab('settings');
  await shows(en['settings.fewerEffectsSlow']);
  expect(row().props.accessibilityState.checked).toBe(true);
  await act(async () => { row().props.onPress(); });
  expect(NativeModules.AppLook.setFewerEffects).toHaveBeenCalledWith(false);
  expect(texts()).toContain(en['settings.fewerEffectsHelp']);
});
