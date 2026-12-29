import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const web = path.join(root, '../../ClipCascade_Server/ClipCascade_Backend/src/main/resources/static/assets/js');
const rules = require('../ShareRules.js');
const core = require('../share/share-core.js');
const {STRINGS, translate} = require('../Strings.js');
const t = (key, params) => translate('vi', key, params);
const server = 'https://clip.example.com';
const id = 'A'.repeat(22);
const secret = 'B'.repeat(43);

test('the protocol and the QR codes are the same files as on the web page', () => {
  for (const name of ['share-core.js', 'qr.js']) {
    assert.equal(fs.readFileSync(path.join(root, 'share', name), 'utf8'), fs.readFileSync(path.join(web, name), 'utf8'), name);
  }
});

test('the QR code matches the drawings of another library', () => {
  const {encode} = require('../share/qr.js');
  const {matrices} = JSON.parse(fs.readFileSync(path.join(root, '../../ClipCascade_Desktop/src/tests/qr_fixtures.json'), 'utf8'));
  for (const {text, mask, version, rows} of matrices) {
    const expected = rows.split(/\s+/).map(row => BigInt(`0x${row}`).toString(2).padStart(version * 4 + 17, '0'));
    assert.deepEqual(encode(core.internals.utf8(text), mask).map(row => row.map(Number).join('')), expected);
  }
});

test('a scanned code says what it is for', () => {
  const read = text => rules.readScanned(text, server);
  const own = read(`${server}/share#1,${id},${secret}`);
  assert.equal(own.kind, 'own');
  assert.equal(own.join.id, id);
  assert.equal(own.join.secret.length, 32);
  assert.equal(read(`https://CLIP.example.com/share#1,${id},${secret}`).kind, 'own');
  assert.deepEqual([read(`http://192.168.1.5:8080/share#1,${id},${secret}`)].map(({kind, server: where}) => [kind, where]), [['other', 'http://192.168.1.5:8080']]);
  assert.equal(read(`http://clip.example.com/share#1,${id},${secret}`).kind, 'other', 'not protected, so not the same');
  assert.deepEqual(read(`${server}/link#1,${id},${secret}`), {kind: 'signIn'});
  for (const text of [
    '', 'https://example.org', `#1,${id},${secret}`, `${server}/share#2,${id},${secret}`, `${server}/share#1,${id}`,
    // Addresses that could be read in two ways.
    `https://clip.example.com@evil.example/share#1,${id},${secret}`, `https://cliр.example.com/share#1,${id},${secret}`,
    `https://clip.example.com%2f.evil.example/share#1,${id},${secret}`,
  ]) assert.deepEqual(read(text), {kind: 'foreign'}, text);
});

test('only a server that says so offers sharing', () => {
  assert.deepEqual(rules.readShareInfo('{"version":1,"enabled":true,"stunUrl":"stun:a:1"}'), {stunUrl: 'stun:a:1'});
  assert.deepEqual(rules.readShareInfo('{"version":1,"enabled":true}'), {stunUrl: ''});
  for (const text of ['{"version":1,"enabled":false,"stunUrl":""}', '{"version":2,"enabled":true}', '{"version":1,"enabled":"true"}', '<html>', 'null', '7', '']) {
    assert.equal(rules.readShareInfo(text), null, text);
  }
});

test('only a plain web address gets a button', () => {
  assert.equal(rules.webHost(' https://Example.org/a?b=1#c '), 'example.org');
  assert.equal(rules.webHost('http://192.168.1.5:8080'), '192.168.1.5:8080');
  for (const text of ['example.org', 'see https://example.org', 'https://a.example b', 'javascript:alert(1)', 'https://google.com@evil.example/',
    'https://google.com\\@evil.example/', 'https://gооgle.com', 'intent://x#Intent;end', 'https://', 'file:///sdcard/a']) {
    assert.equal(rules.webHost(text), null, text);
  }
});

const both = (key, params) => ['en', 'vi'].map(language => {
  const text = translate(language, key, params);
  assert.notEqual(text, key);
  assert.doesNotMatch(text, /[{}]/, key);
  return text;
});

test('every way it can end has a sentence of its own', () => {
  const source = fs.readFileSync(path.join(root, 'share/share-core.js'), 'utf8');
  const [, listed] = /\/\*\* Reasons: ([^*]+)\. \*\//.exec(source);
  const reasons = listed.split(', ');
  assert.equal(reasons.length, 14);
  const said = new Set();
  for (const reason of reasons) {
    for (const role of ['host', 'guest']) {
      const problem = rules.startProblem({reason, minutes: 3}, {role, other: role === 'guest' ? {name: 'x'} : null});
      const text = problem ? both(problem.key, problem.params)[1] : ['Heading', 'Body'].map(part => both(rules.endKey(reason, part))[1]).join(' ');
      said.add(text);
    }
  }
  assert.equal(said.size, reasons.length + 1, 'waiting alone and being connected are two ways to lose the server');
  assert.ok(both(rules.endKey('something new', 'Heading'))[1]);
  for (const why of ['left', 'silent', 'broken']) both(rules.noticeKey(why));
});

test('every step and end of a transfer has its sentence', () => {
  const say = transfer => rules.outcomeKey({by: null, reason: null, ...transfer});
  const said = [];
  for (const direction of ['in', 'out']) {
    assert.equal(say({direction, status: 'moving'}), null);
    for (const status of ['offered', 'finishing', 'done']) said.push(say({direction, status}));
    for (const by of ['me', 'them']) {
      for (const status of ['declined', 'cancelled']) said.push(say({direction, status, by}));
      for (const reason of ['error', 'space']) said.push(say({direction, status: 'failed', by, reason}));
    }
    for (const reason of ['interrupted', 'ended', 'changed']) said.push(say({direction, status: 'failed', by: 'me', reason}));
  }
  for (const key of said) both(key, {folder: 'x'});
  assert.equal(new Set(said).size, 18);
  assert.equal(rules.toneOf({status: 'done'}), 'ok');
  assert.equal(rules.toneOf({status: 'failed'}), 'danger');
  assert.equal(rules.toneOf({status: 'cancelled'}), 'muted');
});

test('what cannot be sent is explained, and other errors are not hidden', () => {
  const keys = ['tooManyFiles', 'busy', 'overLimit', 'tooLong', 'notReady', 'empty'].map(reason => {
    const {key, params} = rules.problemWith(new core.ShareProblem(reason, {left: 5}));
    both(key, {...params, left: '5 KB'});
    return key;
  });
  assert.equal(new Set(keys).size, 5);
  assert.throws(() => rules.problemWith(new TypeError('a mistake')), TypeError);
});

test('progress in words and numbers', () => {
  const transfer = {moved: 25_000_000, total: 100_000_000};
  assert.equal(rules.progressText({transfer, speed: 0}, t, 'vi'), '25,0 MB trên 100 MB');
  assert.equal(rules.progressText({transfer, speed: 5_200_000}, t, 'vi'), '25,0 MB trên 100 MB · 5,2 MB/s');
  assert.equal(rules.percentOf(transfer), 25);
  assert.equal(rules.percentOf({moved: 0, total: 0}), 0);
  assert.match(rules.clockText(new Date(2026, 0, 2, 7, 5).getTime()), /^07:05$/);
  assert.equal(rules.describeFiles([{name: 'a.txt'}], t), 'a.txt');
  assert.equal(rules.describeFiles([{}, {}], t), '2 tệp');
});

test('all words of the tab are used', () => {
  const sources = ['.', 'screens'].flatMap(folder => fs.readdirSync(path.join(root, folder)).filter(name => name.endsWith('.js') && name !== 'Strings.js')
    .map(name => fs.readFileSync(path.join(root, folder, name), 'utf8'))).join('\n');
  const unused = Object.keys(STRINGS.en).filter(key => /^pair\.(?!end\.)/.test(key)).map(key => key.replace(/\.(one|other)$/, ''))
    .filter(key => !sources.includes(`'${key}'`) && !sources.includes(`"${key}"`) && !['pair.noRoom', 'pair.full', 'pair.crowded', 'pair.expired'].includes(key));
  assert.deepEqual(unused, []);
});
