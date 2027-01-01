// Deleting with a few seconds to take it back, and what may be sensitive leaving by itself:
// the store of the history on the stand-in phone (docs/v1/GROUP5.md).
const {serializeEntries} = require('../HistoryRules');

// Each test starts like a new process, with nothing read yet.
let phone, store, history, native, emitState;
const start = () => {
  jest.resetModules();
  const kept = phone?.history;
  phone = require('../jest/phone');
  if (kept) Object.assign(phone.history, {index: kept.index, texts: kept.texts});
  native = require('react-native');
  store = native.NativeModules.ClipboardHistory;
  const states = [];
  jest.spyOn(native.AppState, 'addEventListener').mockImplementation((event, listener) => {
    if (event === 'change') states.push(listener);
    return {remove() {}};
  });
  emitState = state => states.forEach(listener => listener(state));
  phone.write('username', 'lan');
  history = require('../ClipboardHistory');
};
beforeEach(() => {
  phone = null;
  start();
  jest.spyOn(console, 'warn').mockImplementation(() => {});
});
afterEach(async () => {
  jest.useRealTimers();
  await history.clearHistory();
  await history.finishDeleted();
});

// Each a little older than the one before, as they stand in the list, also on a slow computer.
let age = 0;
const entry = (id, text, extra = {}) => ({
  id, type: 'text', source: 'remote', at: Date.now() - (age += 10), pinned: false, text, length: text.length, bytes: 0, hash: '', ...extra,
});
const have = entries => { phone.history.index = serializeEntries(entries); };
const saved = () => JSON.parse(phone.history.index).entries;
const onDisk = () => saved().map(({id, deleted}) => id + (deleted ? '-' : ''));
// As the screen has it.
const shown = () => {
  const React = require('react');
  const Renderer = require('react-test-renderer');
  let value;
  const List = () => { value = history.useHistory(); return null; };
  let view;
  return {
    open: async () => { await Renderer.act(async () => { view = Renderer.create(React.createElement(List)); }); },
    get ids() { return value.entries.map(({id}) => id); },
    get undo() { return value.undo; },
    do: async action => { let result; await Renderer.act(async () => { result = await action(); }); return result; },
    close: () => Renderer.act(async () => view.unmount()),
  };
};

test('deleted at once, and back in its place with its pin', async () => {
  have([entry('a', 'one', {pinned: true}), entry('b', 'two'), entry('c', 'three', {at: Date.now() - 5000})]);
  const list = shown();
  await list.open();
  const before = saved();
  await list.do(() => history.deleteFromHistory('a', 60000));
  expect(list.ids).toEqual(['b', 'c']);
  expect(list.undo).toBe('a');
  expect(onDisk()).toEqual(['a-', 'b', 'c']);
  expect(store.deleteItems).not.toHaveBeenCalled();
  expect(await list.do(history.undoDelete)).toBe(true);
  expect(list.ids).toEqual(['a', 'b', 'c']);
  expect(list.undo).toBe('');
  expect(saved()).toEqual(before);
  expect(await list.do(history.undoDelete)).toBe(false);
  await list.close();
});

test('for good after the time, each on its own, and when the person leaves the app', async () => {
  have(['a', 'b', 'c', 'd'].map(id => entry(id, id)));
  const list = shown();
  await list.open();
  await list.do(() => history.deleteFromHistory('a', 30));
  await list.do(() => new Promise(resolve => setTimeout(resolve, 120)));
  expect(onDisk()).toEqual(['b', 'c', 'd']);
  expect(store.deleteItems).toHaveBeenLastCalledWith(['a']);
  expect(list.undo).toBe('');
  await list.do(() => history.deleteFromHistory('b', 60000));
  await list.do(() => history.deleteFromHistory('c', 60000));
  expect(onDisk()).toEqual(['b-', 'c-', 'd']);
  // The last one first, then the one before.
  expect(list.undo).toBe('c');
  await list.do(history.undoDelete);
  expect([list.ids, list.undo]).toEqual([['c', 'd'], 'b']);
  await list.do(history.undoDelete);
  expect([list.ids, list.undo]).toEqual([['b', 'c', 'd'], '']);
  await list.do(() => history.deleteFromHistory('b', 60000));
  await list.do(() => history.deleteFromHistory('c', 30));
  await list.do(() => new Promise(resolve => setTimeout(resolve, 120)));
  expect([onDisk(), list.undo]).toEqual([['b-', 'd'], 'b']);
  await list.do(async () => { emitState('background'); await new Promise(resolve => setTimeout(resolve, 20)); });
  expect(onDisk()).toEqual(['d']);
  await list.close();
});

test('the app was ended meanwhile: it is deleted on the next start and never shown', async () => {
  have([entry('a', 'one', {pinned: true}), entry('b', 'two')]);
  await history.refreshHistory();
  await history.readPins(); // Now the table knows the pin.
  await history.deleteFromHistory('a', 300); // The first app ends here; its timer runs on with nobody to hear it.
  start();
  const list = shown();
  await list.open();
  await list.do(() => new Promise(resolve => setTimeout(resolve, 20)));
  expect(list.ids).toEqual(['b']);
  expect(list.undo).toBe('');
  expect(onDisk()).toEqual(['b']);
  // The other devices hear of it now.
  const [pin] = Object.values(JSON.parse(phone.history.index).pins.lan);
  expect(pin).toMatchObject({n: 2, p: 0, row: null});
  await list.close();
});

test('copied again while it can be taken back: a new item, and nothing to bring back beside it', async () => {
  have([entry('a', 'one', {pinned: true}), entry('b', 'two')]);
  const list = shown();
  await list.open();
  await list.do(() => history.readPins());
  await list.do(() => history.deleteFromHistory('a', 60000));
  await list.do(() => history.recordHistory({type: 'text', content: 'one', source: 'local'}));
  expect(list.undo).toBe('');
  expect(saved().map(({text, pinned}) => [text, pinned])).toEqual([['one', false], ['two', false]]);
  expect(saved()[0].id).not.toBe('a');
  expect(Object.values(JSON.parse(phone.history.index).pins.lan)[0].p).toBe(0);
  expect(await list.do(history.undoDelete)).toBe(false);
  await list.close();
});

test('other items that come meanwhile do not disturb it, and clearing ends it', async () => {
  have([entry('a', 'one')]);
  const list = shown();
  await list.open();
  await list.do(() => history.deleteFromHistory('a', 60000));
  await list.do(() => history.recordHistory({type: 'text', content: 'new', source: 'remote'}));
  expect(list.undo).toBe('a');
  await list.do(history.undoDelete);
  expect(saved().map(({text}) => text).sort()).toEqual(['new', 'one']);
  await list.do(() => history.deleteFromHistory('a', 60000));
  await list.do(history.clearHistory);
  expect([list.ids, list.undo]).toEqual([[], '']);
  await list.close();
});

test('without room on the disk nothing seems deleted, and an old mark is tried again', async () => {
  have([entry('a', 'one'), entry('b', 'two')]);
  const list = shown();
  await list.open();
  const write = store.writeIndex;
  store.writeIndex = async () => { throw new Error('No space left'); };
  await list.do(() => expect(history.deleteFromHistory('a', 60000)).rejects.toThrow());
  expect([list.ids, list.undo]).toEqual([['a', 'b'], '']);
  store.writeIndex = write;
  await list.do(() => history.deleteFromHistory('a', 60000));
  store.writeIndex = async () => { throw new Error('No space left'); };
  await list.do(() => history.finishDeleted());
  expect([list.ids, list.undo]).toEqual([['b'], '']);
  store.writeIndex = write;
  await list.do(() => history.deleteFromHistory('b', 60000));
  expect(onDisk()).toEqual(['b-']);
  await list.close();
});

test('what may be sensitive leaves while the app runs, and on the next start', async () => {
  jest.useFakeTimers({doNotFake: ['nextTick', 'setImmediate', 'queueMicrotask', 'performance']});
  const rest = async () => { for (let n = 0; n < 50; n += 1) await new Promise(resolve => setImmediate(resolve)); };
  have([entry('a', 'x', {sensitive: 'otp'}), entry('b', 'y'), entry('c', 'z', {sensitive: 'card', pinned: true})]);
  await history.refreshHistory();
  jest.advanceTimersByTime(9 * 60000);
  await rest();
  expect(onDisk()).toEqual(['a', 'b', 'c']);
  jest.advanceTimersByTime(61000);
  await rest();
  expect(onDisk()).toEqual(['c', 'b']);
  have([entry('a', 'x', {sensitive: 'otp', at: Date.now() - 11 * 60000}), entry('b', 'y')]);
  start();
  have(saved());
  await history.refreshHistory();
  expect(onDisk()).toEqual(['b']);
});

test('the person says that it is not sensitive, or wants no difference at all', async () => {
  have([entry('a', 'x', {sensitive: 'otp'}), entry('b', 'y', {sensitive: 'key'})]);
  await history.setNotSensitive('a');
  expect(saved().map(({sensitive, notSensitive}) => [sensitive, notSensitive])).toEqual([[undefined, true], ['key', undefined]]);
  await history.showSensitive();
  expect(saved().map(({sensitive}) => sensitive)).toEqual([undefined, undefined]);
});
