import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const {FAULTS, SWITCHES, addFault, buildReport, cleanLine, cleanLog, describeServer, readFaults, room} = require('../FaultRules.js');
const {STRINGS: {en}, translate} = require('../Strings.js');

const NOW = new Date(2027, 0, 1, 9, 5).getTime();
const line = (message, tag = 'ReactNativeJS', level = 'W') => `01-01 09:04:12.123  4321  4330 ${level} ${tag}: ${message}`;
const good = {
  t: (key, values) => translate('en', key, values), now: NOW, version: '3.14.0', language: 'vi', override: 'system',
  phone: {release: '14', api: 34, maker: 'Xiaomi', freeBytes: 3e9, paused: false,
    permissions: {notifications: true, battery: false, overlay: false, readLogs: false, camera: true}},
  saved: {send_clipboard: 'false', sensitive_content: 'skip', server_url: 'https://clip.example.com:9443', server_mode: 'P2S',
    accountKeyId: 'abc', wsIsRunning: 'true', wsConnected: 'lost', wsStatusMessage: '❌ WebSocket closed'},
  faults: [{kind: 'cannotReach', at: NOW - 60000, count: 3}],
  log: [line('Could not change the notification'), line('\'Could not start\', [TypeError: x is not a function]')],
};

test('everything that helps is there, in the order of the specification', () => {
  const report = buildReport(good);
  let at = 0;
  for (const wanted of ['== Version', 'ClipCascade 3.14.0', '2027-01-01 09:05 UTC', '== System', 'Android 14, API 34, xiaomi', '== Language', 'vi (system)',
    '== Settings', 'send_clipboard: off', 'receive_clipboard: on', 'save_password: off', 'sensitive_content: skip', 'pause: off', '== Connection', en['sync.reconnecting'],
    'mode: P2S', 'key: account', 'server: https, on the Internet, another port', '== Last errors', '2027-01-01 09:04 cannotReach (x3)', '== Permissions',
    'Notifications: allowed', 'Runs without battery limits: not allowed', '== Free space', '1 - 10 GB', '== Log of the app, filtered',
    '01-01 09:04:12 W ReactNativeJS: Could not change the notification', 'Could not start (TypeError)']) {
    const next = report.indexOf(wanted, at);
    assert.ok(next >= at, `${wanted}\n${report}`);
    at = next;
  }
  assert.doesNotMatch(report, /undefined|null|NaN|\[object|Storage/);
  assert.match(buildReport({...good, log: null}), /Left out/);
});

test('a secret in any place, in the log too, does not come out', () => {
  const secrets = ['matkhau-hunter2', '482913', '4111 1111 1111 1111', 'AKIAIOSFODNN7EXAMPLE', 'lan.nguyen', 'Điện thoại của Lan', 'clip.nha-lan.vn',
    '192.168.1.57', 'lan@example.com', '/storage/emulated/0/Download/lương tháng 12.pdf', 'content://com.x/báo cáo.pdf', 'ZGF5IGxhIG1vdCBjaHVvaSBiYXNlNjQ=',
    '9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08', 'Pixel của Lan'];
  const plain = buildReport(good); // its own words
  for (const secret of secrets) {
    const planted = {
      ...good,
      version: secret, language: secret, override: secret,
      phone: {release: secret, api: secret, maker: secret, freeBytes: secret, paused: secret, [secret]: secret,
        permissions: {notifications: secret, battery: secret, overlay: secret, readLogs: secret, camera: secret, storage: secret, [secret]: true}},
      saved: {...Object.fromEntries([...Object.keys(SWITCHES), 'sensitive_content', 'server_mode', 'accountKeyId', 'wsIsRunning', 'wsConnected', 'username',
        'file_device_name', 'password'].map(name => [name, secret])), [secret]: 'true',
      server_url: `https://lan:${secret}@${secret}:4567/${secret}?${secret}#${secret}`, wsStatusMessage: `❌ Inbound Error: ${secret}`},
      faults: [{kind: secret, at: NOW, count: 1}, {kind: 'unknown', at: secret, count: 1}, {kind: 'unknown', at: NOW, count: secret}, secret, null,
        {kind: 'encryption', at: NOW, count: 1, [secret]: secret, words: secret}],
      log: [secret, line(secret), line(`Could not start ${secret}`), line(`'Could not start', [Error: ${secret}]`), line(`Not saved: ${secret}`, 'FileSharing'),
        line(`Error setting value for key ${secret}`, 'AsyncStorageBridge', 'E'), line(secret, secret), line(`IOException: ${secret}`, 'ClipCascade'),
        line(`\tat com.example.${secret}(${secret}.kt:1)`, 'ClipCascade'), `01-01 09:04:12.123  4321  4330 W ${secret}`, line(`${secret} TypeError ${secret}`)],
    };
    const report = buildReport(planted);
    for (const other of secrets) assert.ok(!report.includes(other), `${other}\n${report}`);
    for (const word of secret.split(/[^\p{L}\d]+/u).filter(part => part.length > 3 && !plain.includes(part))) {
      assert.ok(!report.includes(word), `${word}\n${report}`);
    }
    assert.match(report, /encryption/);
    assert.match(report, /receive_clipboard: \?/);
  }
});

test('of the log only the known words of the app itself stay', () => {
  assert.equal(cleanLine(line('Connected', 'FileSharing', 'I')), '01-01 09:04:12 I FileSharing: Connected');
  assert.equal(cleanLine(line('A key from a password took 812 ms', 'AccountKey', 'I')), '01-01 09:04:12 I AccountKey: A key from a password took 812 ms');
  assert.equal(cleanLine(line('	at com.clipcascade.files.FileEngine.send(FileEngine.kt:120)', 'FileSharing', 'E')),
    '01-01 09:04:12 E FileSharing:   at com.clipcascade.files.FileEngine.send(FileEngine.kt:120)');
  assert.equal(cleanLine(line('something else')), '01-01 09:04:12 W ReactNativeJS: [...]');
  assert.equal(cleanLine(line('Connected', 'SomeLibrary')), null);
  assert.deepEqual(cleanLog([line('Connected', 'FileSharing'), line('Connected', 'FileSharing'), line('Signed out', 'FileSharing')]).map(text => text.slice(15)),
    ['W FileSharing: Connected', 'W FileSharing: Signed out'].flatMap((text, at) => (at ? [text] : [text, ''])));
  assert.equal(cleanLog(Array.from({length: 900}, (_, n) => line(n % 2 ? 'Connected' : 'No network', 'FileSharing'))).length, 200);
});

test('every message that the app writes is known here', () => {
  const sources = [];
  const look = folder => fs.readdirSync(path.join(root, folder), {withFileTypes: true}).forEach(entry => {
    const name = path.join(folder, entry.name);
    if (entry.isDirectory()) {
      if (!['node_modules', '__tests__', 'jest', 'ios', 'test', 'debug', 'build', 'res', 'assets'].includes(entry.name)) look(name);
    } else if (/\.(js|kt)$/.test(entry.name)) sources.push([name, fs.readFileSync(path.join(root, name), 'utf8')]);
  });
  look('.');
  let found = 0;
  for (const [name, source] of sources) {
    const calls = [...source.matchAll(/console\.(?:warn|info|error|log)\(\s*(['"`])((?:(?!\1).)*)\1/g),
      ...source.matchAll(/\bLog\.[weid]\([\w"]+, (")((?:[^"$]|\$(?!\{)|\$\{[^}]*\})*)"/g)].map(match => match[2]);
    for (const message of calls) {
      if (/measured|\$what: /.test(message)) continue; // only for measuring, switched on by hand
      found += 1;
      // A value in the middle of it is a number, or the message ends there for the report.
      const written = message.replace(/^\$\{unnamed\}/, '3').replace(/^Skipped \$\{\w+\}/, 'Skipped 3').replace(/ took \$\{.*\} ms/, ' took 5 ms')
        .replace(/unsafe \$\{.*?\}/, 'unsafe files');
      assert.doesNotMatch(cleanLine(line(written)) ?? '', /\[\.\.\.\]/, `${name}: ${message}`);
    }
  }
  assert.ok(found > 45, `only ${found} messages were found`);
});

test('the server is described, never named', () => {
  const cases = {
    'http://192.168.1.10:8080': ['http', 'home', 'usual'], 'https://clip.example.com': ['https', 'internet', 'usual'],
    'http://localhost:9000/x': ['http', 'home', 'another'], 'http://172.20.1.1': ['http', 'home', 'usual'], 'http://172.32.1.1': ['http', 'internet', 'usual'],
    'https://[fd00::1]:443': ['https', 'home', 'usual'], 'https://[2001:db8::1]': ['https', 'internet', 'usual'], 'http://may-tinh.local:8080': ['http', 'home', 'usual'],
    'http://may-tinh:8080': ['http', 'home', 'usual'], '': ['?', '?', '?'], 'javascript:1': ['?', '?', '?'],
  };
  for (const [url, wanted] of Object.entries(cases)) assert.deepEqual(describeServer(url), wanted, url);
  assert.deepEqual([0, 5e8, 5e9, 5e10, undefined, 'x'].map(room), ['< 100 MB', '100 MB - 1 GB', '1 - 10 GB', '> 10 GB', '?', '?']);
});

test('the last ten kinds of error, and how often', () => {
  let faults = [];
  for (let n = 0; n < 30; n++) faults = addFault(faults, n % 2 ? 'cannotReach' : 'sendFailed', NOW + n);
  assert.equal(faults.length, 10);
  const more = addFault(addFault(faults, 'cannotReach', NOW + 40), 'cannotReach', NOW + 50);
  assert.deepEqual(more.at(-1), {kind: 'cannotReach', at: NOW + 50, count: 3});
  assert.equal(addFault(more, 'cannotReach', NOW + 2 * 3600000).at(-1).count, 1);
  assert.equal(addFault(more, 'loadingFiles', NOW), more);
  assert.deepEqual(readFaults('x'), []);
});

test('why somebody cannot sign in is known here, each reason that the screens can give', () => {
  const reasons = part => Object.keys(en).filter(key => key.startsWith(`${part}.error.`)).map(key => key.split('.')[2]).filter(reason => reason !== 'missing');
  const [signIn, code] = [reasons('login'), reasons('link')];
  assert.ok(signIn.length > 25 && code.length > 10);
  for (const reason of signIn) for (const way of ['signIn', 'code']) assert.ok(FAULTS.includes(`${way}.${reason}`), `${way}.${reason}`);
  for (const reason of code) assert.ok(FAULTS.includes(`code.${reason}`), reason);
  assert.equal(addFault([], 'signIn.missing', NOW).length, 0);
});
