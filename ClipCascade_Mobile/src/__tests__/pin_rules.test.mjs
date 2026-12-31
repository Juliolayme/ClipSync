import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import {createRequire} from 'node:module';
import test from 'node:test';

const rules = createRequire(import.meta.url)('../PinRules.js');
const vectors = JSON.parse(fs.readFileSync(new URL('../../../docs/v1/pins_vectors.json', import.meta.url), 'utf8'));
const table = mine => (mine ? {x: structuredClone(mine)} : {});

test('names and limits are those of the other apps', () => {
  for (const {kind, content, id} of vectors.names) {
    const bytes = Buffer.from(content, 'base64');
    assert.equal(rules.nameOf(kind, crypto.createHash('sha256').update(bytes).digest('hex'), bytes.length), id);
    assert.equal(rules.typeOf(id), kind);
  }
  assert.equal(rules.nameOf('text', '00'.repeat(32), rules.MAX_TEXT + 1), null);
  const {MAX_TEXT, MAX_IMAGE, MAX_IMAGES, MAX_PINNED, MAX_UNPINNED, PAGE, PART, PARTS} = rules;
  assert.deepEqual(vectors.limits, {
    text: MAX_TEXT, image: MAX_IMAGE, images: MAX_IMAGES, pinned: MAX_PINNED, unpinned: MAX_UNPINNED, page: PAGE, part: PART, parts: PARTS,
  });
});

test('which entry counts', () => {
  for (const {what, mine, theirs: [n, p, apart], after, believed} of vectors.take) {
    const mineNow = table(mine);
    const changed = rules.take(mineNow, 'x', n, p, 5, !!apart);
    assert.deepEqual(mineNow.x, after, what);
    assert.equal(changed, believed, what);
  }
});

test('what a person does', () => {
  const doing = {
    pin: all => rules.pin(all, 'x', 'a', 5), unpin: all => rules.unpin(all, 'x'), delete: all => rules.unpin(all, 'x', false), clear: rules.clear,
  };
  for (const {what, do: name, mine, after} of vectors.person) {
    const mineNow = table(mine);
    doing[name](mineNow);
    assert.deepEqual(mineNow.x, after, what);
  }
});

test('messages', () => {
  vectors.goodMessages.forEach(body => assert.notEqual(rules.read(body), null, JSON.stringify(body)));
  vectors.badMessages.forEach(body => assert.equal(rules.read(body), null, JSON.stringify(body)));
  assert.deepEqual(rules.read({state: vectors.entries.in}).entries, vectors.entries.kept);
  assert.deepEqual([true, false, undefined, 1].map(ask => rules.read({state: [], ask}).ask), [true, false, null, null]);
});

test('limits and pages', () => {
  const all = {};
  for (let number = 0; number < rules.MAX_PINNED; number += 1) assert.equal(rules.pin(all, `t${number}`, number, 1), true);
  assert.equal(rules.pin(all, 'more', 1, 1), false);
  assert.equal(rules.take(all, 'more', 1, 1, 1), false);
  assert.equal(rules.take(all, 'more', 2, 0, 1), true);
  Object.keys(all).slice(0, rules.MAX_PINNED).forEach(id => rules.unpin(all, id));
  assert.equal(Object.keys(all).length, rules.MAX_UNPINNED);
  assert.equal('more' in all, false);
  const pages = rules.pages(Array(1100).fill(['t', 1, 1, 1]), true);
  assert.deepEqual(pages.map(({state, ask}) => [state.length, ask]), [[500, undefined], [500, undefined], [100, true]]);
  assert.deepEqual(rules.pages([]), [{op: 'pins', state: []}]);
  assert.deepEqual(rules.pages([], false), [{op: 'pins', state: [], ask: false}]);
});

test('parts make the content again', () => {
  const content = crypto.randomBytes(300001);
  const step = rules.PARTS * rules.PART;
  const got = [];
  for (let at = 0; at < content.length; at += step) {
    const data = content.subarray(at, at + step).toString('base64');
    for (const body of rules.parts(`i${'A'.repeat(43)}`, {data, size: content.length, sum: 'A'.repeat(43), age: 60.5}, at)) {
      const part = rules.read(body);
      assert.equal(part.at, got.length * rules.PART);
      got.push(part.data);
    }
  }
  assert.deepEqual(Buffer.from(got.join(''), 'base64'), content);
});
