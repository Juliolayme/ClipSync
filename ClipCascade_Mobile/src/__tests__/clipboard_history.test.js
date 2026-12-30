// The history shared by the service and the screens, on the stand-in phone.
import {INLINE_TEXT, serializeEntries} from '../HistoryRules';

// Each test starts like a new process, with nothing read yet.
let React, ReactTestRenderer, phone, bridge, store, history;
beforeEach(() => {
  jest.resetModules();
  React = require('react');
  ReactTestRenderer = require('react-test-renderer');
  phone = require('../jest/phone');
  ({NativeBridgeModule: bridge, ClipboardHistory: store} = require('react-native').NativeModules);
  history = require('../ClipboardHistory');
});

const at = Date.now();
const entry = (id, text, extra = {}) =>
  ({id, type: 'text', source: 'remote', at, pinned: false, text, length: text.length, bytes: 0, hash: '', ...extra});
const long = `${'a '.repeat(INLINE_TEXT)}cuối cùng là Đà Nẵng`;

test('files that no item owns are deleted after the list was read', async () => {
  phone.history.index = serializeEntries([entry('one', 'a'), entry('two', 'b')]);
  await history.refreshHistory();
  expect(phone.history.kept).toEqual(['one', 'two']);
});

test('a list that cannot be read deletes nothing', async () => {
  phone.history.index = 'not a list';
  await history.refreshHistory();
  expect(store.deleteItemsExcept).not.toHaveBeenCalled();
});

test('a list of an older version is read, and its long texts move into files once', async () => {
  const old = `${'b'.repeat(5000)} cuối`;
  phone.history.index = serializeEntries([entry('one', 'a'), entry('two', old, {pinned: true})]);
  await history.refreshHistory();
  const [two, one] = JSON.parse(phone.history.index).entries;
  expect([one.text, one.hash]).toEqual(['a', '']);
  expect([two.text, two.pinned, two.length]).toEqual([old.slice(0, INLINE_TEXT), true, old.length]);
  expect(phone.history.texts.two).toBe(old);
  expect(await history.readEntry(two)).toBe(old);
  // The same text again is still the same item.
  await history.recordHistory({type: 'text', content: old, source: 'local'});
  expect(JSON.parse(phone.history.index).entries).toHaveLength(2);
});

test('without room on the disk the old list stays usable', async () => {
  const old = 'b'.repeat(5000);
  phone.history.index = serializeEntries([entry('two', old)]);
  store.putText = async () => { throw new Error('No space left'); };
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  let shown;
  const List = () => { shown = history.useHistory(); return null; };
  await ReactTestRenderer.act(async () => { ReactTestRenderer.create(<List />); });
  expect(shown.status).toBe('ready');
  expect(shown.entries[0].text).toBe(old);
});

test('snippets that cannot be opened are never written over', async () => {
  const snippets = require('../Snippets');
  const list = JSON.stringify({version: 1, snippets: [{id: 'a', title: '', text: 'locked'}]});
  Object.assign(phone, {snippets: list, snippetsBroken: 'read'});
  let shown;
  const List = () => { shown = snippets.useSnippets(); return null; };
  await ReactTestRenderer.act(async () => { ReactTestRenderer.create(<List />); });
  expect(shown.status).toBe('unavailable');
  await expect(snippets.saveSnippet({id: 'b', title: '', text: 'new'})).rejects.toThrow();
  expect(phone.snippets).toBe(list);
  phone.snippetsBroken = null;
  await ReactTestRenderer.act(async () => { await snippets.saveSnippet({id: 'b', title: '', text: 'new'}); });
  expect(shown.snippets.map(({text}) => text)).toEqual(['new', 'locked']);
  // A damaged list is not an empty one either.
  expect(() => require('../SnippetRules').parseSnippets('{"snippets":7}')).toThrow();
});

test('clearing the history also removes the copied picture', async () => {
  await history.clearHistory();
  expect(store.clear).toHaveBeenCalled();
  expect(bridge.forgetClipboardImage).toHaveBeenCalled();
});

test('search finds words beyond the part of a text that is in the list', async () => {
  phone.history.texts = {long: long.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd')};
  const entries = [entry('short', 'Đà Nẵng'), entry('long', long.slice(0, INLINE_TEXT), {hash: 'h'}), entry('other', 'Huế')];
  const {act} = ReactTestRenderer;
  let found;
  const Search = ({query}) => {
    found = history.useHistorySearch(entries, query).map(item => item.id);
    return null;
  };
  let view;
  await act(async () => { view = ReactTestRenderer.create(<Search query="da nang" />); });
  expect(found).toEqual(['short']);
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 300)); });
  expect(found).toEqual(['short', 'long']);
  expect(store.findInTexts).toHaveBeenCalledWith(['long'], 'da nang');
  await act(async () => view.update(<Search query="zzz" />));
  expect(found).toEqual([]);
  await act(async () => view.unmount());
});
