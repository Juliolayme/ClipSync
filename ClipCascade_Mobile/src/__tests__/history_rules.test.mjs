import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const rules = require('../HistoryRules.js');

const DAY = 24 * 60 * 60 * 1000;
const NOW = 1_800_000_000_000;
const text = (id, value, extra = {}) => ({
  id, type: 'text', text: value, length: value.length, hash: '', bytes: 0, source: 'remote', pinned: false, at: NOW, ...extra,
});
const image = (id, hash, extra = {}) => ({
  id, type: 'image', text: '', length: 0, hash, bytes: 1000, source: 'remote', pinned: false, at: NOW, ...extra,
});
const ids = entries => entries.map(entry => entry.id);

test('newest first, pinned always on top', () => {
  let list = [];
  for (const [id, at] of [['a', 1], ['b', 2], ['c', 3]]) list = rules.addEntry(list, text(id, id), NOW + at).entries;
  assert.deepEqual(ids(list), ['c', 'b', 'a']);
  list = rules.togglePin(list, 'a');
  assert.deepEqual(ids(list), ['a', 'c', 'b']);
  list = rules.addEntry(list, text('d', 'd'), NOW + 9).entries;
  assert.deepEqual(ids(list), ['a', 'd', 'c', 'b']);
  assert.deepEqual(ids(rules.togglePin(list, 'a')), ['d', 'c', 'b', 'a']);
});

test('the same content moves to the top instead of appearing twice', () => {
  const list = [text('b', 'two', {at: NOW - 1000}), text('a', 'one', {at: NOW - 2000, pinned: true, source: 'remote'})];
  const result = rules.addEntry(list, text('new', 'one', {source: 'local'}), NOW);
  assert.equal(result.entries.length, 2);
  assert.equal(result.id, 'a');
  assert.equal(result.entries[0].at, NOW);
  assert.equal(result.entries[0].pinned, true, 'stays pinned');
  assert.equal(result.entries[0].source, 'local');
  assert.deepEqual(result.removed, ['new'], 'the file written for the duplicate is dropped');
  assert.equal(rules.addEntry(list, text('x', 'One'), NOW).entries.length, 3, 'case matters for identity');
});

test('images and long texts are compared by hash', () => {
  const list = [image('a', 'h1'), text('b', 'start', {hash: 'h2', length: 90000})];
  assert.equal(rules.addEntry(list, image('c', 'h1'), NOW).entries.length, 2);
  assert.equal(rules.addEntry(list, image('c', 'h3'), NOW).entries.length, 3);
  assert.equal(rules.addEntry(list, text('c', 'start', {hash: 'h9', length: 90000}), NOW).entries.length, 3);
  assert.equal(rules.addEntry(list, text('c', 'start'), NOW).entries.length, 3);
});

test('keeps 500 unpinned items and never drops a pinned one', () => {
  let list = [text('pinned', 'keep me', {pinned: true, at: NOW - 400 * DAY})];
  let removed = [];
  for (let i = 0; i < 505; i++) {
    const result = rules.addEntry(list, text(`i${i}`, `item ${i}`), NOW + i);
    list = result.entries;
    removed = removed.concat(result.removed);
  }
  assert.equal(list.filter(entry => !entry.pinned).length, 500);
  assert.equal(list[0].id, 'pinned');
  assert.deepEqual(removed, ['i0', 'i1', 'i2', 'i3', 'i4']);
});

test('drops unpinned items after 30 days', () => {
  const list = [
    text('fresh', 'a', {at: NOW - 30 * DAY}),
    text('old', 'b', {at: NOW - 30 * DAY - 1}),
    text('oldPinned', 'c', {at: NOW - 90 * DAY, pinned: true}),
  ];
  const result = rules.pruneEntries(list, NOW);
  assert.deepEqual(ids(result.entries), ['oldPinned', 'fresh']);
  assert.deepEqual(result.removed, ['old']);
});

test('large files share one storage budget', () => {
  const half = rules.MAX_STORED_BYTES / 2;
  const list = [
    image('new', '1', {bytes: half, at: NOW}),
    image('older', '2', {bytes: half, at: NOW - 1}),
    image('oldest', '3', {bytes: half, at: NOW - 2}),
    text('note', 'short', {at: NOW - 3}),
  ];
  assert.deepEqual(rules.pruneEntries(list, NOW).removed, ['oldest']);
  const pinned = list.map(entry => (entry.id === 'oldest' ? {...entry, pinned: true} : entry));
  assert.deepEqual(rules.pruneEntries(pinned, NOW).removed, ['older']);
});

test('search ignores case and Vietnamese marks, and đ matches d', () => {
  const list = [text('a', 'Địa chỉ nhà: Đường Nguyễn Huệ'), text('b', 'Hello\nWorld'), image('c', 'h')];
  for (const query of ['dia chi', 'ĐỊA CHỈ', 'đuong', 'duong nguyen', 'nguyễn  huệ', 'Địa chỉ'.normalize('NFD')]) {
    assert.deepEqual(ids(rules.searchEntries(list, query)), ['a'], query);
  }
  assert.deepEqual(ids(rules.searchEntries(list, 'hello world')), ['b']);
  assert.deepEqual(rules.searchEntries(list, 'zzz'), []);
  assert.equal(rules.searchEntries(list, '  ').length, 3);
});

test('long texts are looked through as a whole', () => {
  const list = [text('short', 'one two'), text('long', 'the beginning', {hash: 'h'}), image('pic', 'x')];
  assert.deepEqual(rules.longTextsToSearch(list, 'the end'), ['long']);
  assert.deepEqual(rules.longTextsToSearch(list, 'BEGINNING'), [], 'already found in the beginning');
  assert.deepEqual(rules.longTextsToSearch(list, ' '), []);
  assert.deepEqual(ids(rules.searchEntries(list, 'the end', new Set(['long']))), ['long']);
  assert.deepEqual(ids(rules.searchEntries(list, 'the end')), []);
});

test('sensitive, empty, oversized and file content is not recorded', () => {
  assert.equal(rules.canRecord({type: 'text', length: 5}), true);
  assert.equal(rules.canRecord({type: 'text', length: 5, sensitive: true}), false);
  assert.equal(rules.canRecord({type: 'image', bytes: 5, sensitive: true}), false);
  assert.equal(rules.canRecord({type: 'text', length: 0}), false);
  assert.equal(rules.canRecord({type: 'text', length: rules.MAX_TEXT + 1}), false);
  assert.equal(rules.canRecord({type: 'image', bytes: rules.MAX_IMAGE_BYTES}), true);
  assert.equal(rules.canRecord({type: 'image', bytes: rules.MAX_IMAGE_BYTES + 1}), false);
  assert.equal(rules.canRecord({type: 'files', bytes: 5}), false);
});

test('copying from the list only changes the order', () => {
  const list = [text('b', 'two', {at: NOW}), text('a', 'one', {at: NOW - 5})];
  const touched = rules.touchEntry(list, 'a', NOW + 1);
  assert.deepEqual(ids(touched), ['a', 'b']);
  assert.equal(touched[0].source, 'remote');
  assert.deepEqual(ids(rules.removeEntry(touched, 'a')), ['b']);
});

test('saved list survives a round trip and drops damaged entries', () => {
  const list = [text('a', 'Tiếng Việt “đủ dấu” 😀'), image('b', 'h')];
  assert.deepEqual(rules.parseEntries(rules.serializeEntries(list)), list);
  assert.deepEqual(rules.parseEntries(null), []);
  const damaged = JSON.stringify({entries: [null, {id: '../x', type: 'text', text: 'a', at: 1}, {id: 'c', type: 'text', at: 1}, list[0]]});
  assert.deepEqual(ids(rules.parseEntries(damaged)), ['a']);
  assert.throws(() => rules.parseEntries('{}'));
  assert.throws(() => rules.parseEntries('not json'));
});

test('ages are rounded down and never negative', () => {
  const age = ms => rules.timeAgo(NOW - ms, NOW);
  assert.deepEqual(age(-5000), {unit: 'now', count: 0});
  assert.deepEqual(age(59_999), {unit: 'now', count: 0});
  assert.deepEqual(age(60_000), {unit: 'minutes', count: 1});
  assert.deepEqual(age(3 * 3_600_000 + 1), {unit: 'hours', count: 3});
  assert.deepEqual(age(2 * DAY), {unit: 'days', count: 2});
});

test('the mark of a pause stays until the item is used or comes again', () => {
  const list = rules.addEntry([], text('a', 'one', {whilePaused: true}), NOW).entries;
  assert.equal(list[0].whilePaused, true);
  assert.equal(rules.parseEntries(rules.serializeEntries(list))[0].whilePaused, true);
  assert.ok(!rules.touchEntry(list, 'a', NOW)[0].whilePaused);
  assert.ok(!rules.addEntry(list, text('b', 'one'), NOW).entries[0].whilePaused);
  assert.equal(rules.addEntry(list, text('b', 'one', {whilePaused: true}), NOW).entries[0].whilePaused, true);
});

test('the text that was read on a picture is found, kept and counted', () => {
  let list = [image('a', 'h1'), image('b', 'h2'), text('c', 'Hóa đơn nước')];
  assert.deepEqual(ids(rules.searchEntries(list, 'hoa don')), ['c']);
  list = rules.addFound(list, 'a', 'HÓA ĐƠN\nTiền điện', 0);
  assert.deepEqual(ids(rules.searchEntries(list, 'hoa don tien')), ['a']);
  assert.equal(list[0].bytes, 1000);
  assert.deepEqual(rules.longTextsToSearch(list, 'xyz'), []);

  const long = 'Điều 1. '.repeat(400);
  list = rules.addFound(list, 'b', long, 4000);
  assert.equal(list[1].found.length, rules.INLINE_TEXT);
  assert.equal(list[1].bytes, 5000);
  assert.deepEqual(rules.longTextsToSearch(list, 'dieu 9'), ['b']);
  assert.deepEqual(rules.longTextsToSearch(list, 'dieu 1'), []);
  assert.deepEqual(ids(rules.searchEntries(list, 'dieu 9', new Set(['b']))), ['b']);

  const [, without] = rules.removeFound(list, 'b', 4000);
  assert.deepEqual([without.found, without.foundMore, without.bytes], [undefined, undefined, 1000]);

  // Saved, read again, pinned and copied once more, it stays.
  list = rules.parseEntries(rules.serializeEntries(list));
  list = rules.togglePin(list, 'a', NOW);
  list = rules.addEntry(list, image('new', 'h1'), NOW + 5).entries;
  assert.equal(list.find(entry => entry.id === 'a').found, 'HÓA ĐƠN\nTiền điện');
  assert.equal(rules.parseEntries(rules.serializeEntries(list)).find(entry => entry.id === 'b').foundMore, true);
});
