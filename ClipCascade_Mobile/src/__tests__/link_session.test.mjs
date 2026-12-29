// Cancel while the computer asks (docs/v1/LINK.md), without the app around it.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
// Metro finds './ServerAddress' without an ending and reads .js files as modules; node does neither.
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'link-session-'));
test.after(() => fs.rmSync(folder, {recursive: true}));
fs.writeFileSync(path.join(folder, 'LinkSession.mjs'), fs.readFileSync(path.join(root, 'LinkSession.js'), 'utf8')
  .replace("'./ServerAddress'", JSON.stringify(pathToFileURL(path.join(root, 'ServerAddress.js')).href)));
const {signInWithLink} = await import(pathToFileURL(path.join(folder, 'LinkSession.mjs')).href);

const HOME = 'http://192.168.1.5:8080';
const answer = (status, body = '') => ({status, text: async () => (typeof body === 'string' ? body : JSON.stringify(body))});

// Signs in and cancels at `step`. Answers with what the server heard after that, and the result.
const cancelAt = async (step, leave = async () => answer(204)) => {
  const cancel = new AbortController();
  const heard = [];
  const result = await signInWithLink({
    code: {id: 'ID', secret: 'SECRET', addresses: [{url: HOME, plain: ''}]},
    name: 'RMX3301',
    signal: cancel.signal,
    crypto: {start: async () => '{"claimKey":"KEY","ticket":"TICKET"}', openBox: async () => assert.fail('nobody was let in')},
    tls: {configure: async () => {}, probe: async () => 'unknown'},
    clearCookies: async () => {},
    agreesToPlain: async () => true,
    onNumber: () => { if (step === 'number') cancel.abort(); },
    fetchRequest: (url, init) => {
      const [, name] = /\/(\w+)$/.exec(url);
      heard.push([name, init]);
      if (name === 'leave') return leave();
      if (name === step) {
        return new Promise((resolve, reject) => {
          init.signal.addEventListener('abort', () => reject(new Error('Aborted')));
          cancel.abort();
        });
      }
      return Promise.resolve(name === 'ping' ? answer(200, 'pong')
        : name === 'claim' ? answer(200, {number: '0421', expiresInSeconds: 60}) : answer(202, {state: 'waiting'}));
    },
  });
  assert.equal(result.reason, 'cancelled');
  return {heard, result};
};

test('Cancel tells the server, whatever was under way', async () => {
  for (const step of ['claim', 'number', 'finish']) {
    const {heard} = await cancelAt(step);
    const [name, init] = heard.at(-1);
    assert.equal(name, 'leave', step);
    assert.equal(heard.filter(([other]) => other === 'leave').length, 1);
    assert.equal(init.method, 'POST');
    assert.deepEqual(JSON.parse(init.body), {ticket: 'TICKET'});
    assert.deepEqual(init.headers, {'Content-Type': 'application/json', 'X-ClipCascade-Link': '1'});
    assert.equal(init.credentials, 'omit', 'a session that comes now would only be in the way');
    assert.equal(init.signal.aborted, false);
  }
});

test('nothing is said before the server knows this phone', async () => {
  const {heard} = await cancelAt('ping');
  assert.deepEqual(heard.map(([name]) => name), ['ping']);
});

test('Cancel does not wait for the server, and an older one does no harm', async () => {
  await cancelAt('number', () => new Promise(() => {}));
  await cancelAt('number', async () => { throw new TypeError('Network request failed'); });
  await cancelAt('number', async () => answer(404));
});
