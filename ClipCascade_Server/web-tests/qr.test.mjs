// Run with: node --test ClipCascade_Server/web-tests/qr.test.mjs
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import test from 'node:test';

const {encode, penalty} = createRequire(import.meta.url)('../ClipCascade_Backend/src/main/resources/static/assets/js/qr.js');
// The drawings the desktop app is tested against. They were made by another library.
const fixtures = JSON.parse(readFileSync(new URL('../../ClipCascade_Desktop/src/tests/qr_fixtures.json', import.meta.url), 'utf8'));
const bytes = text => new TextEncoder().encode(text);
const texts = rows => rows.map(row => row.map(Number).join(''));

test('whole drawings', () => {
  const versions = new Set();
  const masks = new Set();
  for (const {text, mask, version, rows} of fixtures.matrices) {
    const side = version * 4 + 17;
    const expected = rows.split(/\s+/).map(row => BigInt(`0x${row}`).toString(2).padStart(side, '0'));
    assert.deepEqual(texts(encode(bytes(text), mask)), expected, `version ${version}, mask ${mask}`);
    versions.add(version);
    masks.add(mask);
  }
  assert.deepEqual([versions.size, masks.size], [12, 8]);
});

test('large drawings', () => {
  for (const {repeat, length, mask, version, of_rows} of fixtures.sha256) {
    const rows = texts(encode(bytes(repeat.repeat(200).slice(0, length)), mask));
    assert.equal(rows.length, version * 4 + 17);
    assert.equal(createHash('sha256').update(rows.join('\n')).digest('hex'), of_rows);
  }
});

test('the easiest mask to scan is taken', () => {
  for (const text of ['clip', `https://clip.example.com/share#1,${'A'.repeat(66)}`, 'a'.repeat(150)]) {
    const every = [0, 1, 2, 3, 4, 5, 6, 7].map(mask => encode(bytes(text), mask));
    const lowest = Math.min(...every.map(penalty));
    assert.deepEqual(encode(bytes(text)), every.find(rows => penalty(rows) === lowest));
  }
});

test('the smallest version that fits', () => {
  for (const [length, version] of [[0, 1], [14, 1], [15, 2], [106, 6], [107, 7], [180, 9], [181, 10], [213, 10], [214, 11]]) {
    assert.equal(encode(new Uint8Array(length).fill(97)).length, version * 4 + 17, String(length));
  }
  assert.throws(() => encode(new Uint8Array(2332)), RangeError);
});

test('the penalty', () => {
  // By hand: a blank square has only rows, blocks and one colour.
  const square = dark => Array.from({length: 21}, (_, y) => Array.from({length: 21}, (__, x) => dark(x, y)));
  assert.equal(penalty(square(() => false)), 42 * 19 + 400 * 3 + 100);
  assert.equal(penalty(square((x, y) => (x + y) % 2 === 0)), 0);
  const withFinder = square((x, y) => (x + y) % 2 === 0);
  withFinder[10].splice(0, 7, true, false, true, true, true, false, true);
  assert.ok(penalty(withFinder) >= 40, 'the light side lies in the quiet zone');
});
