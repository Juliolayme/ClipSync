// Run with: node --test ClipCascade_Server/web-tests/share-core.test.mjs
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {webcrypto} from 'node:crypto';
import test from 'node:test';
import {Clock, file, meet, oldShare, pair, Person, settle, share, until, world} from './share-world.mjs';

const {internals} = share;
const MiB = 1024 * 1024;
const vectors = JSON.parse(readFileSync(new URL('../../docs/v1/share_vectors.json', import.meta.url), 'utf8'));
const bytes = text => internals.fromBase64Url(text);
const {subtle} = webcrypto;

/* ---- Against the numbers of the independent implementation ---- */

/** Cryptography that is not random: this key, and these random values in turn. */
async function fixedCrypto(jwk, ...values) {
  const crypto = share.webCrypto(webcrypto);
  const curve = {name: 'ECDH', namedCurve: 'P-256'};
  const privateKey = await subtle.importKey('jwk', jwk, curve, false, ['deriveBits']);
  const publicKey = internals.concat(Uint8Array.of(4), bytes(jwk.x), bytes(jwk.y));
  return {...crypto,
    random: length => { const value = values.shift() ?? crypto.random(length); assert.equal(value.length, length); return value; },
    keyPair: async () => ({publicKey, agree: async theirs => new Uint8Array(await subtle.deriveBits(
      {name: 'ECDH', public: await subtle.importKey('raw', theirs, curve, false, [])}, privateKey, 256))}),
  };
}

for (const handshake of vectors.handshakes) {
  const how = handshake.scanned ? 'a scanned code' : 'typed digits';
  test(`the keys and the number match the vectors, with ${how}`, async () => {
    const crypto = share.webCrypto(webcrypto);
    const host = bytes(handshake.key.pub);
    const guest = bytes(handshake.reveal.pub);
    const keys = await internals.deriveKeys(crypto, {
      shared: bytes(handshake.shared), secret: handshake.scanned ? bytes(vectors.secret) : new Uint8Array(32),
      hostKey: host, guestKey: guest, hostNonce: bytes(vectors.hostNonce), guestNonce: bytes(vectors.guestNonce),
    });
    assert.equal(keys.number, handshake.number);
    for (const way of ['signal', 'relay']) {
      for (const side of ['host', 'guest']) assert.equal(internals.toBase64Url(keys[way][side]), handshake.keys[`${way} ${side}`]);
    }
    for (const side of ['host', 'guest']) assert.equal(internals.toBase64Url(await keys.relayAgain(side, 2)), handshake.keys[`relay ${side} 2`]);
    for (const side of ['host', 'guest']) {
      const cipher = await crypto.cipher(keys.signal[side]);
      const bodies = handshake.bodies.filter(({from}) => from === side);
      const nonces = bodies.map(({nonce}) => bytes(nonce));
      const out = new internals.SealedMessages({random: () => nonces.shift()}, cipher);
      const into = new internals.SealedMessages(crypto, cipher);
      for (const {plain, sealed} of bodies) {
        const {n, ...message} = JSON.parse(plain);
        assert.deepEqual(await out.seal(message), {sealed});
        assert.deepEqual(await into.open({sealed}), {...message, n});
      }
      for (const {from, turn, count, record, frame} of handshake.records) {
        if (from !== side) continue;
        for (const [method, given, expected] of [['seal', record, frame], ['open', frame, record]]) {
          const records = new internals.RelayRecords(await crypto.cipher(turn > 1 ? await keys.relayAgain(side, turn) : keys.relay[side]));
          records.count = count;
          assert.equal(internals.toBase64Url(await records[method](bytes(given))), expected);
        }
      }
    }
  });

  test(`two devices with the keys of the vectors say the same on the wire, with ${how}`, async () => {
    const place = world();
    const {lan, minh} = await meet(place, {scanned: handshake.scanned,
      host: {crypto: await fixedCrypto(vectors.hostKey, bytes(vectors.secret), bytes(vectors.hostNonce), bytes(handshake.bodies[0].nonce)), device: {name: handshake.key.name, kind: handshake.key.kind}},
      guest: {crypto: await fixedCrypto(vectors.guestKey, bytes(vectors.guestNonce)), device: {name: handshake.hello.name, kind: handshake.hello.kind}}});
    await lan.is('asking');
    await minh.is('confirming');
    assert.deepEqual([lan.state.number, minh.state.number], [handshake.number, handshake.number]);
    assert.deepEqual(minh.state.other, {name: 'Máy của Lan', kind: 'android'});
    lan.session.approve();
    minh.session.approve();
    await lan.is('ready');
    const said = place.server.seen.filter(([, frame]) => frame.type === 'SIGNAL').map(([from, {body}]) => [from, body]);
    assert.deepEqual(said.slice(0, 4), [['guest', handshake.hello], ['host', handshake.key], ['guest', handshake.reveal], ['host', {sealed: handshake.bodies[0].sealed}]]);
  });
}

test('the link in the vectors is made and read', () => {
  assert.equal(share.makeLink('https://clip.example.com', vectors.id, bytes(vectors.secret)), vectors.link);
  assert.deepEqual(share.readLink(vectors.link), {server: 'https://clip.example.com', id: vectors.id, secret: bytes(vectors.secret)});
  assert.equal(share.readLink(new URL(vectors.link).hash).server, '');
  const broken = ['', '#', '357452', vectors.link.slice(0, -1), `${vectors.link}A`, vectors.link.replace('#1', '#2'), vectors.link.replace('https', 'javascript'),
    vectors.link.replace('/share#', '/link#'), `${vectors.link} x`, vectors.link.replace('clip.', 'clip"onclick="')];
  for (const text of broken) assert.equal(share.readLink(text), null, text);
  assert.deepEqual(['357452', ' 357 452 ', '357-452', '35745', '3574522', '٣٥٧٤٥٢', 'abcdef'].map(share.readCode), ['357452', '357452', '357452', null, null, null, null]);
});

/* ---- Pairing ---- */

async function bothAsked(lan, minh) {
  await lan.is('asking');
  await minh.is('confirming');
}

test('scanned or typed, both see the same number, and nothing about the network is said before the yes', async () => {
  for (const scanned of [true, false]) {
    const place = world();
    const {lan, minh} = await meet(place, {scanned});
    await lan.is('asking');
    await minh.is('confirming');
    assert.match(lan.state.number, /^\d{4}$/);
    assert.equal(lan.state.number, minh.state.number);
    assert.deepEqual(lan.state.other, {name: 'guest device', kind: 'browser'});
    await settle();
    assert.equal(place.network.peers.length, 0);
    assert.doesNotMatch(JSON.stringify(place.server.seen), /"(sdp|candidate|sealed)"/);
    lan.session.approve();
    if (!scanned) minh.session.approve();
    await minh.is('ready');
    await lan.is('ready');
    assert.deepEqual([lan.state.way, minh.state.way], ['direct', 'direct']);
    assert.doesNotMatch(JSON.stringify(place.server.seen), /"(sdp|candidate)"/, 'even then only sealed');
    assert.ok(place.server.seen.every(([, {type}]) => ['HOST', 'JOIN', 'SIGNAL'].includes(type)));
  }
});

test('the no sends the guest away and gives the host a new code with a new secret', async () => {
  const place = world();
  const {lan, minh} = await meet(place);
  const first = lan.events.find(({state}) => state?.room).state.room;
  await lan.is('asking');
  lan.session.reject();
  await minh.is('ended');
  assert.equal(minh.reason, 'rejected');
  await lan.is('waiting');
  assert.notEqual(lan.state.room.code, first.code);
  assert.notDeepEqual(lan.state.room.secret, first.secret);
  const {id, secret} = lan.state.room;
  const hoa = new Person(place, 'guest', {join: {id, secret}});
  await lan.is('asking');
  assert.equal(lan.state.number, hoa.state.number);
});

test('someone in the middle gives the two sides different numbers, or none', async () => {
  // The server answers in the guest's place and in the host's place with keys of its own.
  for (const scanned of [true, false]) {
    const place = world();
    const mine = await share.webCrypto(webcrypto).keyPair();
    const nonce = new Uint8Array(32).fill(5);
    const commit = internals.toBase64Url(new Uint8Array(await subtle.digest('SHA-256', internals.concat(mine.publicKey, nonce))));
    const own = {pub: internals.toBase64Url(mine.publicKey), nonce: internals.toBase64Url(nonce)};
    place.server.change = body => [body.op === 'hello' ? {...body, commit} : ['key', 'reveal'].includes(body.op) ? {...body, ...own} : body];
    const {lan, minh} = await meet(place, {scanned});
    await lan.is('asking');
    await minh.is('confirming');
    // One time in 10,000 they would be the same all the same.
    assert.notEqual(lan.state.number, minh.state.number);
  }
});

test('a key that does not fit the commitment ends it before a number is shown', async () => {
  for (const field of ['commit', 'pub', 'nonce']) {
    const place = world();
    const other = await share.webCrypto(webcrypto).keyPair();
    const swapped = {commit: new Uint8Array(32), pub: other.publicKey, nonce: new Uint8Array(32)}[field];
    place.server.change = (body, from) => [from === 'guest' && body[field] ? {...body, [field]: internals.toBase64Url(swapped)} : body];
    const {lan} = await meet(place);
    await lan.is('ended');
    assert.equal(lan.reason, 'unverified', field);
    assert.ok(!lan.states.includes('asking'));
  }
});

test('a visitor who says nonsense or nothing costs the host only the code', async () => {
  const nonsense = [{op: 'reveal'}, {op: 'hello', commit: 'x'}, {op: 'hello'}, null, 7, {sealed: 'AAAA'}];
  for (const said of nonsense) {
    const place = world();
    place.server.change = (body, from) => from === 'guest' ? [said] : undefined;
    const {lan} = await meet(place);
    await until(() => lan.state.notice, 'the notice');
    await lan.is('waiting');
    assert.equal(lan.state.notice, 'broken', JSON.stringify(said));
  }
  const place = world();
  place.server.change = (body, from) => from === 'guest' ? [] : undefined;
  const {lan, minh} = await meet(place);
  await lan.is('greeting');
  await place.clock.pass(14000);
  assert.equal(lan.phase, 'greeting');
  await place.clock.pass(1000);
  await lan.is('waiting');
  assert.equal(lan.state.notice, 'silent');
  await minh.is('ended'); // Hears of it a moment after.
  assert.equal(minh.reason, 'rejected');
});

test('a guest who leaves before the yes, or just when it is said no, leaves the host with a new code', async () => {
  for (const alsoReject of [false, true]) {
    const place = world();
    const {lan, minh} = await meet(place);
    await lan.is('asking');
    minh.session.leave();
    if (alsoReject) { await Promise.resolve(); lan.session.reject(); }
    await until(() => lan.phase === 'waiting', 'a new code');
    assert.equal(minh.reason, 'self');
    assert.ok(lan.state.room.code);
  }
});

test('a guest waits patiently for a host whose page is asleep', async () => {
  const place = world();
  const asleep = [];
  place.server.change = (body, from) => { if (from === 'host') { asleep.push(body); return []; } };
  const {minh} = await meet(place, {host: {clock: new Clock()}});
  await until(() => asleep.length === 1, 'the answer');
  await place.clock.pass(300000);
  assert.equal(minh.phase, 'greeting');
});

test('every way the server says no has its own reason', async () => {
  const place = world();
  const wrong = new Person(place, 'guest', {join: {code: '000000'}});
  await wrong.is('ended');
  assert.equal(wrong.reason, 'noRoom');
  const often = new Person(world({sendsTooMany: 7}), 'guest', {join: {code: '000000'}});
  await often.is('ended');
  assert.deepEqual(often.state.ending, {reason: 'tooMany', minutes: 7, why: 'wrong'});

  const late = new Person(place, 'host');
  await late.is('waiting');
  place.server.sockets.at(-1).tell({type: 'EXPIRED'});
  await late.is('ended');
  assert.deepEqual([late.reason, late.state.room], ['expired', null]);

  for (const [code, reason] of [[1013, 'full'], [1008, 'crowded'], [1006, 'unreachable']]) {
    const refused = new Person(place, 'host', {openSocket: () => { const socket = {send() {}, close() {}}; queueMicrotask(() => socket.onclose({code})); return socket; }});
    await refused.is('ended');
    assert.equal(refused.reason, reason);
  }
  const {lan} = await meet(world({forgets: true}));
  await lan.is('asking');
  lan.world.server.closed(lan.world.server.sockets[0], 1006);
  await lan.is('ended');
  assert.deepEqual(lan.state.ending, {reason: 'lost', own: true});
  const nowhere = new Person(place, 'host', {openSocket: () => { throw new Error('blocked'); }});
  assert.equal(nowhere.reason, 'unreachable');
});

/* ---- A server that wants to listen ---- */

test('someone who typed digits has to compare too, so a server that plays the other device gets nothing', async () => {
  const place = world();
  const server = new Person(place, 'host'); // It knows the digits, and says yes to everything.
  await server.is('waiting');
  const minh = new Person(place, 'guest', {join: {code: server.state.room.code}});
  await server.is('asking');
  await minh.is('confirming');
  assert.equal(minh.state.asks, true);
  server.session.approve();
  await place.clock.pass(60000);
  assert.deepEqual([minh.phase, server.phase], ['confirming', 'asking']);
  assert.throws(() => minh.session.sendText('mật khẩu'), {reason: 'notReady'});
  assert.equal(place.network.peers.length, 0);
  assert.equal(place.server.seen.filter(([from, {body}]) => from === 'guest' && body?.sealed).length, 0);
  minh.session.reject();
  assert.deepEqual([minh.phase, minh.reason], ['ended', 'unverified']);
  assert.ok(!minh.states.includes('linking') && !minh.states.includes('ready'));
});

test('with typed digits nothing about the network is said until both have said yes, in either order', async () => {
  for (const guestFirst of [true, false]) {
    const place = world();
    const {lan, minh} = await meet(place, {scanned: false});
    await bothAsked(lan, minh);
    assert.deepEqual([lan.state.asks, minh.state.asks], [true, true]);
    const [first, second] = guestFirst ? [minh, lan] : [lan, minh];
    first.session.approve();
    await settle();
    assert.deepEqual([lan.phase, minh.phase, first.state.asks, second.state.asks], ['asking', 'confirming', false, true]);
    assert.equal(place.network.peers.length, 0);
    first.session.approve(); // Twice is once.
    second.session.approve();
    await lan.is('ready');
    await minh.is('ready');
    assert.equal(lan.state.way, 'direct');
  }
  // The host changes its mind while the other person is still looking.
  const {lan, minh} = await meet(world(), {scanned: false});
  await bothAsked(lan, minh);
  lan.session.approve();
  await settle();
  lan.session.reject();
  await minh.is('ended');
  assert.equal(minh.reason, 'rejected');
  await lan.is('waiting');
});

test('someone who scanned is not asked', async () => {
  const {lan, minh} = await meet(world());
  await bothAsked(lan, minh);
  assert.deepEqual([lan.state.asks, minh.state.asks], [true, false]);
  minh.session.approve();
  assert.equal(minh.phase, 'confirming');
  lan.session.approve();
  await minh.is('ready');
});

const breakOff = {
  left: guest => guest.session.leave(),
  silent: guest => guest.world.clock.pass(15000),
  broken: guest => guest.session.signal({op: 'nonsense'}),
  gone: guest => isGone(guest),
};
/** Its line breaks, and it does not come back. */
async function isGone({session, world: {server}}, socket = server.sockets.at(-1)) {
  session.options.openSocket = () => { throw new Error('no network'); };
  server.closed(socket, 1006);
  await settle();
  server.waitedLongEnough();
}
for (const [how, stop] of Object.entries(breakOff)) {
  test(`a host stops after three guests who break off once they know the number: ${how}`, async () => {
    const place = world();
    const tries = {count: 0};
    const lan = new Person(place, 'host', {tries});
    // Like a server that tries keys until the number suits it, and never says which ones.
    place.server.change = (body, from) => from === 'guest' && body.op === 'reveal' ? [] : undefined;
    const seen = [];
    for (let attempt = 1; attempt <= 3; attempt++) {
      await lan.is('waiting');
      const code = lan.state.room.code;
      const guest = new Person(place, 'guest', {join: {code}});
      await guest.is('confirming');
      await stop(guest);
      await until(() => lan.phase === 'ended' || (lan.phase === 'waiting' && lan.state.room.code !== code), 'what comes next');
      seen.push([lan.phase, lan.state.tries, lan.state.notice !== null]);
    }
    assert.deepEqual(seen.slice(0, 2), [['waiting', 1, true], ['waiting', 2, true]]);
    assert.deepEqual([lan.phase, lan.reason], ['ended', 'tries']);
    assert.ok(!lan.states.includes('asking'));
    assert.equal(place.server.rooms.size, 0);
    // Another visit of the same screen does not start anew. Only the person can.
    const again = new Person(place, 'host', {tries});
    assert.deepEqual([again.phase, again.reason], ['ended', 'tries']);
    assert.equal(place.server.sockets.length, 4);
  });
}

test('three hosts that break off stop a guest in the same way, a no of a person included', async () => {
  const place = world();
  const tries = {count: 0};
  const ends = [];
  for (const how of ['reject', 'leave', 'gone']) {
    const lan = new Person(place, 'host');
    await lan.is('waiting');
    const minh = new Person(place, 'guest', {tries, join: {code: lan.state.room.code}});
    await bothAsked(lan, minh);
    if (how === 'gone') await isGone(lan, place.server.sockets.at(-2));
    else lan.session[how]();
    await minh.is('ended');
    ends.push(minh.reason);
    lan.session.leave();
  }
  assert.deepEqual(ends, ['rejected', 'left', 'tries']);
  assert.equal(new Person(place, 'guest', {tries, join: {code: '000000'}}).reason, 'tries');
});

test('only what could have been a try counts, and a real connection starts anew', async () => {
  const place = world();
  const tries = {count: 0};
  const lan = new Person(place, 'host', {tries});
  // Someone who leaves before the host has said anything has learned nothing.
  await lan.is('waiting');
  const early = place.server.connect();
  early.onopen = () => early.send(JSON.stringify({type: 'JOIN', code: lan.state.room.code}));
  await lan.is('greeting');
  early.send('{"type":"LEAVE"}');
  await until(() => lan.phase === 'waiting' && lan.state.notice === 'left', 'the new code');
  assert.equal(tries.count, 0);
  // The person has seen this one and said no.
  const guest = async () => { await lan.is('waiting'); const one = new Person(place, 'guest', {join: {code: lan.state.room.code}}); await bothAsked(lan, one); return one; };
  await guest();
  lan.session.reject();
  await until(() => lan.phase === 'waiting', 'the new code');
  assert.equal(tries.count, 0);
  (await guest()).session.leave();
  await until(() => lan.phase === 'waiting', 'the new code');
  assert.equal(tries.count, 1);
  const minh = await guest();
  lan.session.approve();
  minh.session.approve();
  await lan.is('ready');
  assert.equal(tries.count, 0);
});

/* ---- The host looks at another app, or changes networks ---- */

async function withoutHost(place, options) {
  const lan = new Person(place, 'host', options);
  await lan.is('waiting');
  const {room} = lan.state;
  place.server.closed(place.server.sockets.at(-1), 1006);
  await until(() => lan.state.isOffline, 'the host to notice');
  return {lan, room};
}

test('a code goes on working when the line of its host breaks', async () => {
  const place = world();
  const {lan, room} = await withoutHost(place);
  assert.deepEqual([lan.phase, lan.state.room], ['waiting', room], 'the same code is still shown');
  await place.clock.pass(500);
  await until(() => !lan.state.isOffline, 'the line');
  assert.deepEqual([lan.phase, lan.state.room, lan.state.notice], ['waiting', room, null]);
  const minh = new Person(place, 'guest', {join: {id: room.id, secret: room.secret}});
  await bothAsked(lan, minh);
  assert.equal(lan.state.number, minh.state.number);
});

test('a guest who comes while the host is away hears it, and goes on by itself once the host is back', async () => {
  const place = world();
  const {lan, room} = await withoutHost(place);
  const minh = new Person(place, 'guest', {join: {id: room.id, secret: room.secret}});
  await until(() => minh.state.isAway, 'the guest to hear');
  assert.equal(minh.phase, 'connecting');
  const late = new Person(place, 'guest', {join: {id: room.id, secret: room.secret}});
  await late.is('ended');
  assert.equal(late.reason, 'noRoom');
  lan.session.refresh();
  await bothAsked(lan, minh);
  assert.deepEqual([lan.state.number, minh.state.isAway], [minh.state.number, false]);
  lan.session.approve();
  await minh.is('ready');

  // It does not come back in time. The code still works afterwards.
  const other = await withoutHost(place);
  const hoa = new Person(place, 'guest', {join: {code: other.room.code}});
  await until(() => hoa.state.isAway, 'the guest to hear');
  place.server.waitedLongEnough();
  await hoa.is('ended');
  assert.equal(hoa.reason, 'away');
  other.lan.session.refresh();
  await until(() => !other.lan.state.isOffline, 'the line');
  const again = new Person(place, 'guest', {join: {code: other.room.code}});
  await bothAsked(other.lan, again);
});

test('a host that slept through the first words of a guest hears them after it wakes up', async () => {
  const place = world();
  const lan = new Person(place, 'host');
  await lan.is('waiting');
  const {room} = lan.state;
  const line = place.server.sockets[0];
  line.tell = () => {}; // Nothing reaches it any more, and neither side knows.
  const minh = new Person(place, 'guest', {join: {id: room.id, secret: room.secret}});
  await minh.is('greeting');
  await settle();
  assert.equal(lan.phase, 'waiting');
  lan.session.refresh();
  await bothAsked(lan, minh);
  assert.equal(lan.state.number, minh.state.number);
  assert.equal(line.isOpen, false);
});

test('waking up in the middle of a handshake changes nothing, and a second line is never opened beside the first', async () => {
  const place = world();
  const {lan, minh} = await meet(place);
  await lan.is('asking');
  const {number} = lan.state;
  lan.session.refresh();
  assert.deepEqual([lan.phase, lan.state.number], ['asking', number]);
  lan.session.approve();
  await minh.is('ready');
  await lan.is('ready');
  lan.session.refresh();
  assert.deepEqual(place.server.sockets.map(({isOpen}) => isOpen), [false, true, true]);
  const {lan: other} = await withoutHost(place);
  other.session.refresh();
  other.session.refresh();
  await place.clock.pass(5000);
  assert.equal(place.server.sockets.filter(({isOpen, room}) => isOpen && room?.host && !room.guest).length, 1);
});

test('the host keeps trying to reach the server, and says when the code has become another one or too old', async () => {
  const place = world();
  const {lan, room} = await withoutHost(place);
  const connect = place.server.connect;
  let tries = 0;
  lan.session.options.openSocket = () => { tries++; const socket = {send() {}, close() {}}; queueMicrotask(() => socket.onclose({code: 1006})); return socket; };
  await place.clock.pass(60000);
  assert.ok(tries >= 5 && tries <= 10, `${tries} tries in a minute`);
  assert.deepEqual([lan.phase, lan.state.isOffline, lan.state.room], ['waiting', true, room]);
  place.server.rooms.clear(); // The server was started anew.
  lan.session.options.openSocket = connect;
  lan.session.refresh();
  await until(() => !lan.state.isOffline, 'the line');
  assert.equal(lan.state.notice, 'replaced');
  assert.notEqual(lan.state.room.code, room.code);
  assert.notDeepEqual(lan.state.room.secret, room.secret);

  lan.session.options.openSocket = () => { throw new Error('no network'); };
  place.server.closed(place.server.sockets.at(-1), 1006);
  await place.clock.pass(606000);
  assert.deepEqual([lan.phase, lan.reason], ['ended', 'expired']);

  const older = world({isOld: true}); // A server that forgets the room with its line.
  const hoa = new Person(older, 'host');
  await hoa.is('waiting');
  older.server.closed(older.server.sockets[0], 1006);
  await hoa.is('ended');
  assert.equal(hoa.reason, 'lost');
});

/* ---- One of the two looks at another app to compare the number ---- */

const opsOf = place => place.server.seen.filter(([, {type}]) => type === 'SIGNAL').map(([, {i, body}]) => [i, body.op ?? 'sealed']);
/** The line of a person breaks: what is on its way in either direction gets lost, and the person hears of it or not. */
function loseLine(place, person, {silently = false} = {}) {
  const socket = place.server.sockets.findLast(({role, isOpen}) => isOpen && role === person.role);
  if (silently) socket.tell = socket.send = () => {};
  else place.server.closed(socket, 1006);
}
async function meetWithRoles(place, options) {
  const connect = place.server.connect;
  const from = role => ({openSocket: () => Object.assign(connect(), {role})});
  const {lan, minh} = await meet(place, {...options, host: from('host'), guest: from('guest')});
  return {lan: Object.assign(lan, {role: 'host'}), minh: Object.assign(minh, {role: 'guest'})};
}

for (const scanned of [true, false]) {
  for (const who of ['lan', 'minh']) {
    test(`a broken line of the ${who === 'lan' ? 'host' : 'guest'} changes nothing at any moment, ${scanned ? 'scanned' : 'typed'}`, async () => {
      // How many messages have gone when it happens, and whether the next one still gets into the dead line.
      for (let after = 0; after <= 6; after++) {
        for (const silently of [false, true]) {
          const place = world();
          const what = `after ${after} messages${silently ? ', unnoticed' : ''}`;
          const tries = {lan: {count: 0}, minh: {count: 0}};
          let people = null;
          let broken = false;
          let count = 0;
          const take = place.server.take.bind(place.server);
          place.server.take = (socket, data) => {
            const isSignal = typeof data === 'string' && data.includes('"SIGNAL"') && !data.includes('"got"');
            if (isSignal && !broken && count++ === after) {
              broken = true; // With this very message.
              const mine = socket.role === people[who].role;
              if (!mine) take(socket, data);
              loseLine(place, people[who], {silently});
              if (silently) setImmediate(() => people[who].session.refresh());
              return;
            }
            take(socket, data);
          };
          const connect = place.server.connect;
          place.server.connect = () => connect();
          const from = role => ({tries: tries[role === 'host' ? 'lan' : 'minh'], openSocket: () => Object.assign(connect(), {role})});
          people = {lan: {role: 'host'}, minh: {role: 'guest'}};
          const met = await meet(place, {scanned, host: from('host'), guest: from('guest')});
          people = {lan: Object.assign(met.lan, {role: 'host'}), minh: Object.assign(met.minh, {role: 'guest'})};
          const {lan, minh} = people;
          // Enough real time for the cryptography before any of the other time passes.
          const pass = async condition => {
            for (let i = 0; i < 20 && !condition(); i++) {
              for (let j = 0; j < 30 && !condition(); j++) await new Promise(resolve => setTimeout(resolve, 5));
              if (!condition()) await place.clock.pass(500);
            }
          };
          await pass(() => lan.phase === 'asking' && minh.phase === 'confirming');
          assert.deepEqual([lan.phase, minh.phase], ['asking', 'confirming'], what);
          const {number} = lan.state;
          assert.equal(minh.state.number, number, what);
          lan.session.approve();
          minh.session.approve();
          await pass(() => lan.phase === 'ready' && minh.phase === 'ready');
          assert.deepEqual([lan.phase, minh.phase, lan.state.way, minh.state.way], ['ready', 'ready', 'direct', 'direct'], `${what} ${lan.reason} ${minh.reason}`);
          for (const one of [lan, minh]) assert.deepEqual([...new Set(one.events.map(({state}) => state?.number).filter(Boolean))], [number], what);
          assert.deepEqual([tries.lan.count, tries.minh.count], [0, 0], what);
          // The same words again, never new ones: one key of each.
          for (const op of ['hello', 'key', 'reveal']) {
            const said = place.server.seen.filter(([, {body}]) => body?.op === op).map(([, {body}]) => JSON.stringify(body));
            assert.equal(new Set(said).size, 1, `${what}: ${op}`);
          }
          assert.equal(place.server.sockets.filter(({isOpen}) => isOpen).length, 2, what);
          assert.ok(broken && place.server.sockets.length === 3, what);
        }
      }
    });
  }
}

test('while one is away the other hears it, and what it says waits', async () => {
  const place = world();
  const {lan, minh} = await meetWithRoles(place);
  await bothAsked(lan, minh);
  minh.session.options.openSocket = () => { throw new Error('asleep'); };
  loseLine(place, minh);
  await until(() => lan.state.isAway && minh.state.isOffline, 'both to hear');
  assert.deepEqual([lan.phase, minh.phase], ['asking', 'confirming']);
  lan.session.approve();
  // Longer than any device gets to answer when it is there.
  await place.clock.pass(50000);
  assert.deepEqual([lan.phase, minh.phase], ['linking', 'confirming']);
  minh.session.options.openSocket = () => Object.assign(place.server.connect(), {role: 'guest'});
  minh.session.refresh();
  await minh.is('ready');
  await lan.is('ready');
  assert.equal(lan.state.way, 'direct');
  assert.deepEqual([lan.state.isAway, minh.state.isOffline], [false, false]);
});

test('whoever does not come back within two minutes has broken off, and each side says whose line it was', async () => {
  const place = world();
  const {lan, minh} = await meetWithRoles(place);
  await bothAsked(lan, minh);
  minh.session.options.openSocket = () => { throw new Error('asleep'); };
  loseLine(place, minh);
  await place.clock.pass(119000);
  assert.deepEqual([lan.phase, minh.phase, lan.state.tries, minh.state.tries], ['asking', 'confirming', 0, 0]);
  await place.clock.pass(1100);
  assert.deepEqual(minh.state.ending, {reason: 'lost', own: true});
  place.server.waitedLongEnough();
  await lan.is('waiting');
  assert.deepEqual([lan.state.notice, lan.state.tries, minh.state.tries], ['left', 1, 1]);

  // A server that never says so.
  const silent = world();
  const others = await meetWithRoles(silent);
  await bothAsked(others.lan, others.minh);
  others.lan.session.options.openSocket = () => { throw new Error('asleep'); };
  loseLine(silent, others.lan);
  await silent.clock.pass(131000);
  await others.minh.is('ended');
  assert.deepEqual([others.minh.reason, others.minh.state.tries], ['left', 1]);
});

test('a host that comes back too late gets another code, and hears that it was its own line', async () => {
  const place = world();
  const {lan, minh} = await meetWithRoles(place);
  const {room} = lan.events.find(({state}) => state?.room).state;
  await bothAsked(lan, minh);
  loseLine(place, lan);
  await until(() => minh.state.isAway, 'the guest to hear');
  place.server.waitedLongEnough();
  await minh.is('ended');
  assert.equal(minh.reason, 'left');
  await place.clock.pass(500);
  await lan.is('waiting');
  assert.deepEqual([lan.state.notice, lan.state.tries], ['late', 1]);
  assert.notEqual(lan.state.room.code, room.code);
  assert.notDeepEqual(lan.state.room.secret, room.secret);

  // Nobody has said a word yet, so the code that was passed on goes on working.
  const early = world();
  early.server.change = () => [];
  const others = await meetWithRoles(early);
  const {room: first} = others.lan.events.find(({state}) => state?.room).state;
  await others.lan.is('greeting');
  loseLine(early, others.lan);
  await until(() => others.minh.state.isAway, 'the guest to hear');
  others.minh.session.leave();
  await early.clock.pass(500);
  await others.lan.is('waiting');
  assert.deepEqual([others.lan.state.room.code, others.lan.state.room.secret, others.lan.state.notice, others.lan.state.tries], [first.code, first.secret, null, 0]);
});

test('a no while the other one is away counts at once, and it does not get in again', async () => {
  const place = world();
  const {lan, minh} = await meetWithRoles(place);
  await bothAsked(lan, minh);
  loseLine(place, minh);
  await until(() => lan.state.isAway, 'the host to hear');
  lan.session.reject();
  await lan.is('waiting');
  assert.equal(lan.state.tries, 0);
  await place.clock.pass(500);
  await minh.is('ended');
  assert.deepEqual(minh.state.ending, {reason: 'lost', own: true});
  // Without a line of its own the no works as well.
  const other = world();
  const people = await meetWithRoles(other);
  await bothAsked(people.lan, people.minh);
  loseLine(other, people.lan);
  await until(() => people.lan.state.isOffline, 'the host to hear');
  people.lan.session.reject();
  await people.lan.is('waiting');
  assert.deepEqual([people.lan.state.notice, people.lan.state.tries], [null, 0]);
});

test('with an app or a server that cannot do this a broken line is the end, as before', async () => {
  for (const older of ['host', 'guest', 'server']) {
    const place = world({forgets: older === 'server'});
    const connect = place.server.connect;
    const from = role => ({openSocket: () => {
      const socket = Object.assign(connect(), {role});
      const {send} = socket;
      // What version 3.11.0 says, and what it understands.
      if (role === older) socket.send = data => send(typeof data === 'string' ? JSON.stringify({...JSON.parse(data), holds: undefined, i: undefined}) : data);
      return socket;
    }});
    const {lan, minh} = await meet(place, {scanned: false, host: from('host'), guest: from('guest')});
    await bothAsked(lan, minh);
    assert.equal(lan.state.number, minh.state.number);
    lan.session.approve();
    minh.session.approve();
    await lan.is('ready');
    await minh.is('ready');

    const people = await meet(place, {host: from('host'), guest: from('guest')});
    await bothAsked(people.lan, people.minh);
    loseLine(place, {role: 'guest'});
    await people.minh.is('ended');
    await people.lan.is('waiting');
    assert.deepEqual([people.minh.state.ending, people.lan.state.notice], [{reason: 'lost', own: true}, 'left']);
  }
});

test('lies about what has come lead to the same words again at most once, and gaps end it', async () => {
  const place = world();
  const {lan, minh} = await meetWithRoles(place);
  await bothAsked(lan, minh);
  const line = place.server.sockets.find(({role}) => role === 'guest');
  const before = opsOf(place).length;
  for (const count of [0, 1, -1, 1e9, 'x']) line.tell({type: 'SIGNAL', body: {op: 'got', count}});
  await settle();
  assert.equal(opsOf(place).length, before, 'nobody asks without a new line');
  line.tell({type: 'BACK', relayLimitBytes: -1});
  for (const count of [0, 0, 0]) line.tell({type: 'SIGNAL', body: {op: 'got', count}});
  await settle();
  assert.deepEqual(opsOf(place).slice(before), [[undefined, 'got'], [1, 'hello'], [2, 'reveal']]);
  assert.deepEqual([lan.phase, minh.phase], ['asking', 'confirming'], 'what has come already is left aside');
  place.server.sockets.find(({role}) => role === 'host').tell({type: 'SIGNAL', i: 9, body: {sealed: 'AAAA'}});
  await until(() => lan.state.notice === 'broken', 'the host to notice');
});

/* ---- Every end counts ---- */

test('whatever ends it after the keys were exchanged counts as a try, and before that nothing does', async () => {
  const ends = {
    expired: {type: 'EXPIRED'}, noRoom: {type: 'NO_ROOM'}, tooMany: {type: 'TOO_MANY', minutes: 1, reason: 'traffic'},
    relayUsed: {type: 'RELAY_REFUSED', usedUp: 'day'}, rejected: {type: 'REJECTED'}, left: {type: 'LEFT'}, broken: {type: 'SIGNAL', body: {op: 'nonsense'}},
  };
  for (const [reason, frame] of Object.entries(ends)) {
    const place = world();
    const tries = {count: 0};
    const seen = [];
    for (let attempt = 1; attempt <= 3; attempt++) {
      const lan = new Person(place, 'host');
      await lan.is('waiting');
      const minh = new Person(place, 'guest', {tries, join: {code: lan.state.room.code}});
      await bothAsked(lan, minh);
      place.server.sockets.at(-1).tell(frame);
      await minh.is('ended');
      seen.push([minh.reason, tries.count]);
    }
    assert.deepEqual(seen, [[reason, 1], [reason, 2], ['tries', 3]], reason);
    if (reason === 'left' || reason === 'broken') continue; // For a host these bring a new code.
    const host = new Person(place, 'host', {tries: {count: 0}});
    await host.is('waiting');
    place.server.sockets.at(-1).tell(frame);
    await host.is('ended');
    assert.equal(host.state.tries, 0, `${reason} while nobody is there`);
    const {lan, minh} = await meet(place, {host: {tries: {count: 2}}});
    await bothAsked(lan, minh);
    place.server.sockets.at(-2).tell(frame);
    await lan.is('ended');
    assert.deepEqual([lan.reason, lan.state.tries], ['tries', 3], reason);
  }
});

test('a key that does not fit counts too, and the one after the third does not begin', async () => {
  const place = world();
  const tries = {count: 0};
  place.server.change = (body, from) => from === 'guest' && body.op === 'reveal' ? [{...body, nonce: internals.toBase64Url(new Uint8Array(32))}] : undefined;
  for (let attempt = 1; attempt <= 3; attempt++) {
    const {lan} = await meet(place, {host: {tries}});
    await lan.is('ended');
    assert.deepEqual([lan.reason, tries.count], ['unverified', attempt], 'what it says stays the same');
  }
  assert.equal(new Person(place, 'host', {tries}).reason, 'tries');
});

test('when the own line breaks for the third time nobody else is blamed', async () => {
  for (const role of ['host', 'guest']) {
    const place = world({forgets: true});
    const {lan, minh} = await meet(place, {[role]: {tries: {count: 2}}});
    await bothAsked(lan, minh);
    const one = role === 'host' ? lan : minh;
    place.server.closed(place.server.sockets[role === 'host' ? 0 : 1], 1006);
    await one.is('ended');
    assert.deepEqual(one.state.ending, {reason: 'tries', own: true});
  }
});

test('a line that never opened: the server is asked why, and only then it is called unreachable', async () => {
  const never = () => { const socket = {send() {}, close() {}}; queueMicrotask(() => socket.onclose({code: 1006})); return socket; };
  const answers = [
    [async () => ({refuses: 'full', minutes: 1}), {reason: 'full'}],
    [async () => ({refuses: 'crowded', minutes: 1}), {reason: 'crowded'}],
    [async () => ({refuses: 'often', minutes: 2}), {reason: 'tooMany', minutes: 2, why: 'joins'}],
    [async () => ({refuses: 'traffic', minutes: 9}), {reason: 'tooMany', minutes: 9, why: 'traffic'}],
    [async () => ({refuses: 'often', minutes: 'x'}), {reason: 'tooMany', minutes: 1, why: 'joins'}],
    [async () => ({refuses: 'something new'}), {reason: 'unreachable'}], [async () => ({enabled: true}), {reason: 'unreachable'}],
    [async () => null, {reason: 'unreachable'}], [async () => { throw new Error('no network'); }, {reason: 'unreachable'}], [undefined, {reason: 'unreachable'}],
  ];
  for (const [askServer, ending] of answers) {
    for (const role of ['host', 'guest']) {
      const one = new Person(world(), role, {openSocket: never, askServer, join: {code: '000000'}});
      await one.is('ended');
      assert.deepEqual(one.state.ending, ending);
    }
  }
});

/* ---- Limits of the server ---- */

test('what is used up is named, before and while something goes through the server', async () => {
  for (const usedUp of ['day', 'month']) {
    const place = world({relayLimit: 0, usedUp});
    place.network.works = false;
    const {lan, minh} = await meet(place);
    await bothAsked(lan, minh);
    lan.session.approve();
    await minh.is('linking');
    await place.clock.pass(12100);
    await lan.is('ended');
    await minh.is('ended');
    for (const one of [lan, minh]) assert.deepEqual(one.state.ending, {reason: 'noRoute', usedUp});

    const enough = world({relayLimit: MiB});
    const people = await pair(enough, {host: {createPeer: () => null}});
    Object.assign(enough.server, {relayLimit: 0, usedUp});
    people.lan.session.sendText('x');
    for (const one of [people.lan, people.minh]) {
      await one.is('ended');
      assert.deepEqual(one.state.ending, {reason: 'relayUsed', usedUp});
    }
  }
  for (const reason of ['wrong', 'joins', 'paused', 'traffic']) {
    const guest = new Person(world({sendsTooMany: 2, reason}), 'guest', {join: {code: '000000'}});
    await guest.is('ended');
    assert.deepEqual(guest.state.ending, {reason: 'tooMany', minutes: 2, why: reason});
  }
});

test('the sender only hears "saved" when the other device is sure of it', async () => {
  for (const [keeps, change, kept] of [[true, {}, true], [undefined, {}, false], [true, {kept: undefined}, false], [true, {kept: 'yes'}, false]]) {
    const {lan, minh} = await pair(world());
    minh.takesEverything({keeps});
    const send = minh.session.sendRecord;
    // Older devices say nothing about it.
    minh.session.sendRecord = record => {
      const message = record[0] === 1 && JSON.parse(internals.fromUtf8(record.subarray(1)));
      send.call(minh.session, message?.op === 'saved' ? internals.jsonRecord({...message, ...change}) : record);
    };
    const t = lan.session.offer([file('a.txt', 'a')]);
    await lan.transfer(t, 'done');
    assert.equal(lan.transfers.get(t).kept, kept);
  }
});

/* ---- Sealed messages ---- */

test('a sealed message that was changed, repeated, left out or turned around ends the session', async () => {
  const flip = ({sealed}) => ({sealed: sealed.slice(0, -2) + (sealed.at(-2) === 'A' ? 'B' : 'A') + sealed.at(-1)});
  const attacks = {
    changed: body => [flip(body)], repeated: body => [body, body], plain: () => [{op: 'sdp', sdp: 'offer 0'}],
    leftOut: (body, count) => count === 1 ? [] : [body],
  };
  for (const [name, attack] of Object.entries(attacks)) {
    const place = world();
    let count = 0;
    place.server.change = (body, from) => from === 'host' && body.sealed ? attack(body, count++) : undefined;
    const {lan, minh} = await meet(place);
    await bothAsked(lan, minh);
    lan.session.approve();
    await minh.is('ended');
    assert.equal(minh.reason, 'broken', name);
    await until(() => lan.phase === 'ended', `${name}: the host to end too`);
  }
  // What the guest said comes back to it.
  const place = world();
  const {lan, minh} = await meet(place);
  await lan.is('asking');
  await minh.is('confirming');
  minh.session.sendSealed({op: 'welcome'});
  await until(() => lan.state.notice === 'broken', 'the host to refuse a sealed message before the yes');
});

test('the guest believes nothing before the welcome', async () => {
  const place = world();
  const {lan, minh} = await meet(place);
  await minh.is('confirming');
  await lan.is('asking');
  lan.session.sendSealed({op: 'sdp', sdp: 'offer 0'});
  await minh.is('ended');
  assert.equal(minh.reason, 'broken');
  assert.equal(place.network.peers.length, 0);
});

/* ---- The way ---- */

test('without a direct way everything goes through the server, sealed, or the reason is told', async () => {
  const place = world({relayLimit: 5 * MiB});
  place.network.works = false;
  const {lan, minh} = await meet(place);
  await bothAsked(lan, minh);
  lan.session.approve();
  await minh.is('linking');
  await place.clock.pass(11900);
  assert.equal(lan.phase, 'linking');
  await place.clock.pass(200);
  await lan.is('ready');
  await minh.is('ready');
  assert.deepEqual([lan.state.way, minh.state.way], ['relay', 'relay']);
  minh.takesEverything();
  lan.takesEverything();
  const sent = file('a.bin', 3 * MiB + 17);
  lan.session.sendText('Xin chào');
  lan.session.offer([sent]);
  minh.session.offer([file('b.txt', 'từ khách')]);
  await until(() => minh.saved.length && lan.saved.length, 'both files');
  assert.ok(minh.saved[0].bytes.equals(sent.content));
  assert.equal(lan.saved[0].bytes.toString(), 'từ khách');
  assert.deepEqual(minh.texts, ['Xin chào']);
  const wire = Buffer.concat(place.server.frames.map(([, frame]) => Buffer.from(frame)));
  assert.ok(!wire.includes(Buffer.from(sent.content.subarray(5000, 5100))));
  assert.ok(!wire.includes(Buffer.from('từ khách')));

  const poor = world({relayLimit: 0});
  poor.network.works = false;
  const people = await meet(poor);
  await bothAsked(people.lan, people.minh);
  people.lan.session.approve();
  await people.minh.is('linking');
  await poor.clock.pass(12100);
  await people.lan.is('ended');
  await people.minh.is('ended');
  assert.deepEqual([people.lan.reason, people.minh.reason], ['noRoute', 'noRoute']);
});

test('a device without WebRTC uses the server at once, or when the other one has waited long enough', async () => {
  const none = {createPeer: () => null};
  const quick = await pair(world(), {host: none});
  assert.deepEqual([quick.lan.state.way, quick.minh.state.way], ['relay', 'relay']);
  const place = world();
  const {lan, minh} = await meet(place, {guest: none});
  await bothAsked(lan, minh);
  lan.session.approve();
  await minh.is('linking');
  await place.clock.pass(12100);
  await minh.is('ready');
  assert.equal(lan.state.way, 'relay');
});

/** With an app over there that cannot go on, everything is as it was in version 3.11.0. */
const older = {core: oldShare};

test('with an older app a direct way that is lost for 8 seconds gives way to the server, and texts are not lost', async () => {
  for (const versions of [{guest: older}, {host: older}]) {
    const place = world();
    const {lan, minh} = await pair(place, versions);
    minh.takesEverything();
    place.network.lose();
    await place.clock.pass(7000);
    place.network.recover();
    await place.clock.pass(5000);
    assert.equal(lan.state.way, 'direct', 'back in time');

    let sent = 0;
    const t = lan.session.offer([file('lớn.bin', 30 * MiB, {read: async (offset, length) => { sent++; return new Uint8Array(length); }})]);
    await until(() => minh.transfers.get(t)?.moved > MiB, 'the first part');
    place.network.lose();
    lan.session.sendText('một');
    lan.session.sendText('hai');
    await place.clock.pass(8100);
    await until(() => lan.state.way === 'relay' && minh.state.way === 'relay', 'the server');
    await until(() => lan.seen.length === 2, 'both texts to be seen');
    assert.deepEqual(minh.texts, ['một', 'hai']);
    for (const one of [lan, minh]) assert.deepEqual([one.transfers.get(t).status, one.transfers.get(t).reason], ['failed', 'interrupted']);
    assert.equal(minh.aborted, 1);
    assert.ok(sent < 30);
    const next = lan.session.offer([file('nhỏ.txt', 'lại')]);
    await lan.transfer(next, 'done');
    assert.equal(minh.saved[0].name, 'nhỏ.txt');
  }
});

test('texts that arrived but were not answered in time are not shown twice', async () => {
  for (const guest of [older, {}]) {
    const place = world();
    const {lan, minh} = await pair(place, {guest});
    const answer = minh.session.sendRecord;
    minh.session.sendRecord = () => {};
    lan.session.sendText('một lần');
    await until(() => minh.texts.length === 1, 'the text');
    minh.session.sendRecord = answer;
    place.network.lose('failed');
    for (let i = 0; i < 60 && !lan.seen.length; i++) await place.clock.pass(250);
    assert.equal(lan.seen.length, 1);
    assert.deepEqual(minh.texts, ['một lần']);
  }
});

test('without a relay and with an older app a lost connection is the end, and unanswered texts are named', async () => {
  const place = world({relayLimit: 0});
  const {lan, minh} = await pair(place, {guest: older});
  place.network.lose();
  const id = lan.session.sendText('mất');
  await place.clock.pass(8100);
  await lan.is('ended');
  await minh.is('ended');
  assert.deepEqual([lan.reason, minh.reason], ['lost', 'lost']);
  assert.deepEqual(lan.unseen, [id]);
});

test('once connected directly the two go on without the server', async () => {
  const place = world();
  const {lan, minh} = await pair(place);
  for (const socket of place.server.sockets) place.server.closed(socket, 1006);
  await settle();
  lan.session.sendText('vẫn được');
  await until(() => minh.texts.length === 1, 'the text');
  lan.session.leave();
  await minh.is('ended');
  assert.equal(minh.reason, 'left');
});

test('someone who closes the page is said to have left, on both ways', async () => {
  for (const host of [{}, {createPeer: () => null}]) {
    const place = world();
    const {lan, minh} = await pair(place, {host});
    minh.session.leave();
    assert.equal(minh.reason, 'self');
    await lan.is('ended');
    assert.equal(lan.reason, 'left');
  }
  // The page is gone without a word: only the server and the network notice.
  for (const guest of [older, {}]) {
    const place = world();
    const {lan, minh} = await pair(place, {guest});
    minh.session.options.openSocket = () => { throw new Error('gone'); };
    place.server.closed(place.server.sockets[1], 1006);
    await settle();
    assert.equal(lan.phase, 'ready', 'perhaps only its line to the server broke');
    place.network.lose();
    if (guest === older) await place.clock.pass(1600);
    else {
      await place.clock.pass(119000);
      assert.deepEqual([lan.phase, lan.state.isBroken], ['ready', true], 'it may come back for two minutes');
      place.server.waitedLongEnough();
      await place.clock.pass(5000);
    }
    await lan.is('ended');
    assert.equal(lan.reason, guest === older ? 'left' : 'lost');
  }
});

/* ---- Relay records ---- */

test('a relayed record that was changed, repeated or left out ends the session', async () => {
  const flip = frame => { const copy = new Uint8Array(frame.slice(0)); copy[9] ^= 1; return copy.buffer; };
  for (const attack of [frame => [flip(frame)], frame => [frame, frame], (frame, count) => count === 0 ? [] : [frame]]) {
    const place = world();
    const {lan, minh} = await pair(place, {host: {createPeer: () => null}});
    let count = 0;
    place.server.change = (frame, from) => frame instanceof ArrayBuffer && from === 'host' ? attack(frame, count++) : undefined;
    lan.session.sendText('một');
    lan.session.sendText('hai');
    await minh.is('ended');
    assert.equal(minh.reason, 'broken');
    assert.ok(minh.texts.length <= 1);
  }
});

test('what does not fit through the server any more is refused before it starts', async () => {
  const place = world({relayLimit: MiB});
  const {lan, minh} = await pair(place, {host: {createPeer: () => null}});
  minh.onTransfer = null;
  assert.throws(() => lan.session.offer([file('a', 1.2 * MiB)]), ({reason, detail}) => reason === 'overLimit' && detail.left >= MiB);
  const t = lan.session.offer([file('a', MiB)]);
  await minh.transfer(t, 'offered');
  assert.throws(() => minh.session.offer([file('b', MiB)]), ({reason}) => reason === 'overLimit', 'the running one counts too');
  minh.takesEverything();
  minh.session.accept(t, minh.sink());
  await lan.transfer(t, 'done');
  assert.equal(minh.saved[0].bytes.length, MiB, 'exactly the limit still passes');
  assert.throws(() => lan.session.offer([file('a', MiB / 2)]), ({reason}) => reason === 'overLimit');
  assert.ok(lan.session.state.relayLeft < MiB / 8);
  lan.session.sendText('còn chỗ cho chữ');
  await until(() => lan.seen.length === 1, 'the text');

  // A server that counts differently still ends it with a clear reason.
  place.server.relayLimit = 0;
  minh.session.sendText('x');
  await minh.is('ended');
  assert.equal(minh.reason, 'relayUsed');
});

/* ---- Files ---- */

test('files arrive whole and in order, both ways at once, empty ones too', async () => {
  const {lan, minh} = await pair(world());
  minh.takesEverything();
  lan.takesEverything();
  const files = [file('rỗng.txt', ''), file('một.bin', 1), file('đúng.bin', 61440), file('hơn.bin', 61441), file('to.bin', 3 * MiB + 1), file('cuối.txt', '')];
  const out = lan.session.offer(files);
  const back = minh.session.offer([file('ngược.bin', 2 * MiB)]);
  assert.deepEqual([out % 2, back % 2], [0, 1]);
  await lan.transfer(out, 'done');
  await minh.transfer(back, 'done');
  assert.deepEqual(minh.saved.map(({name}) => name), files.map(({name}) => name));
  minh.saved.forEach(({bytes: got}, index) => assert.ok(got.equals(files[index].content), files[index].name));
  assert.equal(lan.saved[0].bytes.length, 2 * MiB);
  assert.equal(lan.transfers.get(out).moved, lan.transfers.get(out).total);
  assert.equal(lan.session.offer([file('nữa', 1)]), out + 2);
});

test('nothing is sent before the yes, and a no is told', async () => {
  const {lan, minh} = await pair(world());
  let read = 0;
  const t = lan.session.offer([file('a.txt', 10, {read: async () => { read++; return new Uint8Array(10); }})]);
  await minh.transfer(t, 'offered');
  await settle();
  assert.equal(read, 0);
  assert.throws(() => lan.session.offer([file('b', 1)]), {reason: 'busy'});
  minh.session.decline(t);
  await lan.transfer(t, 'declined');
  assert.equal(lan.transfers.get(t).by, 'them');
  assert.equal(minh.session.accept(t, minh.sink()), false);
  minh.takesEverything();
  await lan.transfer(lan.session.offer([file('b', 1)]), 'done');
});

test('either side can stop a transfer at every point, and the next one still works', async () => {
  const moments = {
    offered: transfer => transfer.status === 'offered', started: transfer => transfer.status === 'moving',
    midway: transfer => transfer.moved > 2 * MiB, finishing: transfer => transfer.status === 'finishing',
  };
  for (const host of [{}, {createPeer: () => null}]) {
    for (const [moment, reached] of Object.entries(moments)) {
      for (const who of ['lan', 'minh']) {
        const people = await pair(world(), {host});
        const {lan, minh} = people;
        minh.takesEverything();
        const accept = minh.onTransfer;
        if (moment === 'offered') minh.onTransfer = null;
        let stopped = false;
        const watch = person => {
          const before = person.onTransfer;
          person.onTransfer = transfer => {
            before?.(transfer);
            if (!stopped && person === people[who] && reached(transfer)) {
              stopped = true;
              queueMicrotask(() => person.session.cancel(transfer.t));
            }
          };
        };
        watch(lan);
        watch(minh);
        const t = lan.session.offer([file('a.bin', 1000), file('to.bin', 0, {size: 20 * MiB, read: async (offset, length) => new Uint8Array(length)})]);
        const over = ['cancelled', 'done']; // At the very end it can be too late to stop.
        await until(() => over.includes(lan.transfers.get(t)?.status) && over.includes(minh.transfers.get(t)?.status), `${moment} ${who}`);
        assert.ok(stopped);
        if (moment !== 'finishing') {
          assert.deepEqual([lan, minh].map(one => one.transfers.get(t).status), ['cancelled', 'cancelled'], `${moment} ${who}`);
          assert.equal(people[who].transfers.get(t).by, 'me');
          assert.equal(minh.saved.length, 0);
          if (moment !== 'offered') { await settle(); assert.equal(minh.aborted, 1, 'what was saved so far is thrown away'); }
        }
        minh.onTransfer = accept;
        lan.onTransfer = null;
        minh.saved.length = 0;
        const next = lan.session.offer([file('sau.txt', 'được')]);
        await lan.transfer(next, 'done');
        assert.equal(minh.saved[0].bytes.toString(), 'được');
      }
    }
  }
});

test('a slow receiver never has more than 8 MiB on the way, and gets everything', async () => {
  for (const [host, window] of [[{}, 8 * MiB], [{createPeer: () => null}, 4 * MiB]]) {
    const {lan, minh} = await pair(world(), {host});
    let open;
    let gate = new Promise(resolve => { open = resolve; });
    let written = 0;
    minh.takesEverything({write: async data => { await gate; written += data.length; }});
    let read = 0;
    const size = 24 * MiB;
    const t = lan.session.offer([file('to.bin', 0, {size, read: async (offset, length) => { read = offset + length; return new Uint8Array(length); }})]);
    await until(() => lan.session.sending.sent > window - 61440, 'the sender to stop');
    await settle();
    assert.ok(lan.session.sending.sent <= window, `${lan.session.sending.sent} on the way`);
    assert.ok(read <= window + 2 * MiB);
    assert.equal(written, 0);
    assert.equal(lan.transfers.get(t).moved, 0, 'only what was saved counts');
    const {clock} = lan.world;
    open();
    for (gate = null; lan.transfers.get(t).status !== 'done';) await clock.pass(50);
    assert.equal(written, size);
  }
});

test('a file that changed, shrank or disappeared stops the transfer on both sides', async () => {
  const reads = [async () => { throw new Error('NotReadableError'); }, async (offset, length) => new Uint8Array(length - 1), async () => null];
  for (const read of reads) {
    const {lan, minh} = await pair(world());
    minh.takesEverything();
    const good = file('a', 2 * MiB);
    const t = lan.session.offer([good, file('b', 2 * MiB, {read: (offset, length) => offset === 0 ? good.read(0, length) : read(offset, length)})]);
    await lan.transfer(t, 'failed');
    await minh.transfer(t, 'failed');
    assert.deepEqual([lan.transfers.get(t).reason, minh.transfers.get(t).reason, minh.transfers.get(t).by], ['changed', 'error', 'them']);
    await settle();
    assert.equal(minh.aborted, 1);
    assert.equal(minh.saved.length, 0);
  }
});

test('a disk that is full or fails stops the transfer, and the sender learns why', async () => {
  const full = Object.assign(new Error('full'), {reason: 'space'});
  const failures = [[{write: async () => { throw full; }}, 'space'], [{start: () => { throw new Error('no'); }}, 'error'], [{end: async () => { throw new Error('no'); }}, 'error'], [{finish: async () => { throw full; }}, 'space']];
  for (const [more, reason] of failures) {
    const {lan, minh} = await pair(world());
    minh.takesEverything(more);
    const t = lan.session.offer([file('a', 100), file('b', 100)]);
    await lan.transfer(t, 'failed');
    assert.deepEqual([lan.transfers.get(t).reason, minh.transfers.get(t).reason], [reason, reason]);
  }
});

test('the end during a transfer stops it on both sides and throws away what was saved', async () => {
  const {lan, minh} = await pair(world());
  minh.takesEverything();
  const t = lan.session.offer([file('a', 9 * MiB)]);
  await until(() => minh.transfers.get(t)?.moved > MiB, 'the first part');
  lan.session.leave();
  await minh.is('ended');
  await settle();
  assert.deepEqual([lan.transfers.get(t).reason, minh.transfers.get(t).reason, minh.aborted], ['ended', 'ended', 1]);
});

/* ---- A device that does not keep to the rules ---- */

test('records that are not allowed end the session or the transfer, and never write too much', async () => {
  const {jsonRecord, dataRecord} = internals;
  const offer = (t, files) => jsonRecord({op: 'offer', t, files});
  const one = {name: 'a', size: 5, type: ''};
  const ends = {
    'an empty record': [new Uint8Array(0)], 'an unknown kind': [Uint8Array.of(3, 1)], 'broken JSON': [Uint8Array.of(1, 123)], 'broken UTF-8': [Uint8Array.of(1, 34, 0xc0, 0x80, 34)],
    'no operation': [jsonRecord({})], 'data for nothing': [dataRecord(2, new Uint8Array(4))], 'a number of the wrong side': [offer(1, [one])],
    'number 0': [offer(0, [one])], 'no files': [offer(2, [])], 'too many files': [offer(2, Array(201).fill(one))], 'a negative size': [offer(2, [{...one, size: -1}])],
    'a size that is no number': [offer(2, [{...one, size: '5'}])], 'sizes that add up to too much': [offer(2, [{...one, size: 2 ** 53 - 1}, one])], 'a second offer': [offer(2, [one]), offer(4, [one])],
    'data before the yes': [offer(2, [one]), dataRecord(2, new Uint8Array(5))], 'an answer to nothing': [jsonRecord({op: 'accept', t: 1})],
    'an empty text': [jsonRecord({op: 'text', id: 1, text: ''})], 'a text that is too long': [jsonRecord({op: 'text', id: 1, text: 'x'.repeat(10001)})], 'a text without a number': [jsonRecord({op: 'text', text: 'a'})],
    'too much JSON': [jsonRecord({op: 'text', id: 1, text: 'x'.repeat(61440)})], 'too much data': [dataRecord(2, new Uint8Array(61441))],
  };
  for (const [name, records] of Object.entries(ends)) {
    const {lan, minh} = await pair(world());
    for (const record of records) lan.session.channel.send(record);
    await minh.is('ended');
    assert.equal(minh.reason, 'broken', name);
    assert.deepEqual(minh.texts, []);
  }

  const start = [offer(2, [one, one]), null];
  const wrong = {
    'more than the size': [jsonRecord({op: 'file', t: 2, index: 0}), dataRecord(2, new Uint8Array(6))], 'less than the size': [jsonRecord({op: 'file', t: 2, index: 0}), dataRecord(2, new Uint8Array(4)), jsonRecord({op: 'file', t: 2, index: 1})],
    'data before a file': [dataRecord(2, new Uint8Array(1))], 'files out of order': [jsonRecord({op: 'file', t: 2, index: 1})], 'the end too early': [jsonRecord({op: 'file', t: 2, index: 0}), dataRecord(2, new Uint8Array(5)), jsonRecord({op: 'sent', t: 2})],
  };
  for (const [name, records] of Object.entries(wrong)) {
    const {lan, minh} = await pair(world());
    minh.takesEverything();
    lan.session.lastSent = 2;
    for (const record of [...start, ...records]) {
      if (record) lan.session.channel.send(record);
      else await minh.transfer(2, 'moving');
    }
    await minh.transfer(2, 'failed');
    assert.equal(minh.saved.length, 0, name);
    assert.equal(minh.phase, 'ready', name);
    lan.session.channel.send(dataRecord(2, new Uint8Array(1)));
    await settle();
    assert.equal(minh.phase, 'ready', 'what was still on the way is ignored');
  }
});

test('a sender that does not wait for answers is cut off before it fills the memory', async () => {
  const {lan, minh} = await pair(world());
  minh.takesEverything({write: () => new Promise(() => {})});
  const t = lan.session.offer([file('a', 0, {size: 100 * MiB, read: () => new Promise(() => {})})]);
  await minh.transfer(t, 'moving');
  lan.session.channel.send(internals.jsonRecord({op: 'file', t, index: 0}));
  for (let i = 0; i < 300; i++) lan.session.channel.send(internals.dataRecord(t, new Uint8Array(61440)));
  await minh.is('ended');
  assert.equal(minh.reason, 'broken');
});

test('answers for more than was sent end the session', async () => {
  const {lan, minh} = await pair(world());
  minh.onTransfer = null;
  const t = lan.session.offer([file('a', 100, {read: () => new Promise(() => {})})]);
  await minh.transfer(t, 'offered');
  minh.session.channel.send(internals.jsonRecord({op: 'accept', t}));
  minh.session.channel.send(internals.jsonRecord({op: 'got', t, bytes: 100}));
  await lan.is('ended');
  assert.equal(lan.reason, 'broken');
});

/* ---- Texts and names ---- */

test('texts arrive as they were written, and only within the limit', async () => {
  const {lan, minh} = await pair(world());
  const texts = ['Chào 👋🏽 bạn', '<img src=x onerror=alert(1)>', 'https://example.com/?a=1&b=2', '\u0001'.repeat(10000), '𝒳'.repeat(10000), ' hai\ndòng '];
  for (const text of texts) lan.session.sendText(text);
  await until(() => lan.seen.length === texts.length, 'all to be seen');
  assert.deepEqual(minh.texts, texts);
  assert.throws(() => lan.session.sendText(''), {reason: 'empty'});
  assert.throws(() => lan.session.sendText('x'.repeat(10001)), {reason: 'tooLong'});
  lan.session.leave();
  assert.throws(() => lan.session.sendText('x'), {reason: 'notReady'});
});

test('file names from the other side cannot lead anywhere', async () => {
  const names = {
    '../../etc/passwd': 'passwd', 'C:\\Windows\\a.exe': 'a.exe', '..': 'file', '': 'file', 'CON': '_CON', 'nul.txt': '_nul.txt', '.bashrc': 'bashrc',
    'ảnh\u202Egpj.exe': 'ảnhgpj.exe', 'a<b>:"|?*.txt': 'a_b______.txt', 'báo cáo.pdf ': 'báo cáo.pdf', 'a\u0000b': 'ab', 'a.': 'a',
  };
  for (const [name, clean] of Object.entries(names)) assert.equal(share.cleanFileName(name), clean, name);
  const long = share.cleanFileName(`${'ế'.repeat(500)}.docx`);
  assert.ok(long.endsWith('ế.docx') && Array.from(long).length === 120);
  assert.equal(share.cleanName(`  Máy\u202e của\n Lan ${'x'.repeat(80)}`).length, 40);

  const {lan, minh} = await pair(world());
  const list = Array.from({length: 200}, (_, index) => file(`${index} ${'ế'.repeat(300)}.txt`, 1));
  const t = lan.session.offer(list);
  await minh.transfer(t, 'offered');
  assert.equal(minh.transfers.get(t).files.length, 200);
  assert.ok(minh.transfers.get(t).files[199].name.startsWith('199 ế'));
  assert.throws(() => minh.session.offer([...list, file('b', 1)]), {reason: 'tooManyFiles'});
});

test('own text coding agrees with the usual one', () => {
  const samples = ['', 'a', 'ế', '€', '🙂', 'a\u0000z', '\ud800', '\uffff', 'Tiếng Việt '.repeat(50)];
  for (const text of samples) {
    const expected = new TextEncoder().encode(text);
    assert.deepEqual(internals.utf8(text), expected);
    assert.equal(internals.fromUtf8(expected), new TextDecoder('utf-8', {ignoreBOM: true}).decode(expected));
  }
  for (const wrong of [[0x80], [0xc0, 0x80], [0xe0, 0x80, 0x80], [0xed, 0xa0, 0x80], [0xf4, 0x90, 0x80, 0x80], [0xe1, 0x80], [0xff]]) {
    assert.throws(() => internals.fromUtf8(Uint8Array.from(wrong)));
  }
  for (let length = 0; length < 40; length++) {
    const value = webcrypto.getRandomValues(new Uint8Array(length));
    assert.equal(internals.toBase64Url(value), Buffer.from(value).toString('base64url'));
    assert.deepEqual(internals.fromBase64Url(internals.toBase64Url(value)), value);
  }
});

test('the file has no page code and also loads as a plain script', () => {
  const code = readFileSync(new URL('../ClipCascade_Backend/src/main/resources/static/assets/js/share-core.js', import.meta.url), 'utf8');
  assert.doesNotMatch(code.replace(/\/\*[\s\S]*?\*\//g, ''), /\b(?:document|window|navigator|localStorage|fetch|console)\b/);
  assert.doesNotMatch(code, /TextDecoder\(|TextEncoder\(|\\p\{|\.at\(/, 'not in every app');
  const root = {};
  new Function('globalThis', 'module', code)(root, undefined);
  assert.equal(typeof root.ClipCascadeShare.Session, 'function');
});
