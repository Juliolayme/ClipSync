import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const marks = require('../HistoryMarks.js');
const rules = require('../HistoryRules.js');

const NOW = 1_800_000_000_000;
const MINUTE = 60_000;
const text = (id, value, extra = {}) => ({
  id, type: 'text', text: value, length: value.length, hash: '', bytes: 0, source: 'remote', pinned: false, at: NOW, ...extra,
});
const ids = entries => entries.map(entry => entry.id);

test('what may be sensitive leaves 10 minutes after it was last used, unless it is pinned', () => {
  const list = [text('otp', 'Ma OTP 482913', {sensitive: 'otp'}), text('pin', 'card', {sensitive: 'card', pinned: true}), text('other', 'x')];
  assert.deepEqual(ids(rules.pruneEntries(list, NOW + 9 * MINUTE).entries), ['pin', 'otp', 'other']);
  const {entries, removed} = rules.pruneEntries(list, NOW + 10 * MINUTE);
  assert.deepEqual([ids(entries), removed], [['pin', 'other'], ['otp']]);
  // Copied again from the list: 10 new minutes. Unpinned: the same.
  assert.equal(rules.pruneEntries(rules.touchEntry(list, 'otp', NOW + 9 * MINUTE), NOW + 18 * MINUTE).removed.length, 0);
  const unpinned = rules.setPinned(list, 'pin', false, NOW + 60 * MINUTE);
  assert.deepEqual(rules.pruneEntries(unpinned, NOW + 69 * MINUTE).removed, ['otp']);
  assert.deepEqual(rules.pruneEntries(unpinned, NOW + 70 * MINUTE).removed.sort(), ['otp', 'pin']);
});

test('a clock that was moved never keeps it for long', () => {
  const list = [text('otp', 'x', {sensitive: 'otp'})];
  assert.equal(rules.pruneEntries(list, NOW - 5 * MINUTE).removed.length, 0);
  assert.equal(rules.pruneEntries(list, NOW - 10 * MINUTE).removed.length, 1, 'put back by more');
  assert.equal(rules.pruneEntries(list, NOW + 400 * MINUTE).removed.length, 1);
  assert.equal(rules.pruneEntries([text('a', 'x')], NOW - 500 * MINUTE).removed.length, 0, 'others are not touched');
});

test('when to look again', () => {
  assert.equal(marks.nextOver([text('a', 'x'), text('b', 'x', {sensitive: 'key', pinned: true})], NOW), null);
  const list = [text('a', 'x', {sensitive: 'key'}), text('b', 'x', {sensitive: 'key', at: NOW - 4 * MINUTE})];
  assert.equal(marks.nextOver(list, NOW), 6 * MINUTE);
  assert.equal(marks.nextOver(list, NOW + 99 * MINUTE), 0);
  assert.equal(marks.nextOver(list, NOW - 99 * MINUTE), 10 * MINUTE);
  assert.deepEqual([0, 30_000, 9.5 * MINUTE, 99 * MINUTE, -99 * MINUTE].map(ms => marks.minutesLeft(list[0], NOW + ms)), [10, 10, 1, 1, 10]);
});

test('hidden content is not found by what it holds', () => {
  const list = [text('otp', 'Mã OTP 482913', {sensitive: 'otp'}), text('long', 'start', {sensitive: 'key', hash: 'h'}), text('plain', 'số 482913')];
  assert.deepEqual(ids(rules.searchEntries(list, '4829', new Set(['long']))), ['plain']);
  assert.deepEqual(rules.longTextsToSearch(list, 'zz'), []);
});

test('looked at anew with each copy, but the answer of the person stays', () => {
  const kept = [text('a', '482913 is your OTP', {notSensitive: true})];
  const again = rules.addEntry(kept, text('b', '482913 is your OTP', {sensitive: 'otp'}), NOW + 1);
  assert.equal(again.id, 'a');
  assert.equal(again.entries[0].sensitive, undefined);
  // An item from before this version is hidden once it is copied again, and a mark goes with the setting.
  assert.equal(rules.addEntry([text('a', 'x')], text('b', 'x', {sensitive: 'otp'}), NOW).entries[0].sensitive, 'otp');
  assert.equal(rules.addEntry([text('a', 'x', {sensitive: 'otp'})], text('b', 'x'), NOW).entries[0].sensitive, undefined);
  const long = 'k'.repeat(1500);
  const cut = text('c', long.slice(0, 1000), {length: 1500, hash: 'h', notSensitive: true});
  assert.ok(marks.isReleased([cut], long));
  assert.ok(!marks.isReleased([cut], `${long}k`));
  assert.ok(!marks.isReleased([{...cut, notSensitive: undefined}], long));
  assert.ok(!marks.isReleased([{...cut, deleted: true}], long));
});

test('marks survive the file, and a version that does not know them keeps the items', () => {
  const list = [text('a', 'x', {sensitive: 'otp'}), text('b', 'y', {notSensitive: true}), text('c', 'z', {deleted: true})];
  assert.deepEqual(rules.parseEntries(rules.serializeEntries(list)), list);
  const before = {...list[0], at: NOW + 1, source: 'local', whilePaused: undefined}; // as 3.13.0 writes it
  assert.equal(rules.parseEntries(rules.serializeEntries([before]))[0].sensitive, 'otp');
});

test('the filter', () => {
  const list = [text('p', 'note', {pinned: true}), text('l', ' https://a.b/c '), text('t', 'see https://a.b/c'),
    {...text('i', ''), type: 'image', hash: 'h'}, text('s', 'https://a.b/?key=AIza', {sensitive: 'key'})];
  const wanted = {all: ['p', 'l', 't', 'i', 's'], text: ['p', 't', 's'], link: ['l'], image: ['i'], pinned: ['p']};
  for (const filter of marks.FILTERS) assert.deepEqual(ids(marks.filterEntries(list, filter)), wanted[filter], filter);
});

test('deleted and then pinned on another device: it is not deleted any more', () => {
  const list = [text('a', 'x', {deleted: true}), text('b', 'y', {deleted: true, pinned: true})];
  const pinned = rules.setPinned(rules.setPinned(list, 'a', true), 'b', true);
  assert.deepEqual(pinned.map(entry => [entry.id, !!entry.deleted]), [['a', false], ['b', true]]);
});
