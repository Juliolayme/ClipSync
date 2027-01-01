// The history, cleaning a link, the snippets and the pause as a person sees
// them: the real app on the stand-in phone, with a sync service that runs.
import React from 'react';
import {AccessibilityInfo, Alert, AppState, BackHandler, NativeModules} from 'react-native';
import ReactTestRenderer from 'react-test-renderer';

const {act} = ReactTestRenderer;
const {fillSnippet} = require('../SnippetRules');
const phone = require('../jest/phone');
const App = require('../App').default;
const {STRINGS, translate} = require('../Strings');
const {clearHistory, finishDeleted, recordHistory} = require('../ClipboardHistory');
const {clearSnippets, keepDraft, saveSnippet} = require('../Snippets');
const {countArrival} = require('../Pause');

const en = STRINGS.en;
const LINK = 'https://example.com/a?id=5&utm_source=x&fbclid=abc#top';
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
const saved = () => JSON.parse(phone.snippets).snippets.map(({title, text}) => [title, text]);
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
  await act(async () => app.unmount());
  phone.runId = null;
});

const openHistory = async (...items) => {
  for (const item of items) await recordHistory({type: 'text', source: 'remote', ...item});
  await tab('history');
};

test('a link is shown before and after, and the clean one becomes an item of its own', async () => {
  await openHistory({content: 'not a link'}, {content: LINK});
  await press(en['history.more'], 0);
  await press(en['history.cleanLink']);
  await shows(en['clean.title']);
  for (const text of [LINK, 'utm_source=x', 'fbclid=abc', 'https://example.com/a?id=5#top']) expect(texts()).toContain(text);
  expect(phone.clipboard).toEqual([]);
  await press(en['clean.copy']);
  expect(phone.clipboard).toEqual(['https://example.com/a?id=5#top']);
  await shows(en['history.copiedAndSent']);
  expect(NativeModules.AppTools.sendClipboard).toHaveBeenCalledWith(true, 'history');
  await until(() => history().length === 3, 'the new item');
  expect(history()).toEqual(['https://example.com/a?id=5#top', LINK, 'not a link']);
  // Now there is nothing left to remove.
  await press(en['history.more'], 0);
  await press(en['history.cleanLink']);
  await shows(en['clean.nothing']);
  expect(buttons(en['clean.copy'])).toHaveLength(0);
  expect(await back()).toBe(true);
  await gone(en['clean.nothing']);
});

test('the sheet of an item keeps the page behind it out of reach and goes with Back', async () => {
  await openHistory({content: 'one'}, {content: 'two'});
  const reach = () => app.root.findAll(node => node.type === 'ClipGlassHost')[0].props.importantForAccessibility;
  expect(reach()).toBe('auto');
  await press(en['history.more'], 1);
  expect(buttons(en['history.copy'])).toHaveLength(1);
  expect(reach()).toBe('no-hide-descendants');
  expect(await back()).toBe(true);
  await until(() => buttons(en['history.copy']).length === 0, 'the sheet to go');
  expect(reach()).toBe('auto');
  expect(texts()).toContain(en['history.title']); // Back took the sheet away and not the page.
  await press(en['history.more'], 1);
  await press(en['history.copy']);
  expect(phone.clipboard).toEqual(['one']);
  await until(() => buttons(en['history.copy']).length === 0, 'the sheet to go');
});

test('cleaning is offered for a web address only, and a signed one stays whole', async () => {
  await openHistory({content: `see ${LINK}`}, {content: 'https://a.b/?token=1&utm_source=x'});
  await press(en['history.more'], 1);
  expect(buttons(en['history.toSnippet'])).toHaveLength(1);
  expect(buttons(en['history.cleanLink'])).toHaveLength(0);
  await press(en['history.more'], 0);
  await press(en['history.cleanLink']);
  await shows(en['clean.signed']);
});

test('a long text of the history becomes a snippet as a whole', async () => {
  const long = 'dài '.repeat(1000).trim();
  await openHistory({content: long}, {content: 'x'.repeat(10001)});
  await press(en['history.more'], 0);
  await press(en['history.toSnippet']);
  await shows(translate('en', 'history.tooLongForSnippet', {max: 10000}));
  await press(en['history.more'], 1);
  await press(en['history.toSnippet']);
  await shows(en['snippets.newTitle']);
  await type(en['snippets.fieldTitle'], ' Đoạn dài ');
  await press(en['snippets.save']);
  await shows(en['snippets.saved']);
  expect(saved()).toEqual([['Đoạn dài', long]]);
});

test('braces of a program come out of a snippet as they were copied', async () => {
  const code = 'a = {{ name }}; b = {{{1}}}';
  await openHistory({content: code});
  await press(en['history.more']);
  await press(en['history.toSnippet']);
  await press(en['snippets.save']);
  await shows(en['snippets.saved']);
  expect(fillSnippet(saved()[0][1], {}, new Date())).toBe(code);
});

test('write, copy, move, change and delete snippets', async () => {
  await tab('history');
  await press(en['history.partSnippets']);
  await shows(en['snippets.emptyTitle']);
  for (const [title, text] of [['Địa chỉ', 'Số 5 Đường Láng'], ['', 'Cảm ơn bạn']]) {
    await press(en['snippets.add']);
    expect(buttons(en['snippets.save'])[0].props.disabled).toBe(true);
    await type(en['snippets.fieldTitle'], title);
    await type(en['snippets.fieldText'], text);
    await press(en['snippets.save']);
    await shows(text);
  }
  expect(saved()).toEqual([['', 'Cảm ơn bạn'], ['Địa chỉ', 'Số 5 Đường Láng']]);

  await tap('Cảm ơn bạn');
  expect(phone.clipboard).toEqual(['Cảm ơn bạn']);
  await shows(en['history.copiedAndSent']);
  await until(() => history().join() === 'Cảm ơn bạn', 'the copied text in the history');

  await press(en['history.more'], 1);
  expect(buttons(en['snippets.down'])).toHaveLength(0);
  await press(en['snippets.up']);
  await until(() => saved()[0][0] === 'Địa chỉ', 'the new order');
  await type(en['history.search'], 'cam on');
  await gone('Số 5 Đường Láng');
  await press(en['history.clearSearch']);
  await shows('Số 5 Đường Láng');

  await press(en['snippets.edit']);
  await type(en['snippets.fieldText'], 'Số 7 Đường Láng');
  await press(en['snippets.save']);
  await shows('Số 7 Đường Láng');
  await press(en['history.more'], 0);
  await press(en['snippets.delete']);
  expect(saved()).toHaveLength(2);
  await answer(en['snippets.delete']);
  await until(() => saved().length === 1, 'one to be deleted');

  // Clearing the history leaves the snippets alone.
  await press(en['history.partHistory']);
  await press(en['history.clear']);
  await answer(en['history.clear']);
  await shows(en['history.emptyTitle']);
  expect(saved()).toEqual([['', 'Cảm ơn bạn']]);

  await recordHistory({type: 'text', source: 'remote', content: 'kept'});
  await press(en['history.partSnippets']);
  await press(en['snippets.clear']);
  expect(Alert.alert.mock.calls.at(-1)[0]).toBe(en['snippets.clearTitle']);
  expect(saved()).toHaveLength(1);
  await answer(en['snippets.clear']);
  await shows(en['snippets.emptyTitle']);
  expect(buttons(en['snippets.clear'])).toHaveLength(0);
  expect(phone.snippets ? saved() : []).toEqual([]);
  expect(history()).toEqual(['kept']);
});

test('what has to be filled in is asked for and shown before it is copied', async () => {
  await saveSnippet({id: 'a', title: 'Hẹn', text: 'Chào {tên khách}, {{x} ngày {ngày}. {tên khách}!'});
  await tab('history');
  await press(en['history.partSnippets']);
  await tap('Hẹn');
  expect(phone.clipboard).toEqual([]);
  await type('tên khách', 'An');
  const now = new Date();
  const day = [now.getDate(), now.getMonth() + 1].map(number => String(number).padStart(2, '0')).join('/');
  const result = `Chào An, {x} ngày ${day}/${now.getFullYear()}. An!`;
  await shows(result);
  await press(en['snippets.copyResult']);
  expect(phone.clipboard).toEqual([result]);
  expect(phone.snippets).not.toContain('An!');
  await tap('Hẹn');
  expect(texts().join()).not.toContain('An!');
  expect(await back()).toBe(true);
  expect(await back()).toBe(true); // to the history
  expect(texts()).toContain(en['history.title']);
});

test('nothing that was written gets lost', async () => {
  await saveSnippet({id: 'a', title: '', text: 'old'});
  await tab('history');
  await press(en['history.partSnippets']);
  await press(en['history.more']);
  await press(en['snippets.edit']);
  await type(en['snippets.fieldText'], 'new');
  // Another tab, and back.
  await tab('home');
  await shows(en['sync.stop']);
  await tab('history');
  await shows(en['snippets.editTitle']);
  const text = () => app.root.findAll(node => node.props.accessibilityLabel === en['snippets.fieldText'])[0].props.value;
  expect(text()).toBe('new');
  // No room on the disk.
  phone.snippetsBroken = 'write';
  await press(en['snippets.save']);
  await shows(en['snippets.saveFailed']);
  expect(text()).toBe('new');
  expect(saved()).toEqual([['', 'old']]);
  phone.snippetsBroken = 'key';
  await press(en['snippets.save']);
  await shows(en['snippets.noKey']);
  // Back asks first.
  await back();
  expect(Alert.alert).toHaveBeenLastCalledWith(en['snippets.leaveTitle'], en['snippets.leaveText'], expect.anything(), expect.anything());
  await answer(en['snippets.stay']);
  expect(text()).toBe('new');
  phone.snippetsBroken = null;
  await press(en['snippets.save']);
  await shows(en['snippets.saved']);
  expect(saved()).toEqual([['', 'new']]);
  await tab('home');
  await tab('history');
  expect(texts()).not.toContain(en['snippets.editTitle']);
});

test('a text that is too long is not cut, but explained', async () => {
  await tab('history');
  await press(en['history.partSnippets']);
  await press(en['snippets.add']);
  await type(en['snippets.fieldText'], 'a'.repeat(10003));
  await shows(translate('en', 'snippets.tooLong', {count: 10003, max: 10000}));
  expect(buttons(en['snippets.save'])[0].props.disabled).toBe(true);
});

test('pause, see what came, resume', async () => {
  await tab('home');
  await press(en['pause.action']);
  await press('15 minutes');
  await shows(en['pause.on']);
  await shows('15 min left, until 14:35.');
  await shows(en['pause.linked']);
  expect(buttons(en['pause.action'])).toHaveLength(0);
  // Sending with a tap stays possible.
  expect(buttons(en['send.action'])[0].props.disabled).toBe(false);

  await act(async () => { await countArrival(true); await countArrival(true); await countArrival(false); });
  await shows('2 items came while paused. They are in the history.');
  await shows('1 item came while paused and was not kept.');
  await recordHistory({type: 'text', content: 'came', source: 'remote', whilePaused: true});
  await press(en['pause.show']);
  await shows('came');
  expect(texts().some(text => text.endsWith(en['history.whilePaused']))).toBe(true);
  await tab('home');
  expect(texts().join()).not.toContain('came while paused');

  phone.pause.end = Date.now() + 30000;
  await shows(en['pause.lastMinute']);
  await press(en['pause.resume']);
  await shows(en['sync.connected']);
  expect(texts()).not.toContain(en['pause.on']);

  await press(en['pause.action']);
  await press(en['pause.open']);
  await shows(en['pause.noEnd']);
  // Stopped meanwhile, it says what will happen on the next start.
  phone.write('wsIsRunning', 'false');
  await shows(en['pause.waitsOpen']);
  await press(en['pause.resume']);
  await gone(en['pause.waitsOpen']);
});

test('a phone that is paused and signed out says first that it is signed out', async () => {
  phone.pause.end = Date.now() + 60000;
  await shows(en['pause.on']);
  phone.write('wsConnected', 'lost');
  phone.write('wsStatusMessage', '❌ JSON Parse error: Unexpected character: <; retrying…');
  await shows(en['sync.signedOut']);
  for (const key of ['pause.on', 'pause.text', 'pause.resume', 'pause.action']) expect(texts()).not.toContain(en[key]);
  expect(texts()).toContain('When you start sync, it stays paused until 14:35.');
  // Signing in does not start sync by itself, so the words name the button.
  expect(en['sync.detail.signInExpired']).toContain(`“${en['sync.start']}”`);
  expect(en['login.error.signedOut']).toContain(`“${en['sync.start']}”`);
  expect(STRINGS.vi['sync.detail.signInExpired']).toContain(`“${STRINGS.vi['sync.start']}”`);
  expect(STRINGS.vi['login.error.signedOut']).toContain(`“${STRINGS.vi['sync.start']}”`);
  expect(en['pause.waitsOpen']).toContain(`“${en['pause.resume']}”`);
});

test('a pause that cannot be saved says how long it holds', async () => {
  const {start} = NativeModules.SyncPause;
  NativeModules.SyncPause.start = async () => { throw new Error('Could not save the pause'); };
  await press(en['pause.action']);
  await press('5 minutes');
  await shows(en['pause.notSaved']);
  NativeModules.SyncPause.start = start;
});

/* The text on a picture */

const picture = content => recordHistory({type: 'image', source: 'remote', content: Buffer.from(content).toString('base64')});
const entries = () => JSON.parse(phone.history.index).entries;
const openPicture = async () => {
  if (!buttons(en['history.readPicture']).length) await press(en['history.more']);
  await press(en['history.readPicture']);
  await shows(en['read.title']);
};
const found = () => app.root.findAll(node => node.props.accessibilityLabel === en['read.found'])[0]?.props.value;
const INVOICE = 'HÓA ĐƠN\nTiền điện tháng 12: 1.250.000';

test('the text on a picture is read when asked, corrected, copied and found again', async () => {
  const {PictureReading} = NativeModules;
  await picture('an invoice');
  await openHistory({content: 'a text'});
  await press(en['history.more'], 0);
  expect(buttons(en['history.readPicture'])).toHaveLength(0);
  await press(en['history.more'], 1);
  expect(PictureReading.read).not.toHaveBeenCalled();

  let answer;
  phone.onPicture = new Promise(resolve => { answer = resolve; });
  await press(en['history.readPicture']);
  await shows(en['read.working']);
  expect(buttons(en['read.copy'])).toHaveLength(0);
  await act(async () => answer({state: 'done', text: INVOICE}));
  await until(() => found() === INVOICE, 'the text');
  await shows(en['read.check']);
  expect(phone.clipboard).toEqual([]);
  await type(en['read.found'], ' ');
  expect(buttons(en['read.copy'])[0].props.disabled).toBe(true);
  await type(en['read.found'], 'HÓA ĐƠN đã sửa');
  await press(en['read.copy']);
  await shows(en['history.copiedAndSent']);
  expect(phone.clipboard).toEqual(['HÓA ĐƠN đã sửa']);
  await until(() => entries().length === 3, 'the copied text in the history');

  // What was read stays with the picture, and a search finds it there.
  expect(entries().find(({type: kind}) => kind === 'image').found).toBe(INVOICE);
  await shows('HÓA ĐƠN Tiền điện tháng 12: 1.250.000');
  await type(en['history.search'], 'tien dien');
  await gone('a text');
  await shows(translate('en', 'history.imageSize', {width: 1, height: 1}));
  await openPicture();
  await until(() => found() === 'HÓA ĐƠN đã sửa', 'the text, this time at once and as it was corrected');
  expect(PictureReading.read).toHaveBeenCalledTimes(1);
});

test('a long text of a picture is kept whole in its own file', async () => {
  const long = Array.from({length: 400}, (_, row) => `Row ${row}`).join('\n');
  phone.onPicture = {state: 'done', text: long};
  await picture('a page');
  await openHistory();
  await openPicture();
  await until(() => found() === long, 'the text');
  const [entry] = entries();
  expect(entry.found).toHaveLength(1000);
  expect(phone.history.texts[entry.id]).toBe(long);
  await back();
  await type(en['history.search'], 'row 399');
  await shows(translate('en', 'history.imageSize', {width: 1, height: 1}));
  await openPicture();
  await until(() => found() === long, 'all of it once more');
  // Without the file the picture is read again.
  await back();
  delete phone.history.texts[entry.id];
  await openPicture();
  await until(() => found() === long, 'the picture to be read again');
  expect(phone.history.texts[entry.id]).toBe(long);
  expect(entries()[0].bytes).toBe(entry.bytes);
});

test('nothing found and what goes wrong are said, and not kept', async () => {
  await picture('a cat');
  await openHistory();
  for (const [answer, says] of [
    [{state: 'done', text: ''}, 'read.nothing'], [{state: 'slow', text: ''}, 'read.slow'],
    [{state: 'failed', text: ''}, 'read.failed'], [{state: 'stopped', text: ''}, 'read.failed'],
    [null, 'read.failed'],
  ]) {
    if (answer) phone.onPicture = answer;
    else NativeModules.PictureReading.read.mockRejectedValueOnce(new Error('The app is closing'));
    await openPicture();
    await shows(en[says]);
    expect(found()).toBeUndefined();
    expect(buttons(en['read.copy'])).toHaveLength(0);
    await back();
    await gone(en['read.title']);
  }
  expect(entries()[0].found).toBeUndefined();
});

test('a code on a picture is shown to who asked, and kept nowhere', async () => {
  const code = 'Mã OTP của bạn là 482913';
  phone.onPicture = {state: 'done', text: code};
  await picture('a message');
  await openHistory();
  await openPicture();
  await until(() => found() === code, 'the text');
  expect(entries()[0].found).toBeUndefined();
  expect(phone.history.texts[entries()[0].id]).toBeUndefined();
  await press(en['read.copy']);
  await shows(en['sensitive.kind.otp']);
  await type(en['history.search'], '482913');
  await gone(en['sensitive.kind.otp']);
});

test('a code far down on a picture with much text is not kept either', async () => {
  const long = `${Array.from({length: 600}, (_, row) => `Row ${row}`).join('\n')}\nMã OTP của bạn là 482913`;
  expect(long.length).toBeGreaterThan(4000);
  phone.onPicture = {state: 'done', text: long};
  await picture('a long message');
  await openHistory();
  await openPicture();
  await until(() => found() === long, 'the text');
  await wait();
  expect(entries()[0].found).toBeUndefined();
  expect(phone.history.texts[entries()[0].id]).toBeUndefined();
});

test('while the text on a picture may be a code, Android keeps no picture of the screen', async () => {
  const {setScreenPrivate} = NativeModules.AppTools;
  phone.onPicture = {state: 'done', text: INVOICE};
  await picture('an invoice');
  await recordHistory({type: 'text', source: 'remote', content: 'Mã OTP của bạn là 111222'});
  await openHistory();
  await press(en['history.more'], 1);
  await openPicture();
  await until(() => found() === INVOICE, 'the text');
  expect(setScreenPrivate).not.toHaveBeenCalled();
  await back();

  // Behind it the list shows another code. Away and back: the list hides its own, the text of the picture stays.
  phone.onPicture = {state: 'done', text: 'Mã OTP của bạn là 482913'};
  await act(async () => { await picture('a message'); });
  await press(en['sensitive.show']);
  await until(() => setScreenPrivate.mock.calls.at(-1)?.[0] === true, 'the protection for the list');
  setScreenPrivate.mockClear();
  await press(en['history.more'], 0);
  await openPicture();
  await until(() => found()?.includes('482913'), 'the text');
  const listeners = () => AppState.addEventListener.mock.calls.filter(([event]) => event === 'change').map(([, listener]) => listener);
  const was = AppState.currentState;
  AppState.currentState = 'background';
  await act(async () => listeners().forEach(listener => listener('background')));
  AppState.currentState = was;
  await act(async () => listeners().forEach(listener => listener('active')));
  await wait(1200);
  expect(found()).toContain('482913');
  expect(setScreenPrivate.mock.calls.flat()).not.toContain(false);
  await back();
  await until(() => setScreenPrivate.mock.calls.at(-1)?.[0] === false, 'the protection to end');
});

test('a text kept while codes were like any other content is forgotten when it is read again', async () => {
  const code = `Mã OTP của bạn là 482913\n${'Row\n'.repeat(400)}`;
  phone.write('sensitive_content', 'normal');
  phone.onPicture = {state: 'done', text: code};
  await picture('a message');
  const {bytes} = entries()[0];
  await openHistory();
  await openPicture();
  await until(() => found() === code, 'the text');
  await back();
  await until(() => entries()[0].found, 'the kept text');
  const {id} = entries()[0];
  expect(phone.history.texts[id]).toBe(code);

  phone.write('sensitive_content', 'hide');
  await openPicture();
  await until(() => found() === code, 'the text again');
  await until(() => !entries()[0].found, 'the kept text to go');
  expect(phone.history.texts[id]).toBe('');
  expect(entries()[0]).toMatchObject({bytes});
  expect(NativeModules.PictureReading.read).toHaveBeenCalledTimes(1);
  await back();
  await type(en['history.search'], '482913');
  await shows(en['history.noMatchTitle']);
  // And then it is read anew each time.
  await press(en['history.clearSearch']);
  await openPicture();
  await until(() => found() === code, 'the text once more');
  expect(NativeModules.PictureReading.read).toHaveBeenCalledTimes(2);
  expect(phone.history.texts[id]).toBe('');
});

test('a deleted picture comes back with its text, and goes with it', async () => {
  const long = Array.from({length: 400}, (_, row) => `Row ${row}`).join('\n');
  const size = translate('en', 'history.imageSize', {width: 1, height: 1});
  phone.onPicture = {state: 'done', text: long};
  await picture('a page');
  await openHistory({content: 'row of words'});
  await press(en['history.more'], 1);
  await openPicture();
  await until(() => found() === long, 'the text');
  await back();
  const {id} = entries().find(({type: kind}) => kind === 'image');
  // The filter and the search together, for what only the file holds.
  await act(async () => { app.root.findAll(node => node.props.accessibilityLabel === en['filter.image'] && node.props.onPress)[0].props.onPress(); });
  await type(en['history.search'], 'row');
  await gone('row of words');
  await shows(size);
  await type(en['history.search'], 'row 399');
  await shows(size);

  await press(en['history.delete']);
  await gone(size);
  await press(en['history.undo']);
  await shows(size);
  await press(en['history.more']);
  await openPicture();
  await until(() => found() === long, 'the text, without reading it again');
  expect(NativeModules.PictureReading.read).toHaveBeenCalledTimes(1);
  await back();
  await press(en['history.delete']);
  await gone(size);
  NativeModules.ClipboardHistory.deleteItems.mockClear();
  await act(async () => { await finishDeleted(); });
  expect(NativeModules.ClipboardHistory.deleteItems).toHaveBeenCalledWith([id]);
  expect(phone.history.index).not.toContain('Row 1');
  await press(en['filter.off']);
});

test('a picture that is deleted while it is read leaves no text behind', async () => {
  let answer;
  phone.onPicture = new Promise(resolve => { answer = resolve; });
  await picture('a secret');
  await openHistory();
  await openPicture();
  await clearHistory();
  await act(async () => answer({state: 'done', text: INVOICE}));
  await shows(en['read.gone']);
  expect(phone.history.index ?? '').not.toContain('HÓA');
  // Gone before it was even asked for.
  await back();
});

test('leaving stops the reading, by the button, by Back and by another tab', async () => {
  const {PictureReading} = NativeModules;
  phone.onPicture = new Promise(() => {});
  await picture('slow');
  await openHistory();
  await openPicture();
  await press(en['read.stop']);
  await gone(en['read.title']);
  expect(PictureReading.stop).toHaveBeenCalledTimes(1);
  await press(en['history.readPicture']);
  expect(await back()).toBe(true);
  expect(PictureReading.stop).toHaveBeenCalledTimes(2);
  await press(en['history.readPicture']);
  await tab('home');
  await until(() => PictureReading.stop.mock.calls.length === 3, 'the third stop');
  expect(phone.clipboard).toEqual([]);
});

test('Stop also holds while the history is still busy', async () => {
  const {PictureReading, ClipboardHistory} = NativeModules;
  phone.onPicture = {state: 'done', text: INVOICE};
  await picture('an invoice');
  await openHistory();
  await press(en['history.more']);
  let goOn;
  const {putText} = ClipboardHistory;
  ClipboardHistory.putText = () => new Promise(resolve => { goOn = () => resolve({hash: 'x', bytes: 1}); });
  try {
    const busy = recordHistory({type: 'text', source: 'remote', content: 'x'.repeat(2000)});
    await until(() => goOn, 'the history to be busy');
    await press(en['history.readPicture']);
    await shows(en['read.working']);
    await press(en['read.stop']);
    await act(async () => { goOn(); await busy; });
    await wait(50);
  } finally {
    ClipboardHistory.putText = putText;
  }
  expect(PictureReading.read).not.toHaveBeenCalled();
  expect(entries().find(({type: kind}) => kind === 'image').found).toBeUndefined();
});

test('what was corrected is still there after a look at the list', async () => {
  phone.onPicture = {state: 'done', text: INVOICE};
  await picture('an invoice');
  await picture('another one');
  await openHistory();
  await press(en['history.more'], 1);
  await press(en['history.readPicture']);
  await until(() => found() === INVOICE, 'the text');
  await type(en['read.found'], 'corrected');
  await back();
  await press(en['history.readPicture']);
  await until(() => found() === 'corrected', 'the correction');
  await back();
  await press(en['history.more'], 0);
  await press(en['history.readPicture']);
  await until(() => found() === INVOICE, 'the text of the other picture, as it was read');
});

test('without room on the disk the text is still shown', async () => {
  phone.onPicture = {state: 'done', text: INVOICE};
  await picture('an invoice');
  await openHistory();
  const {writeIndex} = NativeModules.ClipboardHistory;
  NativeModules.ClipboardHistory.writeIndex = async () => { throw new Error('No space left'); };
  try {
    await openPicture();
    await until(() => found() === INVOICE, 'the text');
  } finally {
    NativeModules.ClipboardHistory.writeIndex = writeIndex;
  }
});
