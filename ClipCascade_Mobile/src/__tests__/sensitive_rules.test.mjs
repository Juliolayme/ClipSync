import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {findSensitive, findSensitiveOnPicture} = require('../SensitiveRules.js');
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const read = name => fs.readFileSync(path.join(root, name), 'utf8');

test('the app packs the rules that both apps share', () => {
  assert.equal(read('assets/sensitive_rules.json'), read('../../docs/v1/sensitive_rules.json'));
});

test('every shared example', () => {
  const {cases} = JSON.parse(read('../../docs/v1/sensitive_vectors.json'));
  assert.ok(cases.length > 100);
  for (const {kind, text, parts, pad_to, what} of cases) {
    const whole = text ?? parts.join('');
    assert.equal(findSensitive(pad_to ? whole.padEnd(pad_to, 'x') : whole), kind, what ?? text);
  }
});

test('a long text of a picture is looked at from its beginning to its end', () => {
  const lines = (count, with_ = 'Một dòng bình thường của trang này') => Array.from({length: count}, (_, row) => `${with_} ${row}`).join('\n');
  const code = 'Mã OTP của bạn là 482913';
  for (const text of [`${lines(150)}\n${code}`, `${code}\n${lines(300)}`, `${lines(150)}\n4111 1111 1111 1111\n${lines(150)}`]) {
    assert.ok(text.length > 4000);
    assert.equal(findSensitive(text), null); // For a copy it stays as it was.
    assert.ok(findSensitiveOnPicture(text), text.slice(0, 30));
  }
  // Wherever a part may end.
  for (let before = 3900; before < 4100; before += 7) assert.equal(findSensitiveOnPicture(`${'chữ '.repeat(before / 4)}\n${code}\n${lines(200)}`), 'otp', String(before));
  for (const text of [lines(900), 'x'.repeat(20000), ' '.repeat(9000), '', lines(1)]) assert.equal(findSensitiveOnPicture(text), null);
});

test('a text made to be slow is not', () => {
  const since = performance.now();
  for (const text of ['otp '.repeat(1000), '4 '.repeat(2000), 'sk-'.repeat(1333), 'eyJ'.repeat(1333), '1234-'.repeat(800), ' '.repeat(4000), `ma xac thuc ${'a1'.repeat(1990)}`]) {
    findSensitive(text);
  }
  assert.ok(performance.now() - since < 1000, `${performance.now() - since} ms`);
});
