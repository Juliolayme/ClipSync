import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {ENDS, linkEndKey, parseLinkCode} = require('../LinkCode.js');
const {STRINGS} = require('../Strings.js');
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

const ID = 'yMnKy8zNzs_Q0dLT1NXW1w';
const SECRET = 'AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8';
const opened = (address, rest = `1,${ID},${SECRET}`) => `clipcascade://link?u=${encodeURIComponent(address)}#${rest}`;
const urls = text => parseLinkCode(text)?.addresses.map(address => address.url);

test('reads the code, both scanned and opened from the page', () => {
  const {code, id, secret} = JSON.parse(fs.readFileSync(path.join(root, '../../docs/v1/link_vectors.json'), 'utf8'));
  const expected = {
    addresses: [{url: 'http://192.168.1.5:8080', plain: ''}, {url: 'http://100.101.102.103:8080', plain: ''}],
    id,
    secret,
  };
  assert.deepEqual(parseLinkCode(code), expected);
  assert.deepEqual(parseLinkCode(` ${code}\n`), expected);
  const [front, fragment] = code.split('#');
  assert.deepEqual(parseLinkCode(opened(front.replace(/\/link$/, ''), fragment)), expected);
});

test('other hosts keep the scheme, the port and the path of the server', () => {
  assert.deepEqual(urls(opened('https://clip.example.com/clip/', `1,${ID},${SECRET},10.0.0.2`)),
    ['https://clip.example.com/clip', 'https://10.0.0.2/clip']);
  assert.deepEqual(urls(opened('http://10.0.0.1:80', `1,${ID},${SECRET},10.0.0.1,10.0.0.2,10.0.0.3`)),
    ['http://10.0.0.1:80', 'http://10.0.0.2:80', 'http://10.0.0.3:80']);
});

test('http:// on the internet is marked, for every address', () => {
  assert.deepEqual(parseLinkCode(opened('http://192.168.1.5:8080', `1,${ID},${SECRET},203.0.113.5`)).addresses, [
    {url: 'http://192.168.1.5:8080', plain: ''},
    {url: 'http://203.0.113.5:8080', plain: 'http://203.0.113.5:8080'},
  ]);
});

test('anything but a complete code is refused', () => {
  const good = 'http://192.168.1.5:8080';
  assert.ok(parseLinkCode(opened(good)));
  for (const text of [
    null, undefined, '', 'xin chào', good, `${good}/link`, 'clipcascade://link', 'clipcascade://link#', opened(good, ''),
    opened(good, `2,${ID},${SECRET}`), opened(good, `1,${ID}`), opened(good, `1,${ID.slice(1)},${SECRET}`),
    opened(good, `1,${ID},${SECRET}A`), opened(good, `1,${ID.slice(1)}/,${SECRET}`), opened(good, `1,../../../../../../logout,${SECRET}`),
    opened(good, `1,${ID},${SECRET},1.2.3.4,1.2.3.5,1.2.3.6,1.2.3.7`), opened(good, `1,${ID},${SECRET},`),
    ...['evil.example', '1.2.3', '1.2.3.4.5', '256.1.1.1', '010.0.0.1', '1.2.3.4:80', '1.2.3.4.', '[::1]']
      .map(host => opened(good, `1,${ID},${SECRET},${host}`)),
    `clipcascade://link?u=%E0%A4%A#1,${ID},${SECRET}`, `clipcascade://link?u=${good}&u=http://evil.example#1,${ID},${SECRET}`,
    `clipcascade://other?u=${good}#1,${ID},${SECRET}`, `javascript://x/link#1,${ID},${SECRET}`,
    opened(`${good}/${'a'.repeat(3000)}`),
  ]) assert.equal(parseLinkCode(text), null, String(text).slice(0, 200));
});

test('an address that could be read in two ways is refused', () => {
  for (const address of [
    'evil.example\\.local', 'http://evil.example\\.local', 'http://192.168.1.5@evil.example', 'http://a:b@192.168.1.5',
    'http://192.168.1.5:8080?x=/link', 'http://192.168.1.5#x', 'http://192.168.1.5 .evil.example', 'http://192.168.1.5\n',
    'http://аррle.com', 'http://192.168.1.5\u200b', 'http://\u202e192.168.1.5', 'http://evil.example%2f.local', 'http://192.168.1.5:99999',
    'ftp://192.168.1.5', '192.168.1.5:8080', 'http://', 'http:///x', '//192.168.1.5', 'file:///sdcard', 'http://192.168.1.5//evil.example',
  ]) assert.equal(parseLinkCode(opened(address)), null, address);
});

test('every way it can end has its own sentence in both languages', () => {
  const session = fs.readFileSync(path.join(root, 'LinkSession.js'), 'utf8');
  const app = fs.readFileSync(path.join(root, 'App.js'), 'utf8');
  const used = [
    ...[...session.matchAll(/new Ended\(([^;]+)\);/g)].flatMap(match => [...match[1].matchAll(/'(\w+)'/g)].map(found => found[1])),
    ...[...session.matchAll(/\? '(unreach\w+)' : '(unreach\w+)'/g)].flatMap(match => match.slice(1)),
    'offline', 'tlsUntrusted', 'tlsHostname', 'tlsExpired', 'tlsOther', 'unverified', 'unknown', 'incomplete',
    ...['olderCode', 'replacedKey'].filter(reason => app.includes(`return {reason: '${reason}'}`)),
  ].filter(reason => !['cancelled', 'silent'].includes(reason));
  assert.match(app, /reason: 'incomplete'/);
  for (const reason of ENDS) assert.ok(used.includes(reason), `${reason} is never used`);
  const keys = [...new Set(used)].map(linkEndKey);
  for (const language of ['en', 'vi']) {
    const sentences = keys.map(key => STRINGS[language][key]);
    assert.ok(sentences.every(Boolean), `${language}: ${keys.filter(key => !STRINGS[language][key])}`);
    assert.equal(new Set(sentences).size, keys.length);
  }
});
