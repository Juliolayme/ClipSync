import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {cleanLink, isLink} = require('../LinkCleaner.js');
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const shared = fs.readFileSync(path.join(root, '../../docs/v1/link_cleaner.json'), 'utf8');

test('the app packs the rules that all devices share', () => {
  assert.equal(fs.readFileSync(path.join(root, 'assets/link_cleaner.json'), 'utf8'), shared);
});

test('every shared case', () => {
  const {cases} = JSON.parse(shared);
  assert.ok(cases.length > 10);
  for (const {in: link, out} of cases) {
    const found = cleanLink(link);
    assert.equal(found.result === 'clean' ? found.after : null, out, link);
    if (out === null) assert.equal(found.after, link.trim(), 'and nothing is changed');
  }
});

test('all that stays is byte for byte the same', () => {
  const clean = (link, after, removed) => assert.deepEqual(cleanLink(link), {result: 'clean', before: link.trim(), after, removed});
  clean('HTTPS://WWW.YouTube.com./watch?v=A%c3&Si=2&&x=%zz&=1#utm_source=a?si=3', 'HTTPS://WWW.YouTube.com./watch?v=A%c3&&x=%zz&=1#utm_source=a?si=3', ['Si=2']);
  clean('https://example.com/?utm_id=1&&', 'https://example.com/', ['utm_id=1']);
  clean('https://example.com?utm_id=1#', 'https://example.com#', ['utm_id=1']);
  clean('https://example.com/đường?tên=Đà&utm_x=ờ\n', 'https://example.com/đường?tên=Đà', ['utm_x=ờ']);
  clean('https://m.facebook.com/p?__cft__[0]=a&__tn__=b&id=3&fbclid=c&utm_a=1&utm_a=1', 'https://m.facebook.com/p?id=3',
    ['__cft__[0]=a', '__tn__=b', 'fbclid=c', 'utm_a=1', 'utm_a=1']);
});

test('says why a link stays as it is', () => {
  assert.equal(cleanLink('https://example.com/a').result, 'nothing');
  assert.equal(cleanLink('https://example.com/a?id=1&xutm_a=1&utm=1').result, 'nothing');
  assert.equal(cleanLink('https://example.com/a?utm_source=1&X%2DAmz-Date=1').result, 'signed');
  assert.equal(cleanLink('https://example.com/?utm_source=1#access_token=2').result, 'signed');
  assert.equal(cleanLink('https://me:secret@example.com/?utm_source=1').result, 'signed');
  assert.equal(cleanLink('two https://a.b https://c.d').result, 'none');
});

test('only one whole web address is offered for cleaning', () => {
  for (const link of ['https://a.b', ' http://a.b/?c \n', 'https://a.b/ờ']) assert.ok(isLink(link), link);
  for (const text of ['', 'a.b', 'https://', 'https:///a', 'see https://a.b', 'https://a.b and more', 'mailto:a@b.c', 'https://a.b\nhttps://c.d']) {
    assert.ok(!isLink(text), text);
  }
});

test('a very long address does not take long', () => {
  const since = performance.now();
  cleanLink(`https://a.b/?${'utm_a=1&'.repeat(5000)}x=1`);
  cleanLink(`https://${'a'.repeat(100000)} x`);
  assert.ok(performance.now() - since < 1000);
});
