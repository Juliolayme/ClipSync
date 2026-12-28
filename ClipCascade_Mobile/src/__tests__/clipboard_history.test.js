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
