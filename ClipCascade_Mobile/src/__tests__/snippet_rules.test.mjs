import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const rules = require('../SnippetRules.js');
const {fillSnippet, wordsToFill} = rules;

const now = new Date(2026, 0, 5, 9, 7);
const snippet = (id, text = id, title = '') => ({id, title, text});
const ids = list => list.map(item => item.id).join('');

test('date and time are filled in by themselves, in any spelling of the letters', () => {
  assert.equal(fillSnippet('{ngày} {giờ} {date} {time} {NGÀY}', {}, now), '05/01/2026 09:07 2026-01-05 09:07 05/01/2026');
  assert.equal(fillSnippet('{ngày} {giờ}'.normalize('NFD'), {}, now), '05/01/2026 09:07');
  assert.deepEqual(wordsToFill('{ngày} {giờ} {date} {time}'), []);
});

test('other words are asked for once each, in the order of the text', () => {
  const text = 'Chào {tên khách}, {tên khách} hẹn {địa điểm} lúc {giờ}. {foo_bar}{a-1}';
  assert.deepEqual(wordsToFill(text), ['tên khách', 'địa điểm', 'foo_bar', 'a-1']);
  assert.equal(fillSnippet(text, {'tên khách': 'An', 'địa điểm': '$& {x} {{'}, now), 'Chào An, An hẹn $& {x} {{ lúc 09:07. {foo_bar}{a-1}');
  assert.deepEqual(wordsToFill(`{Tên} {tên} ${'{tên}'.normalize('NFD')}`), ['Tên']);
  assert.equal(fillSnippet('{Tên} {tên}', {Tên: 'An'}, now), 'An An');
});

test('braces of programs and doubled braces stay braces', () => {
  for (const text of ['{}', '{ a }', '{0}', '{a: 1}', '{"a"}', 'a { color: red; }', '{a', 'a}', '{a  b}', '{a }', '{\na}', '${a.b}', `{${'a'.repeat(41)}}`]) {
    assert.deepEqual(wordsToFill(text), [], text);
    assert.equal(fillSnippet(text, {}, now), text);
  }
  assert.deepEqual(wordsToFill('{{tên} và {tên}'), ['tên']);
  assert.equal(fillSnippet('{{tên} và {tên}', {tên: 'An'}, now), '{tên} và An');
  assert.equal(fillSnippet('{{{tên}', {tên: 'An'}, now), '{An');
});

test('a new one comes first, a changed one stays in its place', () => {
  let list = rules.putSnippet([], snippet('a'));
  list = rules.putSnippet(list, snippet('b', ' b\n', '  title '));
  assert.deepEqual(list, [snippet('b', ' b\n', 'title'), snippet('a')], 'the text stays as it was written');
  assert.deepEqual(rules.putSnippet(list, snippet('a', 'new')), [snippet('b', ' b\n', 'title'), snippet('a', 'new')]);
  assert.equal(ids(rules.removeSnippet(list, 'b')), 'a');
});

test('the order is the person\'s own', () => {
  const list = ['a', 'b', 'c'].map(id => snippet(id));
  assert.equal(ids(rules.moveSnippet(list, 'c', -1)), 'acb');
  assert.equal(ids(rules.moveSnippet(list, 'a', 1)), 'bac');
  for (const [id, by] of [['a', -1], ['c', 1], ['x', 1]]) assert.equal(rules.moveSnippet(list, id, by), list);
});

test('limits count letters as people do', () => {
  const problem = (text, title = '') => rules.snippetProblem({title, text});
  assert.equal(problem(' \n'), 'empty');
  assert.equal(problem('😀'.repeat(10000)), '');
  assert.equal(problem('a'.repeat(10001)), 'long');
  assert.equal(problem('a', 'ờ'.repeat(80)), '');
  assert.equal(problem('a', 'ờ'.repeat(81)), 'longTitle');
  const full = Array.from({length: 500}, (_, index) => snippet(`s${index}`));
  assert.throws(() => rules.putSnippet(full, snippet('new')), {code: 'SNIPPETS_FULL'});
  assert.equal(rules.putSnippet(full, snippet('s3', 'changed')).length, 500);
});

test('search looks at titles and texts without accents', () => {
  const list = [snippet('a', 'Số 5 Đường Láng', 'Địa chỉ'), snippet('b', 'Cảm ơn bạn')];
  assert.equal(ids(rules.searchSnippets(list, 'dia chi')), 'a');
  assert.equal(ids(rules.searchSnippets(list, 'ĐƯỜNG')), 'a');
  assert.equal(ids(rules.searchSnippets(list, 'cam on')), 'b');
  assert.equal(ids(rules.searchSnippets(list, ' ')), 'ab');
});

test('a list survives being saved, a damaged one is an error', () => {
  const list = [snippet('a', 'Đà Nẵng\n', 'x')];
  assert.deepEqual(rules.parseSnippets(rules.serializeSnippets(list)), list);
  assert.deepEqual(rules.parseSnippets(null), []);
  for (const json of ['{', '{}', '{"snippets":[{"id":"a"}]}', '{"snippets":[null]}']) assert.throws(() => rules.parseSnippets(json), json);
});
