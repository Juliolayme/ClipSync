// Signing in, a new password and moving an account (docs/v1/KEYS.md, sections 6 to 8), against the stand-in server that
// the desktop's tests use as well. It needs Python with pycryptodome; the workflow of the app insists on it.
import test from 'node:test';
import assert from 'node:assert/strict';
import {spawn, spawnSync} from 'node:child_process';
import http from 'node:http';
import path from 'node:path';
import readline from 'node:readline';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {AccountServer, areSettings, isKeyId, verdict} = require('../AccountServer.js');
const {Move, Secrets, checkFields, isEasyToMistype, isReadableByOthers, signInToAccount} = require('../AccountSignIn.js');
const {noteOf, noted} = require('../AccountNotes.js');
const {accountKey, keyIdOf, b64u} = require('../jest/account-key.js');
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const vectors = require(path.join(root, 'docs/v1/keys_vectors.json'));

const python = process.env.PYTHON || 'python3';
const missing = spawnSync(python, ['-c', 'import Crypto']).status !== 0;
if (missing && process.env.NEEDS_KEY_SERVER) throw new Error('No Python with pycryptodome');
const skip = missing && 'no Python with pycryptodome';

/* The stand-in server: one line of Python after the other, each answers with one line of JSON. */

const LOOP = `
import copy, json, sys
sys.path.insert(0, ${JSON.stringify(path.join(root, 'ClipCascade_Desktop/src/tests'))})
import keys_reference as ref
from fake_key_server import FakeKeyServer
server = FakeKeyServer().start()
print(json.dumps(server.url), flush=True)
for line in sys.stdin:
    code = json.loads(line)
    try:
        value = eval(code)
    except SyntaxError:
        value = exec(code)
    print(json.dumps(value, default=str), flush=True)
`;

const running = new Set();
test.after(() => running.forEach(process => process.kill()));

async function startServer() {
  const process = spawn(python, ['-c', LOOP], {stdio: ['pipe', 'pipe', 'inherit']});
  running.add(process);
  const lines = readline.createInterface({input: process.stdout})[Symbol.asyncIterator]();
  const url = JSON.parse((await lines.next()).value);
  let turn = Promise.resolve();
  const run = code => (turn = turn.then(async () => {
    process.stdin.write(`${JSON.stringify(code)}\n`);
    return JSON.parse((await lines.next()).value);
  }));
  return {url, run, add: (name, password, v) => run(`server.add(${JSON.stringify(name)}, ${JSON.stringify(password)}, v=${v})`)};
}

/* A phone without screens. */

const fastForm = password => createHash('sha3-512').update(password).digest('hex');

class Phone {
  constructor(server) {
    this.server = server;
    this.saved = {};
    this.notes = '{}';
    this.asked = [];
    this.says = {};
    this.cookies = new Map();
    this.native = accountKey(() => this.saved, (...args) => this.request(...args));
  }

  request(method, url, headers, body) {
    return new Promise((resolve, reject) => {
      const request = http.request(url, {
        method, headers: {...headers, ...(body !== null && {'Content-Type': 'application/json'}), Cookie: [...this.cookies].map(pair => pair.join('=')).join('; ')},
      }, async response => {
        for (const cookie of response.headers['set-cookie'] ?? []) this.cookies.set(...cookie.split(';')[0].split('='));
        let text = '';
        for await (const part of response) text += part;
        resolve({status: response.statusCode, location: response.headers.location ?? null, body: text});
      });
      request.on('error', reject);
      request.end(body);
    });
  }

  at(url = this.server.url) {
    return new AccountServer(url, (...args) => this.request(...args));
  }

  // LoginSession.js, without following redirects.
  async signInWith(username, password) {
    const page = await this.request('GET', `${this.server.url}/login`, {}, null);
    const form = new URLSearchParams({username, password, _csrf: /_csrf" value="(\w+)"/.exec(page.body)[1]});
    const answer = await new Promise((resolve, reject) => {
      const request = http.request(`${this.server.url}/login`, {
        method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded', Cookie: `JSESSIONID=${this.cookies.get('JSESSIONID')}`},
      }, response => {
        for (const cookie of response.headers['set-cookie'] ?? []) this.cookies.set(...cookie.split(';')[0].split('='));
        response.resume();
        resolve(response);
      });
      request.on('error', reject);
      request.end(form.toString());
    });
    if (/\/login\?error/.test(answer.headers.location)) return {ok: false, reason: 'credentials'};
    return {ok: answer.statusCode === 302};
  }

  async signIn(username, password, {again = {}, remembered = ''} = {}) {
    this.cookies.clear(); // As App.js does.
    const secrets = new Secrets(this.native);
    const ask = name => async (...args) => {
      this.asked.push(name);
      const say = this.says[name];
      return typeof say === 'function' ? say(...args, secrets) : say ?? false;
    };
    const result = await signInToAccount({
      server: this.at(), username, password, rememberedForm: remembered, note: noteOf(this.notes, username), answers: again, secrets,
      native: this.native, signIn: form => this.signInWith(username, form), fastForm,
      questions: {older: ask('older'), unprotected: ask('unprotected'), newPassword: ask('newPassword'), newKey: ask('newKey')},
    });
    if (result.v) {
      if (result.v === 2) await this.native.keep(result.id);
      this.notes = noted(this.notes, {username, v: result.v, address: this.server.url, keyId: result.keyId});
    }
    secrets.forget();
    assert.equal(this.native.all.size, 0, 'nothing of the passwords is left');
    return result;
  }

  async verdict() {
    return verdict(this.saved.accountKeyId ?? '', await this.at().protection());
  }

  move(username) {
    const secrets = new Secrets(this.native);
    return new Move({
      server: this.at(), username, native: this.native, secrets, fastForm,
      finish: password => signInToAccount({
        server: this.at(), username, password, hasMoved: true, note: noteOf(this.notes, username), answers: {}, secrets, native: this.native,
        signIn: form => this.signInWith(username, form), fastForm, questions: {},
      }),
    });
  }
}

const OLD = 'mat khau cu';
const NEW = 'mật khẩu Của Lan 1';
const account = name => `{key: value for key, value in server.accounts[${JSON.stringify(name)}].items() if key in ("keyId", "salt")}`;

test('settings and names of keys are taken only in their one form', () => {
  for (const {name, salt, rounds} of vectors.refusedSettings) assert.equal(areSettings({salt, rounds}), false, name);
  for (const {salt, rounds} of vectors.passwords) assert.equal(areSettings({salt, rounds}), true);
  assert.equal(isKeyId(vectors.keyId), true);
  for (const bad of [null, 7, '', 'Nwix7FSfz7', 'Nwix7FSfz75', 'Nwix7FSfz74=', 'Nwix7FSfz+4']) assert.equal(isKeyId(bad), false, bad);
});

test('the stand-in for the phone works out the numbers of the vectors', async () => {
  const native = accountKey(() => ({}));
  const [one] = vectors.passwords;
  const made = JSON.parse(await native.stretch(Buffer.from(one.password).toString('base64'), one.salt, one.rounds));
  assert.equal(made.proof, one.proof);
  assert.equal(await native.openBox(made.id, vectors.keyId, one.wrapped), true);
  assert.equal(b64u(keyIdOf(native.all.get(made.id).key)), vectors.keyId);
});

test('what the fields say about a new password', async () => {
  const native = accountKey(() => ({}));
  const say = (current, next, repeated = next) => checkFields({current, next, repeated}, native);
  assert.equal(await say(OLD, NEW), null);
  assert.deepEqual(await say('', NEW), {field: 'current', error: 'missing'});
  assert.deepEqual(await say(OLD, NEW, `${NEW} `), {field: 'repeated', error: 'different'});
  assert.deepEqual(await say(NEW.normalize('NFD'), NEW), {field: 'next', error: 'same'});
  assert.deepEqual(await checkFields({next: OLD, repeated: OLD}, native, OLD), {field: 'next', error: 'same'});
  for (const {password, refused, warned} of vectors.newPasswords) {
    assert.deepEqual(await say(OLD, password), refused && {field: 'next', error: refused}, password);
    if (!refused) assert.equal(await isEasyToMistype(password, native), warned, password);
  }
});

test('addresses where somebody on the way can answer for the server', () => {
  for (const one of ['http://192.168.1.10:8080', 'http://clip.lan', 'http://localhost.example.com', 'http://127.0.0.1.example.com', 'HTTP://10.0.0.1']) assert.ok(isReadableByOthers(one), one);
  for (const one of ['https://clip.example.com', 'http://localhost:8080', 'http://localhost', 'http://127.0.0.1:80', 'http://[::1]:8080']) assert.ok(!isReadableByOthers(one), one);
});

test('notes survive, count replaced keys for each address, and forget names of the older way first', () => {
  const keyId = number => `Nwix7FSf${String(number).padStart(3, '0')}`;
  let notes = noted('not json', {username: 'lan', v: 1, address: 'a'});
  assert.deepEqual(JSON.parse(notes), {lan: {v: 1}});
  notes = noted(notes, {username: 'lan', v: 2, address: 'a', keyId: keyId(1)});
  notes = noted(notes, {username: 'lan', v: 2, address: 'b', keyId: keyId(2)});
  assert.deepEqual(noteOf(notes, 'lan').replaced, []); // Another server with the same name.
  notes = noted(notes, {username: 'lan', v: 2, address: 'a', keyId: keyId(3)});
  assert.deepEqual(noteOf(notes, 'lan').replaced, [keyId(1)]);
  notes = noted(notes, {username: 'lan', v: 1, address: 'a'}); // The highest one stays, and so do the keys.
  assert.equal(noteOf(notes, 'lan').v, 2);
  for (let number = 4; number < 40; number++) notes = noted(notes, {username: 'lan', v: 2, address: 'a', keyId: keyId(number)});
  assert.equal(noteOf(notes, 'lan').replaced.length, 20);
  assert.equal(noteOf(notes, 'lan').replaced.at(-1), keyId(38));
  for (let number = 0; number < 120; number++) notes = noted(notes, {username: `name ${number}`, v: 1, address: 'a'});
  assert.equal(Object.keys(JSON.parse(notes)).length, 100);
  assert.equal(noteOf(notes, 'lan').v, 2);
  assert.equal(noteOf(notes, 'name 0'), null);
  assert.equal(noteOf(noted(notes, {username: '__proto__', v: 2, address: 'a', keyId: keyId(1)}), '__proto__').v, 2);
  assert.equal(noteOf(notes, 'toString'), null);
});

test('what counts as an answer of this server', async () => {
  const at = (base, ...answers) => new AccountServer(base, async (method, url) => {
    const answer = answers.shift();
    if (!answer) throw new Error(`asked for ${url}`);
    return {status: 200, location: null, body: '', ...answer};
  });
  const form = {body: '<form><input type="hidden" name="_csrf" value="a"/></form>'};
  const base = 'http://192.168.1.10:8080';
  const refuses = async (reason, ...answers) => assert.rejects(at(base, ...answers).parameters('lan'), error => error.reason === reason, reason);
  assert.deepEqual(await at(base, {body: '{"v":1}'}).parameters('lan'), {v: 1});
  assert.deepEqual(await at(base, {status: 302, location: `${base}/login`}, form).parameters('lan'), {v: 1});
  assert.deepEqual(await at(base, {status: 302, location: '/login;jsessionid=1'}, form).parameters('lan'), {v: 1});
  assert.deepEqual(await at(`${base}/clip`, {status: 303, location: `${base}/clip/login`}, form).parameters('lan'), {v: 1});
  assert.deepEqual(await at('http://clip.example.com', {status: 301, location: 'https://clip.example.com/sign-in-parameters?username=lan'}).parameters('lan'), {address: 'https://clip.example.com'});
  assert.deepEqual(await at('http://clip.example.com:81/a', {status: 301, location: 'https://CLIP.example.com:81/a/sign-in-parameters'}).parameters('lan'), {address: 'https://clip.example.com:81/a'});
  // An older server behind a proxy with https:// that it does not know of. Nothing is asked without https://.
  const behind = {status: 302, location: 'http://clip.example.com/login'};
  assert.deepEqual(await at('https://clip.example.com', behind, form).parameters('lan'), {v: 1});
  assert.equal(await at('https://clip.example.com', behind, {body: '{"mode":"P2S"}'}).protection(), 'older');
  assert.equal(await at('https://clip.example.com', behind, behind).protection(), 'signedOut');
  assert.equal(await at('https://clip.example.com', {...behind, location: 'http://hotel.example/login'}).protection(), 'unknown');
  const withoutPort = {status: 302, location: 'http://192.168.1.10/login'}; // nginx with "Host $host"
  assert.equal(await at(base, withoutPort, {body: '{"mode":"P2S"}'}).protection(), 'older');
  assert.equal(await at(base, withoutPort, withoutPort).protection(), 'signedOut');
  await refuses('askedTooOften', {status: 429, body: '{"reason":"wait","minutes":1}'});
  await refuses('network');
  await refuses('page', {status: 502, body: '<html>'});
  await refuses('page', {status: 404, body: '{"status":404}'});
  await refuses('page', {body: '<html>Hotel</html>'});
  await refuses('page', {body: '{"v":3}'});
  await refuses('page', {body: '{"v":"1"}'});
  await refuses('page', {body: '[1]'});
  for (const {salt, rounds} of vectors.refusedSettings) await refuses('page', {body: JSON.stringify({v: 2, salt, rounds})});
  // Somewhere else, or without the form.
  await refuses('page', {status: 302, location: 'http://hotel.example/login'}, form);
  await refuses('page', {status: 302, location: 'http://192.168.1.10/login'}, form);
  await refuses('page', {status: 302, location: '//hotel.example/login'}, form);
  await refuses('page', {status: 302, location: `${base}/welcome`}, form);
  await refuses('page', {status: 302, location: `${base}/login`}, {body: '<h1>Router</h1>'});
  await refuses('page', {status: 302, location: `${base}/login`}, {...form, status: 503});
  await refuses('page', {status: 302, location: 'https://hotel.example/sign-in-parameters'});
});

test('what an answer means for the login that this phone has', () => {
  for (const [keyId, answer, meaning] of [
    ['', {v: 1, keyId: null}, 'go'], ['A', {v: 1, keyId: null}, 'changed'], ['', {v: 2, keyId: 'A'}, 'changed'], ['', {v: 2, keyId: null}, 'changed'],
    ['A', {v: 2, keyId: 'A'}, 'go'], ['A', {v: 2, keyId: 'B'}, 'changed'], ['A', {v: 2, keyId: null}, 'changed'],
    ['', 'older', 'go'], ['A', 'older', 'olderServer'], ['', 'signedOut', 'signedOut'], ['A', 'signedOut', 'signedOut'], ['', 'unknown', 'unknown'], ['A', 'unknown', 'unknown'],
  ]) assert.equal(verdict(keyId, answer), meaning, `${keyId} ${JSON.stringify(answer)}`);
});

test('an account that has not moved signs in as before, after a question', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', OLD, 1);
  const phone = new Phone(server);
  assert.deepEqual(await phone.signIn('lan', OLD), {v: 1});
  assert.deepEqual(phone.asked, []); // 127.0.0.1
  assert.deepEqual(await server.run('server.passwords_seen'), [fastForm(OLD)]);
  assert.equal(await phone.verdict(), 'go');
  assert.equal(noteOf(phone.notes, 'lan').v, 1);
});

test('the question on http:// comes before anything is sent, once, and only without a note', async () => {
  const sent = [];
  const go = (says, note = null, answers = {}) => signInToAccount({
    server: new AccountServer('http://192.168.1.10:8080', async () => ({status: 200, body: '{"v":1}'})),
    username: 'lan', password: OLD, note, answers, secrets: new Secrets({}), native: {}, fastForm,
    signIn: async form => { sent.push(form); return {ok: true}; },
    questions: {unprotected: async () => says.shift(), older: async () => says.shift()},
  });
  assert.deepEqual(await go([false]), {cancelled: true, signedIn: false});
  assert.deepEqual(sent, []);
  const answers = {};
  assert.deepEqual(await go([true], null, answers), {v: 1});
  assert.deepEqual(await go([], null, answers), {v: 1}); // Another try of the same sign-in.
  assert.deepEqual(await go([], {v: 1, replaced: []}), {v: 1});
  assert.equal(sent.length, 3);
  assert.deepEqual(await go([false], {v: 2, replaced: []}), {cancelled: true, signedIn: false});
  assert.equal(sent.length, 3);
  assert.deepEqual(await go([true], {v: 2, replaced: []}), {v: 1});
});

test('a moved account: the first device makes the key, the next ones open it', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', NEW, 2);
  const [one, two] = [new Phone(server), new Phone(server)];
  assert.deepEqual(await one.signIn('lan', 'something else'), {failure: {ok: false, reason: 'credentials'}, signedIn: false});
  const first = await one.signIn('lan', NEW.normalize('NFD'));
  assert.equal(first.v, 2);
  assert.equal(first.keyId, (await server.run(account('lan'))).keyId);
  const second = await two.signIn('lan', NEW);
  assert.equal(second.keyId, first.keyId);
  assert.equal(one.saved.accountKey, two.saved.accountKey);
  assert.equal(await one.verdict(), 'go');
  assert.ok((await server.run('server.passwords_seen')).every(form => form.startsWith('v2.')));
  // Somebody without the password that was typed: what was remembered is not sent.
  const before = (await server.run('server.passwords_seen')).length;
  assert.equal((await two.signIn('lan', '', {remembered: fastForm(OLD)})).failure.reason, 'accountChanged');
  assert.equal((await server.run('server.passwords_seen')).length, before);
});

test('two devices sign in at the same moment', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', NEW, 2);
  const phones = [new Phone(server), new Phone(server), new Phone(server)];
  const results = await Promise.all(phones.map(phone => phone.signIn('lan', NEW)));
  assert.equal(new Set(results.map(result => result.keyId)).size, 1);
  assert.equal(new Set(phones.map(phone => phone.saved.accountKey)).size, 1);
});

test('a password changed elsewhere, a backup with the older key, and a new password for it', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', NEW, 2);
  const phone = new Phone(server);
  const first = await phone.signIn('lan', NEW);
  await server.run('backup = copy.deepcopy(server.accounts)');
  await server.run(`server.accounts["lan"].update(password=ref.proof(ref.stretch("another long one", ref.unb64u(server.accounts["lan"]["salt"], 16), 1000000)), keyId=None, wrapped=None)`);
  assert.equal(await phone.verdict(), 'changed');
  await server.run('server.end_sessions("lan")');
  assert.equal(await phone.verdict(), 'signedOut');
  const second = await phone.signIn('lan', 'another long one');
  assert.notEqual(second.keyId, first.keyId);
  assert.deepEqual(noteOf(phone.notes, 'lan').replaced, [first.keyId]);

  await server.run('server.put_back(backup)');
  assert.equal(await phone.verdict(), 'signedOut');
  // Closed without a new password.
  phone.says.newPassword = () => null;
  assert.deepEqual(await phone.signIn('lan', NEW), {cancelled: true, signedIn: true});
  phone.says.newPassword = async (typed, replacement, secrets) => {
    assert.equal(typed, NEW);
    await server.run('server.loses.add("/update-password")'); // The answer gets lost, and that is no harm.
    assert.deepEqual(await replacement.submit('k7mvq2xw9thc4npz', secrets), {done: true});
    return 'k7mvq2xw9thc4npz';
  };
  const third = await phone.signIn('lan', NEW);
  assert.equal(third.v, 2);
  assert.ok(![first.keyId, second.keyId].includes(third.keyId));
  assert.equal(await phone.verdict(), 'go');
  // A phone that is new knows of nothing.
  assert.equal((await new Phone(server).signIn('lan', 'k7mvq2xw9thc4npz')).keyId, third.keyId);
});

test('a box that does not open gets a new key only after a yes', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', NEW, 2);
  const phone = new Phone(server);
  const first = await phone.signIn('lan', NEW);
  await server.run('server.accounts["lan"].update(wrapped="BwgJCgsMDQ4PEBES0siyk4DTWYIPCABZ5w0bGlPDgVic2fSKeI3SyU1M4iUkDWCVWKKWxT6oAp8bVZdh")');
  assert.deepEqual(await phone.signIn('lan', NEW), {cancelled: true, signedIn: true});
  phone.says.newKey = true;
  const second = await phone.signIn('lan', NEW);
  assert.notEqual(second.keyId, first.keyId);
  assert.equal((await new Phone(server).signIn('lan', NEW)).keyId, second.keyId);
});

test('the account is put back to the older way', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', OLD, 1);
  await server.run('backup = copy.deepcopy(server.accounts)');
  const phone = new Phone(server);
  await phone.signIn('lan', OLD);
  const move = phone.move('lan');
  assert.equal((await move.submit(OLD, NEW)).id.length > 0, true);
  move.secrets.forget();
  await phone.signIn('lan', NEW);
  await server.run('server.put_back(backup)');
  assert.deepEqual(await phone.signIn('lan', OLD), {cancelled: true, signedIn: false});
  assert.deepEqual(phone.asked, ['older']);
  phone.says.older = true;
  assert.deepEqual(await phone.signIn('lan', OLD), {v: 1});
  assert.equal(await phone.verdict(), 'changed'); // The login of this test still has the key.
});

test('an older server, a server that is ill, and one that asks for patience', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', OLD, 1);
  const phone = new Phone(server);
  await server.run('server.broken["/sign-in-parameters"] = 502');
  assert.equal((await phone.signIn('lan', OLD)).failure.status, 502);
  assert.deepEqual(await server.run('server.passwords_seen'), []);
  await server.run('server.broken.clear()');
  for (const older of ['redirect', 'missing']) {
    await server.run(`server.older = ${JSON.stringify(older)}`);
    assert.deepEqual(await phone.signIn('lan', OLD), {v: 1}, older);
    assert.equal(await phone.verdict(), 'go');
    phone.saved = {accountKeyId: 'Nwix7FSfz74'};
    assert.equal(await phone.verdict(), 'olderServer');
    phone.saved = {};
  }
  await server.run('server.older = None');
  await server.run('server.asks_a_minute = 0');
  assert.equal((await phone.signIn('lan', OLD)).failure.reason, 'askedTooOften');
  await server.run('server.broken["/account-protection"] = 503');
  assert.equal(await phone.verdict(), 'unknown');
});

test('moving: wrong fields, then done, and the other devices have to sign in again', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', OLD, 1);
  const [phone, other] = [new Phone(server), new Phone(server)];
  await phone.signIn('lan', OLD);
  await other.signIn('lan', OLD);
  const move = phone.move('lan');
  assert.deepEqual(await move.submit('wrong', NEW), {field: 'current', error: 'wrong'});
  const done = await move.submit(OLD, NEW);
  await phone.native.keep(done.id);
  assert.equal(done.keyId, (await server.run(account('lan'))).keyId);
  assert.equal(await phone.verdict(), 'go');
  assert.equal(await other.verdict(), 'signedOut');
  assert.equal((await other.signIn('lan', NEW)).keyId, done.keyId);
  assert.equal(other.saved.accountKey, phone.saved.accountKey);
});

test('moving: too many wrong tries say for how long', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', OLD, 1);
  const phone = new Phone(server);
  await phone.signIn('lan', OLD);
  const move = phone.move('lan');
  for (let times = 0; times < 4; times++) assert.equal((await move.submit('wrong', NEW)).field, 'current');
  assert.deepEqual(await move.submit(OLD.toUpperCase(), NEW), {failure: {reason: 'wait', status: 429, minutes: 15}});
});

test('moving: the answer is lost', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', OLD, 1);
  const phone = new Phone(server);
  await phone.signIn('lan', OLD);
  await server.run('server.loses.add("/account-key/move")');
  const done = await phone.move('lan').submit(OLD, NEW);
  assert.equal(done.keyId, (await server.run(account('lan'))).keyId);
  await phone.native.keep(done.id);
  assert.equal(await phone.verdict(), 'go');
});

test('moving: a server that denies it afterwards does not get the new password in the form that is easy to guess', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', OLD, 1);
  const phone = new Phone(server);
  await phone.signIn('lan', OLD);
  await server.run('server.loses.add("/account-key/move")');
  const move = phone.move('lan');
  // "Yes, it has moved" the first time, "no" the second time.
  const {finish} = move;
  move.finish = async password => {
    const {request} = phone;
    phone.request = async (method, url, ...rest) => (url.includes('/sign-in-parameters') ? {status: 200, location: null, body: '{"v":1}'}
      : request.call(phone, method, url, ...rest));
    return finish(password);
  };
  assert.equal((await move.submit(OLD, NEW)).failure.reason, 'network');
  assert.deepEqual(await server.run('server.passwords_seen'), [fastForm(OLD)]);
});

test('moving: nobody knows, then it turns out that it worked, or that it did not', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', OLD, 1);
  const phone = new Phone(server);
  await phone.signIn('lan', OLD);
  const move = phone.move('lan');
  await server.run('server.broken["/account-key/move"] = 502');
  assert.equal((await move.submit(OLD, NEW)).failure.reason, 'network'); // It says that it has not moved.
  await server.run('server.broken["/sign-in-parameters"] = 502');
  assert.deepEqual(await move.submit(OLD, NEW), {unknown: true});
  await server.run('server.broken.clear()');
  await server.run('server.loses.update(["/account-key/move", "/sign-in-parameters"])');
  const {unknown} = await move.submit(OLD, NEW);
  const done = unknown ? await move.submit(OLD, NEW) : {};
  assert.equal(done.keyId, (await server.run(account('lan'))).keyId);
});

test('moving: another device was first', {skip}, async () => {
  const server = await startServer();
  await server.add('lan', OLD, 1);
  const [phone, other] = [new Phone(server), new Phone(server)];
  await phone.signIn('lan', OLD);
  await other.signIn('lan', OLD);
  const results = await Promise.all([phone.move('lan').submit(OLD, NEW), other.move('lan').submit(OLD, 'another long one')]);
  assert.equal(results.filter(result => result.id).length, 1);
  assert.equal(results.filter(result => result.other).length, 1);
});

test('the default password of the administrator is refused at its field', {skip}, async () => {
  const server = await startServer();
  await server.add('admin', OLD, 1);
  const phone = new Phone(server);
  await phone.signIn('admin', OLD);
  assert.deepEqual(await phone.move('admin').submit(OLD, 'admin123'), {field: 'next', error: 'common'});
});
