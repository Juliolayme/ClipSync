import test from 'node:test';
import assert from 'node:assert/strict';
import finder from '../ServerFinder.js';

const {ServerFinder, serversToOffer} = finder;

const phone = () => {
  const native = {
    state: 'unreachable', found: null, looked: [], learned: 0, net: '192.168.1.7/24', time: 5000,
    check: async () => native.state,
    findAgain: async () => { native.looked.push((native.time - 5000) / 1000); return native.found; },
    networks: async () => native.net,
    learn: async () => { native.learned += 1; },
  };
  return native;
};
const tryFor = async (native, server, seconds, step = 10) => {
  for (let passed = 0; passed < seconds; passed += step) {
    await assert.rejects(server.beforeConnecting());
    native.time += step * 1000;
  }
};

test('nothing is looked for while the server proves itself, or cannot', async () => {
  const native = phone();
  const server = new ServerFinder(native, () => native.time);
  for (const state of ['free', 'proven']) {
    native.state = state;
    for (let i = 0; i < 10; i++) {
      assert.equal(await server.beforeConnecting(), null);
      native.time += 600000;
    }
  }
  assert.deepEqual(native.looked, []);
});

test('looks at 20 s, 1, 2 and 5 minutes, then every 15', async () => {
  const native = phone();
  const server = new ServerFinder(native, () => native.time);
  await tryFor(native, server, 3000);
  assert.deepEqual(native.looked, [20, 60, 120, 300, 1200, 2100]);
  native.found = 'http://192.168.1.9:8080';
  native.time += 900000;
  assert.equal(await server.beforeConnecting(), native.found);
  await server.connected();
  assert.equal(native.learned, 1);
  native.looked = [];
  native.found = null;
  const start = native.time;
  await tryFor(native, server, 30);
  assert.deepEqual(native.looked.map(at => at * 1000 + 5000 - start), [20000], 'begins anew');
});

test('looks when the networks change, not twice within ten seconds, and not without one', async () => {
  const native = phone();
  const server = new ServerFinder(native, () => native.time);
  await tryFor(native, server, 4, 4);
  native.net = '192.168.4.7/24';
  await tryFor(native, server, 4, 4);
  native.net = '192.168.5.7/24';
  await tryFor(native, server, 8, 4);
  assert.deepEqual(native.looked, [4]);
  await tryFor(native, server, 4, 4);
  assert.deepEqual(native.looked, [4, 16], 'the second change is not forgotten');
  native.net = '';
  await tryFor(native, server, 2000);
  assert.deepEqual(native.looked, [4, 16]);
});

test('says when a stranger is there, once it has looked', async () => {
  const native = phone();
  const server = new ServerFinder(native, () => native.time);
  native.state = 'stranger';
  await assert.rejects(server.beforeConnecting(), /Network request failed/);
  native.time += 20000;
  await assert.rejects(server.beforeConnecting(), /Another device answers/);
  native.state = 'unreachable';
  await assert.rejects(server.beforeConnecting(), /Network request failed/);
});

test('a clock that is set back does not stop it', async () => {
  const native = phone();
  const server = new ServerFinder(native, () => native.time);
  await tryFor(native, server, 100);
  native.looked = [];
  native.time = 0;
  await tryFor(native, server, 40);
  assert.deepEqual(native.looked, [15]);
});

test('what is typed already stays in the list and says so', () => {
  const servers = [{name: 'A', url: 'http://192.168.1.9:8080'}, {name: 'B', url: 'https://192.168.1.8:8443'}];
  const filled = typed => serversToOffer(servers, typed).map(server => server.filled);
  assert.deepEqual(serversToOffer(servers, '').map(({name}) => name), ['A', 'B']);
  assert.deepEqual(filled(''), [false, false]);
  assert.deepEqual(filled(' http://192.168.1.9:8080/ '), [true, false]);
  assert.deepEqual(filled('192.168.1.9:8080'), [true, false]);
  assert.deepEqual(filled('192.168.1.8:8443'), [false, false]);
  assert.deepEqual(filled('https://192.168.1.8:8443'), [false, true]);
});
