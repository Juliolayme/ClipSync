import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {findSensitive} = require('../SensitiveRules.js');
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

test('a text made to be slow is not', () => {
  const since = performance.now();
  for (const text of ['otp '.repeat(1000), '4 '.repeat(2000), 'sk-'.repeat(1333), 'eyJ'.repeat(1333), '1234-'.repeat(800), ' '.repeat(4000), `ma xac thuc ${'a1'.repeat(1990)}`]) {
    findSensitive(text);
  }
  assert.ok(performance.now() - since < 1000, `${performance.now() - since} ms`);
});
