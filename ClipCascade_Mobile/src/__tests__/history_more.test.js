// The filter, undo, hidden content and the fault report as a person sees them: the real app on
// the stand-in phone. The rules for what may be sensitive have tests of their own.
jest.mock('../SensitiveRules', () => ({findSensitive: text => (/OTP/.test(text) ? 'otp' : null)}));
import React from 'react';
import {AccessibilityInfo, Alert, AppState, BackHandler, NativeModules} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

const {act} = ReactTestRenderer;
const phone = require('../jest/phone');
const App = require('../App').default;
const {STRINGS, translate} = require('../Strings');
const {clearHistory, finishDeleted, recordHistory} = require('../ClipboardHistory');
const {clearSnippets, keepDraft} = require('../Snippets');
const {forgetHeldBack, holdBack} = require('../HeldBack');
const {saveDocuments} = require('@react-native-documents/picker');

const en = STRINGS.en;
const LINK = 'https://example.com/a?id=5';
const CODE = 'OTP 482913';
let app;

const texts = () => app.root.findAll(node => typeof node.type === 'string')
  .flatMap(node => node.children.filter(child => typeof child === 'string'));
const wait = (time = 20) => act(async () => { await new Promise(resolve => setTimeout(resolve, time)); });
const until = async (condition, what) => {
  for (let i = 0; i < 100; i++) {
    if (condition()) return;
    await wait();
  }
  throw new Error(`Never happened: ${what}. On screen: ${texts().join(' | ')}`);
};
const shows = text => until(() => texts().includes(text), text);
const gone = text => until(() => !texts().includes(text), `${text} to go`);
const buttons = label => app.root.findAll(node =>
  typeof node.type !== 'string' && typeof node.props.onPress === 'function' && (node.props.label ?? node.props.accessibilityLabel) === label, {deep: false});
const press = async (label, index = 0) => { await act(async () => { buttons(label)[index].props.onPress(); }); };
// A tap on the text of an item.
const tap = async text => {
  let node = app.root.findAll(one => typeof one.type === 'string' && one.children.includes(text))[0];
  while (typeof node.props.onPress !== 'function') node = node.parent;
  await act(async () => { node.props.onPress(); });
};
const type = async (label, value) => {
  await act(async () => {
    app.root.findAll(node => node.props.accessibilityLabel === label && typeof node.props.onChangeText === 'function')[0].props.onChangeText(value);
  });
};
const answer = async label => {
  const [, , choices] = Alert.alert.mock.calls.at(-1);
  await act(async () => { choices.find(({text}) => text === label).onPress?.(); });
};
const back = async () => {
  let handled;
  await act(async () => { handled = BackHandler.addEventListener.mock.calls.at(-1)[1](); });
  return handled;
};
const tab = async name => {
  await act(async () => {
    app.root.findAll(node => node.props.accessibilityRole === 'tab' && node.props.onPress && !node.props.accessibilityLabel)
      .find(node => node.findAll(one => one.children?.includes?.(en[`tab.${name}`])).length).props.onPress();
  });
};
const history = () => JSON.parse(phone.history.index).entries.map(({text}) => text);

const openApp = async () => {
  const beat = setInterval(() => { if (phone.read('echo') === 'ping') phone.write('echo', 'pong'); }, 10);
  await act(async () => { app = ReactTestRenderer.create(<App />); });
  await shows(en['sync.stop']);
  clearInterval(beat);
};

beforeEach(async () => {
  phone.storage.clear();
  phone.language = {override: 'system', language: 'en'};
  phone.secrets = {csrf_token: 'abc', hashed_password: 'key'};
  phone.pause = {end: 0, kept: 0, lost: 0};
  phone.snippetsBroken = null;
  phone.clipboard = [];
  await clearHistory();
  await finishDeleted();
  forgetHeldBack();
  await clearSnippets();
  keepDraft(null);
  jest.clearAllMocks();
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  jest.spyOn(AccessibilityInfo, 'getRecommendedTimeoutMillis').mockImplementation(async () => 5000);
  jest.spyOn(BackHandler, 'addEventListener').mockImplementation(() => ({remove() {}}));
  global.fetch = jest.fn(async () => { throw new TypeError('Network request failed'); });
  phone.write('server_url', 'http://192.168.1.10:8080');
  phone.write('username', 'an');
  phone.write('wsIsRunning', 'true');
  phone.write('wsConnected', 'true');
  phone.runId = 'run';
  await openApp();
});
afterEach(async () => {
  forgetHeldBack();
  await act(async () => { await clearHistory(); await finishDeleted(); });
  await act(async () => app.unmount());
  phone.runId = null;
});

const openHistory = async (...items) => {
  for (const item of items) await recordHistory({type: 'text', source: 'remote', ...item});
  await tab('history');
};
const radio = async (label, index = 0) => {
  const found = app.root.findAll(node => node.props.accessibilityRole === 'radio' && node.props.accessibilityLabel === label && node.props.onPress, {deep: false});
  await act(async () => { found[index].props.onPress(); });
};
// All that Android gets to draw or to read out.
const everything = () => app.root.findAll(node => typeof node.type === 'string')
  .flatMap(node => [...node.children, ...Object.values(node.props)]).filter(value => typeof value === 'string').join('|');
const spoken = () => AccessibilityInfo.announceForAccessibility.mock.calls.map(([text]) => text);
const states = () => AppState.addEventListener.mock.calls.filter(([event]) => event === 'change').map(([, listener]) => listener);

test('the filter works with the search, and an empty result leads back', async () => {
  await openHistory({content: 'note'}, {content: LINK}, {type: 'image', content: 'AAAA'});
  await radio(en['filter.link']);
  await gone('note');
  expect(texts()).toContain(LINK);
  await radio(en['filter.image']);
  await shows(translate('en', 'history.imageSize', {width: 1, height: 1}));
  expect(texts()).not.toContain(LINK);
  await type(en['history.search'], 'note');
  await shows(translate('en', 'filter.on', {filter: en['filter.image']}));
  await press(en['filter.off']);
  await shows('note');
  expect(texts()).not.toContain(LINK);
  await press(en['history.clearSearch']);
  await radio(en['filter.pinned']);
  await shows(translate('en', 'filter.on', {filter: en['filter.pinned']}));
  // Another tab does not end it.
  await tab('home');
  await tab('history');
  await shows(translate('en', 'filter.on', {filter: en['filter.pinned']}));
});

test('deleting asks nothing, also for a pinned item, and can be taken back', async () => {
  await openHistory({content: 'older'}, {content: 'newer'});
  await shows('older');
  await press(en['history.pin'], 1);
  await until(() => buttons(en['history.unpin']).length, 'the pin');
  await press(en['history.more'], 0);
  await press(en['history.delete']);
  await gone('older');
  expect(Alert.alert).not.toHaveBeenCalled();
  await shows(en['history.deleted']);
  expect(spoken()).toEqual([en['history.deletedSpoken']]);
  await press(en['history.undo']);
  await shows('older');
  await gone(en['history.undo']);
  expect(spoken().at(-1)).toBe(en['history.restored']);
  expect(buttons(en['history.unpin'])).toHaveLength(1);
  // What was said before does not lie over the line.
  await tap('newer');
  await shows(en['history.copiedAndSent']);
  await press(en['history.more'], 1);
  await until(() => buttons(en['history.delete']).length, 'the choices');
  await press(en['history.delete']);
  await gone(en['history.copiedAndSent']);
  await shows(en['history.undo']);
});

test('hidden content is neither shown nor said until the person asks, and hidden again afterwards', async () => {
  await openHistory({content: CODE});
  await shows(en['sensitive.kind.otp']);
  expect(everything()).not.toContain('482913');
  expect(texts().some(text => text.endsWith('Deleted in 10 minutes'))).toBe(true);
  // The dots are not read out.
  const dots = app.root.findAll(node => typeof node.type === 'string' && node.children.includes('••••••••'))[0];
  expect(dots.props.importantForAccessibility).toBe('no');
  await press(en['history.more']);
  for (const key of ['history.toSnippet', 'history.cleanLink']) expect(buttons(en[key])).toHaveLength(0);
  await type(en['history.search'], '4829');
  await shows(en['history.noMatchTitle']);
  await press(en['history.clearSearch']);

  await press(en['sensitive.show']);
  await shows(CODE);
  const {setScreenPrivate} = NativeModules.AppTools;
  expect(setScreenPrivate).toHaveBeenLastCalledWith(true);
  expect(buttons(en['history.toSnippet'])).toHaveLength(1);
  expect(spoken().join()).not.toContain('482913');
  // Away and back. The protection of the picture for the recent apps stays until the dots are drawn.
  const listeners = states();
  const was = AppState.currentState;
  AppState.currentState = 'background';
  await act(async () => listeners.forEach(listener => listener('background')));
  expect(everything()).not.toContain('482913');
  expect(setScreenPrivate).toHaveBeenLastCalledWith(true);
  AppState.currentState = was;
  await act(async () => states().forEach(listener => listener('active')));
  await until(() => setScreenPrivate.mock.calls.at(-1)[0] === false, 'the protection to end');

  // Copied as always, with the hint for Android.
  await tap(en['sensitive.kind.otp']);
  await shows(en['history.copiedAndSent']);
  expect(NativeModules.NativeBridgeModule.copySensitiveTextToClipboard).toHaveBeenCalledWith(CODE);
  // Marked by mistake: like any other from now on, also when it is copied again.
  await press(en['sensitive.release']);
  await shows(CODE);
  await act(async () => { await recordHistory({type: 'text', content: CODE, source: 'local'}); });
  expect(texts()).toContain(CODE);
  expect(buttons(en['sensitive.show'])).toHaveLength(0);
});

test('the setting: nothing is kept, or it is like other content', async () => {
  await openHistory({content: CODE});
  await tab('settings');
  await shows(en['sensitive.title']);
  await radio(en['sensitive.mode.skip']);
  await until(() => phone.read('sensitive_content') === 'skip', 'the setting to be saved');
  expect(await recordHistory({type: 'text', content: 'OTP 1111', source: 'remote'})).toBe(false);
  expect(history()).toEqual([CODE]);
  await tab('history');
  await shows(en['sensitive.kind.otp']); // What was there stays hidden.
  NativeModules.AppTools.sendClipboard.mockResolvedValueOnce('maybeSensitive');
  await tap(en['sensitive.kind.otp']);
  await shows(en['sensitive.copiedOnly']);
  await tab('settings');
  await radio(en['sensitive.mode.normal']);
  await until(() => phone.read('sensitive_content') === 'normal', 'the setting to be saved');
  await tab('history');
  await shows(CODE);
  expect(await recordHistory({type: 'text', content: 'OTP 1111', source: 'remote'})).toBe(true);
  await shows('OTP 1111');
});

test('a copy that stayed here is said once, with the way to send it all the same', async () => {
  phone.write('sensitive_content', 'skip');
  await act(async () => { expect(await holdBack(CODE)).toBe(true); });
  await shows(en['sensitive.notSentText']);
  expect(everything()).not.toContain('482913');
  NativeModules.AppTools.sendClipboard.mockResolvedValueOnce('maybeSensitive');
  await press(en['sensitive.sendAnyway']);
  await until(() => Alert.alert.mock.calls.length, 'the question');
  expect(Alert.alert.mock.calls[0][1]).toBe(en['sensitive.askText']);
  await answer(en['send.sensitiveConfirm']);
  expect(NativeModules.AppTools.sendClipboard).toHaveBeenLastCalledWith(true, 'clipboard');
  await shows(en['send.result.sent']);
  await press(en['common.close']);
  await gone(en['sensitive.notSentText']);
});

test('the fault report is on the screen before it leaves the app, and names nobody', async () => {
  phone.log = ['01-01 09:04:12.123  4321  4330 W ReactNativeJS: Could not change the notification', 'something of another app: OTP 482913'];
  await tab('settings');
  await press(en['report.open']);
  const report = () => texts().find(text => text.startsWith('== '));
  await until(report, 'the report');
  expect(report()).toContain('W ReactNativeJS: Could not change the notification');
  expect(report()).toContain('server: http, home network, usual port');
  expect(report()).not.toMatch(/192\.168|482913|\ban\b/);
  await press(en['report.share']);
  await until(() => NativeModules.FaultReport.share.mock.calls.length, 'the share sheet');
  expect(phone.report).toBe(report());
  await press(en['report.save']);
  await shows(en['report.saved']);
  expect(saveDocuments).toHaveBeenCalledWith({
    sourceUris: ['content://com.clipcascade.fileprovider/my_cache/report/ClipCascade-report.txt'], mimeType: 'text/plain', fileName: 'ClipCascade-report.txt',
  });
  // Changing one's mind is no error.
  saveDocuments.mockRejectedValueOnce(Object.assign(new Error('cancelled'), {code: 'OPERATION_CANCELED'}));
  await press(en['report.save']);
  await wait();
  expect(texts()).not.toContain(en['report.failed']);
  expect(await back()).toBe(true);
  await shows(en['settings.title']);
});

test('the licences are one tap away under About, and going back leads to the settings', async () => {
  phone.licences = 'ClipCascade 3.15.0, app for Android';
  await tab('settings');
  await press(en['licences.title']);
  await shows('ClipCascade 3.15.0, app for Android');
  expect(await back()).toBe(true);
  await shows(en['settings.title']);
});
