import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const here = path.dirname(fileURLToPath(import.meta.url));
const {mayBePlain, parseServerAddress} = require('../ServerAddress.js');
const {loginFailureReason, isWorthRetrying, REFUSALS_BEFORE_LOCK_HINT} = require('../LoginErrors.js');
const {STRINGS} = require('../Strings.js');

// LoginSession.js uses `export`, so load it as a module whatever Node version runs this.
const source = fs.readFileSync(path.join(here, '../LoginSession.js'), 'utf8');
const {authenticateSession} = await import(`data:text/javascript,${encodeURIComponent(source)}`);

const HOME = [
  '192.168.1.10:8080', '192.168.1.10', '10.0.2.2:8080', '172.16.0.1', '172.31.255.254', '127.0.0.1:8080', '169.254.7.7',
  '100.64.0.1', '100.127.255.254:8080', // Tailscale
  'localhost:8080', 'my-pc:8080', 'nas.local', 'nas.lan:8080', 'box.home.arpa',
  '[fd00::1]:8080', '[fe80::1]', '[::1]:8080',
];
// Everything here can be on the public internet, also the lookalikes.
const PUBLIC = [
  'clip.example.com', 'clip.example.com:8080', '203.0.113.5', '203.0.113.5:8080', '8.8.8.8:8080',
  '172.15.0.1', '172.32.0.1', '100.63.0.1', '100.128.0.1', '169.253.0.1', '192.169.1.1', '10.1', '134744072', '0x08080808',
  'localhost.example.com', '192.168.1.10.example.com', 'local.example.com:8080', '[2001:db8::1]:8080', '[fec0::1]',
];

test('plain http is assumed only for addresses that stay inside a network', () => {
  for (const typed of HOME) {
    assert.deepEqual(parseServerAddress(typed), {url: `http://${typed}`, plain: ''}, typed);
    assert.deepEqual(parseServerAddress(`http://${typed}`), {url: `http://${typed}`, plain: ''}, typed);
  }
  for (const typed of PUBLIC) {
    assert.deepEqual(parseServerAddress(typed), {url: `https://${typed}`, plain: `http://${typed}`}, typed);
    assert.deepEqual(parseServerAddress(`http://${typed}`), {url: `http://${typed}`, plain: `http://${typed}`}, typed);
  }
  for (const typed of [...HOME, ...PUBLIC]) {
    assert.deepEqual(parseServerAddress(`https://${typed}`), {url: `https://${typed}`, plain: ''}, typed);
  }
  assert.deepEqual(parseServerAddress('clip.example.com:443'), {url: 'https://clip.example.com:443', plain: ''});
});

test('http is offered after https failed only when it could work and protection was not at stake', () => {
  assert.equal(mayBePlain('http://a.example:8080', 'tlsNotSupported'), true);
  assert.equal(mayBePlain('http://a.example', 'tlsNotSupported'), true);
  // Port 443 is closed, port 80 may be open. With a port typed there is only that one.
  assert.equal(mayBePlain('http://a.example/clip', 'refused'), true);
  assert.equal(mayBePlain('http://[2001:db8::1]', 'timeout'), true);
  assert.equal(mayBePlain('http://a.example:8080', 'refused'), false);
  assert.equal(mayBePlain('http://[2001:db8::1]:8080', 'timeout'), false);
  for (const probe of ['tlsUntrusted', 'tlsHostname', 'tlsExpired', 'tlsOther', 'unknownHost', 'offline', 'unreachable', 'ok', undefined]) {
    assert.equal(mayBePlain('http://a.example', probe), false, probe);
  }
});

test('accepts the ways people type a server address', () => {
  const cases = {
    ' 192.168.1.10 ': 'http://192.168.1.10',
    'HTTPS://Clip.Example.com/': 'https://clip.example.com',
    'https://clip.example.com/login': 'https://clip.example.com',
    'https://clip.example.com/login?error': 'https://clip.example.com',
    'https://example.com/Clip/login/': 'https://example.com/Clip',
  };
  for (const [typed, expected] of Object.entries(cases)) assert.equal(parseServerAddress(typed)?.url, expected, typed);
});

test('rejects what cannot be an address', () => {
  for (const typed of ['', '   ', null, 'http://', 'ftp://a.b', 'a b.com', 'http://a:99999', 'http://a:0', 'http://user@host', 'file:///etc']) {
    assert.equal(parseServerAddress(typed), null, String(typed));
  }
});

// Answers the way the real server does: a refusal redirects to /login?error,
// which fetch follows to a 200 page saying "Bad credentials".
const page = (status, body) => ({ok: status >= 200 && status < 300, status, text: async () => body});
const signIn = answers => {
  const calls = [];
  return authenticateSession({
    fetchRequest: async (url, init) => {
      calls.push(`${init.method} ${new URL(url).pathname}`);
      const answer = answers.shift();
      if (answer instanceof Error) throw answer;
      return answer;
    },
    serverUrl: 'http://server',
    username: 'an',
    password: 'hash',
    parseCsrfToken: html => (/csrf=(\w+)/.exec(html) || [])[1] || '',
  }).then(result => ({...result, calls}));
};
const FORM = page(200, 'csrf=abc');

test('the sign-in tells its failures apart', async () => {
  assert.equal((await signIn([FORM, page(200, ''), page(200, 'OK')])).ok, true);
  const reason = async answers => (await signIn(answers)).reason;
  assert.equal(await reason([FORM, page(200, '<div>\n Bad credentials</div>')]), 'credentials');
  assert.equal(await reason([page(200, '<h1>My router</h1>')]), 'notClipCascade');
  assert.equal(await reason([FORM, page(200, ''), page(200, '<html>login</html>')]), 'unverified');
  const missing = await signIn([page(404, '')]);
  assert.deepEqual([missing.reason, missing.status], ['page', 404]);
  const rejected = await signIn([FORM, page(403, '')]);
  assert.deepEqual([rejected.reason, rejected.status], ['submit', 403]);
});

test('a wrong password, a wrong address and a dead network give different advice', () => {
  const advice = new Set([
    loginFailureReason({reason: 'credentials'}),
    loginFailureReason({reason: 'page', status: 404}),
    loginFailureReason({reason: 'network', probe: 'offline'}),
    loginFailureReason({reason: 'network', probe: 'refused'}),
    loginFailureReason({reason: 'network', probe: 'unknownHost'}),
    loginFailureReason({reason: 'network', probe: 'tlsUntrusted'}),
    loginFailureReason({reason: 'submit', status: 429}),
    loginFailureReason({reason: 'page', status: 503}),
  ]);
  assert.equal(advice.size, 8);
  for (const language of ['en', 'vi']) {
    const texts = [...advice].map(reason => STRINGS[language][`login.error.${reason}`]);
    assert.ok(texts.every(Boolean));
    assert.equal(new Set(texts).size, advice.size, 'each has its own sentence');
  }
});

test('repeated refusals explain the server lock, which looks like a wrong password', () => {
  assert.equal(loginFailureReason({reason: 'credentials', refusals: REFUSALS_BEFORE_LOCK_HINT - 1}), 'credentials');
  assert.equal(loginFailureReason({reason: 'credentials', refusals: REFUSALS_BEFORE_LOCK_HINT}), 'maybeLocked');
});

test('a server that says how long sign-in is blocked is believed at once', async () => {
  const blocked = '<div data-refusal="Bad credentials" data-lock-minutes="12" data-i18n="login.locked">Too many wrong tries.</div>';
  const result = await signIn([FORM, page(200, blocked)]);
  assert.deepEqual([result.ok, result.reason, result.minutes], [false, 'locked', 12]);
  assert.equal(loginFailureReason({reason: 'locked', refusals: 99}), 'locked');
  for (const language of ['en', 'vi']) assert.match(STRINGS[language]['login.error.locked'], /\{minutes\}/);
});

test('only a failed connection is tried again', () => {
  assert.equal(isWorthRetrying({reason: 'network'}), true);
  for (const reason of ['credentials', 'page', 'submit', 'unverified', 'notClipCascade', 'encryptionKey']) {
    assert.equal(isWorthRetrying({reason}), false, reason);
  }
});

test('every possible reason has a sentence in both languages', () => {
  const inputs = [
    {}, {reason: 'credentials'}, {reason: 'credentials', refusals: 99}, {reason: 'network'}, {reason: 'network', probe: 'ok'},
    ...['unknownHost', 'refused', 'timeout', 'offline', 'tlsUntrusted', 'tlsHostname', 'tlsExpired', 'tlsNotSupported', 'tlsOther']
      .map(probe => ({reason: 'network', probe})),
    ...[400, 401, 403, 404, 429, 500, 502].flatMap(status => [{reason: 'page', status}, {reason: 'submit', status}]),
    ...['address', 'missing', 'notClipCascade', 'unverified', 'encryptionKey', 'limit', 'locked'].map(reason => ({reason})),
  ];
  for (const input of inputs) {
    const key = `login.error.${loginFailureReason(input)}`;
    assert.ok(STRINGS.en[key] && STRINGS.vi[key], key);
  }
});
