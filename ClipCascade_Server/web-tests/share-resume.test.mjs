// Run with: node --test ClipCascade_Server/web-tests/share-resume.test.mjs
// Two devices on the Share page that lose the network in the middle of everything, see docs/v1/SHARE.md.
import assert from 'node:assert/strict';
import test from 'node:test';
import {file, meet, oldShare, pair, patientCrypto, settle, share, until, world} from './share-world.mjs';

const {internals} = share;
const KiB = 1024;
const MiB = 1024 * KiB;

/* ---- Help ---- */

/** Cryptography that notices when one key is ever used twice with the same nonce, whoever does it. */
function watchedCrypto(used) {
  const crypto = patientCrypto();
  return {...crypto, async cipher(key) {
    const {seal, open} = await crypto.cipher(key);
    const name = Buffer.from(key).toString('base64');
    return {open, seal(nonce, plain) {
      const use = `${name} ${Buffer.from(nonce).toString('hex')}`;
      assert.ok(!used.has(use), 'a key met the same nonce twice');
      used.add(use);
      return seal(nonce, plain);
    }};
  }};
}

async function connect(place, {host = {}, guest = {}, scanned = true} = {}) {
  place.used = new Set();
  const people = await pair(place, {scanned, host: {crypto: watchedCrypto(place.used), ...host}, guest: {crypto: watchedCrypto(place.used), ...guest}});
  return people;
}
const noWebRtc = {createPeer: () => null};
const lineOf = (place, {role}) => place.server.sockets.findLast(socket => socket.isOpen && socket.role === role);
function cutLine(place, person) {
  const line = lineOf(place, person);
  if (line) place.server.closed(line, 1006);
}
/** Nothing gets through any more, and nobody says so. */
function silence(place, person) {
  const line = lineOf(place, person);
  if (line) line.tell = line.send = () => {};
}
function cutChannel(place) {
  for (const peer of place.network.peers) {
    if (peer.isClosed || peer.isCut) continue;
    peer.isCut = true;
    if (peer.channel?.readyState === 'open') peer.channel.send = () => {};
    place.network.become(peer, peer.channel?.readyState === 'open' ? 'disconnected' : 'failed'); // One that is only being made never opens.
  }
}
/** Time goes by until this is so. */
async function during(place, condition, {ms = 60000, step = 250, what = String(condition)} = {}) {
  for (let gone = 0; gone <= ms; gone += step) {
    for (let i = 0; i < 25; i++) {
      if (condition()) return gone;
      await new Promise(resolve => setImmediate(resolve));
    }
    if (condition()) return gone;
    await place.clock.pass(step);
  }
  throw new Error(`Waited ${ms} ms for: ${typeof what === 'function' ? what() : what}`);
}
/** Runs once when the given number of records has gone, on whichever way. */
function afterRecords(place, count, run) {
  let gone = 0;
  const step = () => { if (++gone === count) run(); };
  const take = place.server.take.bind(place.server);
  place.server.take = (socket, data) => { take(socket, data); if (typeof data !== 'string') step(); };
  const make = place.network.channel.bind(place.network);
  const watch = channel => {
    const {send} = channel;
    channel.send = function (data) { send.call(this, data); step(); };
    return channel;
  };
  place.network.channel = label => watch(make(label));
  for (const {channel} of place.network.peers) if (channel) watch(channel);
}
const tell = people => JSON.stringify(Object.values(people).map(({state, transfers}) => [state.phase, state.ending?.reason, state.ending?.error?.stack, state.isBroken, state.way,
  [...transfers.values()].map(({t, status, reason, moved, isPaused}) => [t, status, reason, moved, isPaused])]));
const isDone = (person, t) => person.transfers.get(t)?.status === 'done';

/* ---- A cut at many places, of every kind ---- */

const cuts = {
  'the line of the host': (place, {lan}) => cutLine(place, lan),
  'the line of the guest': (place, {minh}) => cutLine(place, minh),
  'both lines': (place, {lan, minh}) => { cutLine(place, lan); cutLine(place, minh); },
  'the direct way': place => cutChannel(place),
  'everything': (place, {lan, minh}) => { cutChannel(place); cutLine(place, minh); cutLine(place, lan); },
  'everything of the host, unnoticed': (place, {lan}) => { cutChannel(place); silence(place, lan); },
  'everything of the guest, unnoticed': (place, {minh}) => { cutChannel(place); silence(place, minh); },
  'the direct way, and later the line of the guest': (place, {minh}) => { cutChannel(place); place.clock.setTimeout(() => cutLine(place, minh), 4500); },
  'the line of the host, and later the direct way': (place, {lan}) => { cutLine(place, lan); place.clock.setTimeout(() => cutChannel(place), 700); },
  'the same line twice': (place, {lan}) => { cutLine(place, lan); cutChannel(place); place.clock.setTimeout(() => cutLine(place, lan), 900); },
};
for (const [way, options] of Object.entries({direct: {}, relay: {host: noWebRtc}})) {
  for (const [name, cut] of Object.entries(cuts)) {
    test(`${name} breaks at any moment, ${way}: files and texts of both sides arrive whole and once`, async () => {
      for (const after of [1, 3, 7, 25, 60, 110]) {
        const place = world();
        const people = await connect(place, options);
        const {lan, minh} = people;
        let isCut = false;
        lan.takesEverything();
        minh.takesEverything();
        const what = `after ${after} records`;
        afterRecords(place, after, () => { isCut = true; cut(place, people); });
        const files = [file('một.bin', 3 * MiB + 5), file('rỗng', ''), file('hai.txt', 'hai'), file('ba.bin', 700 * KiB)];
        const back = [file('ngược.bin', 2 * MiB + 1)];
        const there = lan.session.offer(files);
        const here = minh.session.offer(back);
        lan.session.sendText('một');
        minh.session.sendText('một, từ khách');
        await during(place, () => isDone(lan, there) && isDone(minh, here), {what: () => `${what}: both to be done, not ${tell(people)}`});
        assert.ok(isCut, what);
        lan.session.sendText('hai');
        await during(place, () => lan.seen.length === 2 && minh.seen.length === 1, {what: `${what}: the texts`});
        assert.deepEqual(minh.saved.map(({name: one}) => one), files.map(({name: one}) => one), what);
        minh.saved.forEach(({bytes}, index) => assert.ok(bytes.equals(files[index].content), `${what}: ${files[index].name}`));
        assert.ok(lan.saved.length === 1 && lan.saved[0].bytes.equals(back[0].content), what);
        assert.deepEqual([minh.texts, lan.texts], [['một', 'hai'], ['một, từ khách']], what);
        assert.equal((lan.aborted ?? 0) + (minh.aborted ?? 0), 0, what);
        for (const one of [lan, minh]) {
          assert.deepEqual([one.phase, one.state.isBroken], ['ready', false], what);
          // The number was compared once, and never a second time.
          assert.equal(new Set(one.events.map(({state}) => state?.number).filter(Boolean)).size, 1, what);
        }
      }
    });
  }
}

/* ---- What the person sees and may do meanwhile ---- */

/** A file of zeros that is never in memory as a whole. */
const zeros = (name, size, more = {}) => ({name, size, type: '', read: async (offset, length) => new Uint8Array(length), ...more});
/** Halfway through a file that goes one way, until something cuts it. */
async function halfway(place, options, size = 20 * MiB) {
  const people = await connect(place, options);
  const {lan, minh} = people;
  lan.takesEverything();
  minh.takesEverything();
  const t = lan.session.offer([zeros('to.bin', size)]);
  await until(() => minh.transfers.get(t)?.moved > size / 4, 'a part of it');
  return {...people, t};
}
const noNetwork = () => { throw new Error('no network'); };
/** This device is somewhere without any network. The function that comes back brings it out again. */
function goAway(place, person) {
  const {openSocket} = person.session.options;
  person.session.options.openSocket = noNetwork;
  cutChannel(place);
  cutLine(place, person);
  return () => { person.session.options.openSocket = openSocket; person.session.refresh(); };
}

test('while there is no network both sides know it, keep the transfer, and what is written goes later', async () => {
  const place = world();
  const {lan, minh, t} = await halfway(place);
  const back = goAway(place, minh);
  await during(place, () => lan.state.isBroken && minh.state.isBroken, {what: 'both to notice'});
  for (const one of [lan, minh]) {
    assert.deepEqual([one.phase, one.transfers.get(t).status, one.transfers.get(t).isPaused], ['ready', 'moving', true]);
  }
  const {moved} = minh.transfers.get(t);
  assert.throws(() => lan.session.offer([file('x', 1)]), {reason: 'busy'});
  assert.equal(lan.session.sendText('gửi lúc mất mạng'), 1);
  minh.session.sendText('mình cũng vậy');
  await place.clock.pass(100000);
  assert.deepEqual([lan.phase, minh.phase, lan.texts, minh.texts], ['ready', 'ready', [], []]);
  back();
  await during(place, () => isDone(lan, t));
  assert.ok(moved > 0 && minh.transfers.get(t).moved === 20 * MiB);
  await during(place, () => lan.seen.length && minh.seen.length);
  assert.deepEqual([lan.texts, minh.texts], [['mình cũng vậy'], ['gửi lúc mất mạng']]);
});

test('what has arrived is not sent again', async () => {
  for (const options of [{}, {host: noWebRtc}]) {
    const place = world();
    let read = 0;
    const {lan, minh} = await connect(place, options);
    let written = 0;
    minh.takesEverything({write: ({length}) => { written += length; }});
    const size = 60 * MiB;
    const t = lan.session.offer([zeros('to.bin', size, {read: async (offset, length) => { read += length; return new Uint8Array(length); }})]);
    for (let part = 1; part <= 5; part++) {
      await during(place, () => minh.transfers.get(t)?.moved > size * part / 6, {what: `part ${part}`});
      if (options.host) cutLine(place, part % 2 ? lan : minh);
      else { cutChannel(place); cutLine(place, lan); }
      await during(place, () => lan.state.isBroken || minh.state.isBroken);
      await during(place, () => !lan.state.isBroken && !minh.state.isBroken);
    }
    await during(place, () => isDone(lan, t));
    assert.equal(written, size, 'every byte once');
    assert.ok(read < size + 5 * 10 * MiB, `${Math.round((read - size) / MiB)} MiB twice after five cuts`);
  }
});

test('after two minutes without any way it ends, and each side says whose line it was', async () => {
  const place = world();
  const {lan, minh, t} = await halfway(place);
  goAway(place, minh);
  await during(place, () => lan.state.isBroken && minh.state.isBroken);
  await place.clock.pass(110000);
  assert.deepEqual([lan.phase, minh.phase], ['ready', 'ready']);
  await place.clock.pass(15000);
  assert.deepEqual(minh.state.ending, {reason: 'lost', own: true});
  place.server.waitedLongEnough();
  await lan.is('ended');
  assert.deepEqual(lan.state.ending, {reason: 'lost'});
  for (const one of [lan, minh]) assert.deepEqual([one.transfers.get(t).status, one.transfers.get(t).reason], ['failed', 'ended']);
  assert.equal(minh.aborted, 1);
});

test('either side can stop a transfer or leave while it waits, and the other one hears it afterwards', async () => {
  for (const options of [{}, {host: noWebRtc}]) {
    for (const who of ['lan', 'minh']) {
      const place = world();
      const {t, ...people} = await halfway(place, options);
      const {lan, minh} = people;
      const other = who === 'lan' ? minh : lan;
      const back = goAway(place, minh);
      await during(place, () => lan.state.isBroken && minh.state.isBroken);
      people[who].session.cancel(t);
      assert.deepEqual([people[who].transfers.get(t).status, other.transfers.get(t).status], ['cancelled', 'moving']);
      await place.clock.pass(3000);
      back();
      await during(place, () => other.transfers.get(t).status === 'cancelled');
      assert.equal(other.transfers.get(t).by, 'them');
      assert.equal(minh.aborted, 1);
      const next = lan.session.offer([file('sau.txt', 'được')]);
      await during(place, () => isDone(lan, next));
    }
  }
  const place = world();
  const {lan, minh} = await halfway(place);
  goAway(place, minh);
  await during(place, () => lan.state.isBroken);
  lan.session.leave();
  assert.equal(lan.reason, 'self');
});

test('a yes and a no given while there is no network count afterwards', async () => {
  for (const isYes of [true, false]) {
    const place = world();
    const {lan, minh} = await connect(place);
    minh.saved = [];
    const t = lan.session.offer([file('a.txt', 'nội dung')]);
    await minh.transfer(t, 'offered');
    const back = goAway(place, minh);
    await during(place, () => lan.state.isBroken && minh.state.isBroken);
    if (isYes) minh.session.accept(t, minh.sink());
    else minh.session.decline(t);
    back();
    await during(place, () => lan.transfers.get(t).status === (isYes ? 'done' : 'declined'));
    if (isYes) assert.equal(minh.saved[0].bytes.toString(), 'nội dung');
  }
});

test('an offer, an answer or an end that got lost with the way is said again', async () => {
  // The very record with this word is the last one that goes, or the first one that does not arrive.
  for (const word of ['offer', 'accept', 'decline', 'cancel', 'sent', 'saved', 'file', 'got', 'text', 'seen']) {
    for (const isLost of [true, false]) {
      const place = world();
      const {lan, minh} = await connect(place);
      let broken = false;
      for (const one of [lan, minh]) {
        const {sendRecord} = one.session;
        one.session.sendRecord = record => {
          const message = record[0] === 1 && JSON.parse(internals.fromUtf8(record.subarray(1)));
          if (broken || message?.op !== word) return sendRecord.call(one.session, record);
          broken = true;
          if (isLost) cutChannel(place);
          sendRecord.call(one.session, record);
          if (!isLost) setImmediate(() => setImmediate(() => cutChannel(place)));
        };
      }
      if (word === 'decline') minh.onTransfer = ({t, direction, status}) => { if (direction === 'in' && status === 'offered') queueMicrotask(() => minh.session.decline(t)); };
      else minh.takesEverything();
      lan.session.sendText('chữ');
      const t = lan.session.offer([file('a.bin', 600 * KiB), file('b.bin', 600 * KiB)]);
      if (word === 'cancel') { await until(() => minh.transfers.get(t), 'the offer'); lan.session.cancel(t); }
      const end = {decline: 'declined', cancel: 'cancelled'}[word] ?? 'done';
      const what = `${word}, ${isLost ? 'lost' : 'arrived'}`;
      await during(place, () => lan.transfers.get(t).status === end && minh.transfers.get(t)?.status === end && lan.seen.length === 1, {what: () => `${what} ${tell({lan, minh})}`});
      assert.ok(broken, what);
      assert.deepEqual(minh.texts, ['chữ'], what);
      if (end === 'done') assert.equal(minh.saved.length, 2, what);
      minh.takesEverything();
      await during(place, () => !lan.state.isBroken && !minh.state.isBroken);
      const next = lan.session.offer([file('c.txt', 'tiếp')]);
      await during(place, () => isDone(lan, next), {what: `${what}, the next one`});
    }
  }
});

/* ---- From one way to the other ---- */

test('from direct to the server and back to direct in one transfer, and then the server carries nothing', async () => {
  const place = world();
  const {lan, minh} = await connect(place);
  minh.takesEverything();
  // Each piece takes a second, or it would be over before any time has passed.
  const t = lan.session.offer([zeros('to.bin', 150 * MiB, {read: async (offset, length) => { await new Promise(resolve => place.clock.setTimeout(resolve, 1000)); return new Uint8Array(length); }})]);
  await during(place, () => minh.transfers.get(t)?.moved > 5 * MiB);
  place.network.works = false; // From now on no direct way can be made.
  cutChannel(place);
  await during(place, () => lan.state.way === 'relay' && !lan.state.isBroken && minh.transfers.get(t).moved > 12 * MiB);
  assert.ok(place.server.relayed > 5 * MiB);
  place.network.works = true;
  await during(place, () => lan.state.way === 'direct' && minh.state.way === 'direct', {ms: 80000});
  const {relayed} = place.server;
  assert.ok(relayed < 100 * MiB);
  await during(place, () => isDone(lan, t), {ms: 119000});
  assert.equal(place.server.relayed, relayed);
});

test('what does not fit through the server waits for a direct way, and says so when none comes', async () => {
  for (const comesBack of [true, false]) {
    const place = world({relayLimit: 5 * MiB});
    const {lan, minh, t} = await halfway(place, {}, 60 * MiB);
    place.network.works = false;
    cutChannel(place);
    await during(place, () => lan.state.way === 'relay' && lan.transfers.get(t).isTooLarge && minh.transfers.get(t).isPaused);
    assert.ok(place.server.relayed < 10 * KiB, 'nothing of it goes through the server');
    lan.session.sendText('chữ vẫn đi được');
    await during(place, () => lan.seen.length === 1);
    const small = minh.session.offer([file('nhỏ', 1000)]);
    await during(place, () => isDone(minh, small), {what: 'what does fit'});
    place.network.works = comesBack;
    if (comesBack) {
      await during(place, () => isDone(lan, t), {ms: 70000});
      assert.equal(lan.state.way, 'direct');
    } else {
      await place.clock.pass(121000);
      assert.deepEqual([lan, minh].map(one => [one.phase, one.transfers.get(t).status, one.transfers.get(t).reason]), [['ready', 'failed', 'overLimit'], ['ready', 'failed', 'overLimit']]);
    }
  }
});

test('when the network comes and goes for hours the server never has a reason to send anybody away', async () => {
  for (const relayLimit of [-1, 0]) {
    const place = world({relayLimit});
    const {lan, minh} = await connect(place);
    minh.takesEverything();
    let next = 0;
    let t = lan.session.offer([file('a', 1000)]);
    for (let round = 0; round < 60; round++) {
      cutChannel(place);
      cutLine(place, round % 3 ? lan : minh);
      await place.clock.pass(round % 4 === 0 ? 300 : 9000);
      if (isDone(lan, t)) { t = lan.session.offer([file(String(next++), 1000)]); }
    }
    await during(place, () => !lan.state.isBroken && !minh.state.isBroken && isDone(lan, t), {ms: 110000});
    assert.ok(place.server.leastTalkLeft >= 0);
    assert.ok(minh.session.relayTurn > (relayLimit ? 5 : -1));
  }
});

test('a direct way does not need the server, also when that has forgotten the two', async () => {
  const place = world();
  const {lan, minh, t} = await halfway(place);
  place.server.rooms.clear(); // It was started anew.
  for (const one of [lan, minh]) { lineOf(place, one).room = null; cutLine(place, one); }
  await place.clock.pass(3000);
  await during(place, () => isDone(lan, t));
  assert.deepEqual([lan.phase, minh.phase, lan.state.way], ['ready', 'ready', 'direct']);
  assert.equal(place.server.rooms.size, 0, 'nobody can come in through a room that was made by mistake');
  lan.session.sendText('vẫn được');
  await during(place, () => minh.texts.length === 1);
  cutChannel(place);
  await place.clock.pass(6000);
  assert.deepEqual([lan.reason, minh.reason], ['lost', 'lost'], 'now there is nothing left that could bring them together');
});

test('looking at another app for a moment does not disturb a transfer', async () => {
  const place = world();
  const {lan, minh, t} = await halfway(place, {host: noWebRtc});
  const lines = place.server.sockets.length;
  for (const one of [lan, minh]) one.session.refresh();
  await during(place, () => isDone(lan, t));
  assert.equal(place.server.sockets.length, lines);
  await place.clock.pass(20000);
  minh.session.refresh(); // Nothing has come for a while, so this line may be dead.
  await until(() => lan.state.isBroken, 'the new line');
  await during(place, () => !lan.state.isBroken && !minh.state.isBroken);
  assert.equal(place.server.sockets.length, lines + 1);
});

test('files that were picked while the way was gone are offered as soon as there is one, also after others were stopped', async () => {
  for (const options of [{}, {host: noWebRtc}]) {
    const place = world();
    const {lan, minh, t} = await halfway(place, options);
    const back = goAway(place, minh);
    await during(place, () => lan.state.isBroken && minh.state.isBroken, {what: 'both to notice'});
    // The word that the first one is stopped gets lost, and nobody ever hears of the second one.
    lan.session.cancel(t);
    lan.session.cancel(lan.session.offer([file('một', 10)]));
    const next = lan.session.offer([file('hai', 70000)]);
    const other = minh.session.offer([file('ngược', 5)]);
    assert.deepEqual([lan.transfers.get(next).isPaused, minh.transfers.get(other).isPaused], [true, true]);
    await place.clock.pass(20000);
    assert.equal(minh.transfers.get(t).status, 'moving');
    back();
    await during(place, () => isDone(lan, next) && isDone(minh, other));
    assert.deepEqual([minh.transfers.get(t).status, minh.transfers.get(t).by, minh.transfers.has(t + 2)], ['cancelled', 'them', false]);
    assert.deepEqual([lan.phase, minh.phase], ['ready', 'ready']);
  }
});

test('a stop, a new offer and a break one after the other', async () => {
  const place = world();
  const {lan, minh, t} = await halfway(place);
  lan.session.cancel(t);
  const next = lan.session.offer([file('hai', 70000)]);
  cutChannel(place);
  cutLine(place, minh);
  await during(place, () => isDone(lan, next));
  assert.deepEqual([minh.transfers.get(t).status, lan.phase, minh.phase], ['cancelled', 'ready', 'ready']);
});

test('in another network there is another line at once, whatever came on the old one a moment ago', async () => {
  const place = world();
  const {lan, minh, t} = await halfway(place, {host: noWebRtc});
  const lines = place.server.sockets.length;
  minh.session.refresh(true);
  assert.equal(place.server.sockets.length, lines + 1);
  await during(place, () => isDone(lan, t));
  assert.equal(place.server.sockets.length, lines + 1);
  assert.deepEqual([lan.phase, minh.phase], ['ready', 'ready']);
});

/* ---- A server or a device that wants to do harm ---- */

test('a server that repeats, keeps back, changes or mixes what it relays gains nothing, also over several turns', async () => {
  const flip = frame => { const copy = new Uint8Array(frame.slice(0)); copy[9] ^= 1; return copy.buffer; };
  const attacks = {
    'changes one': (frame, all, count) => count === 5 ? [flip(frame)] : undefined,
    'keeps one back': (frame, all, count) => count === 5 ? [] : undefined,
    'repeats one': (frame, all, count) => count === 5 ? [frame, frame] : undefined,
    'sends one from an earlier turn': (frame, all, count) => count === 5 ? [all[0], frame] : undefined,
    'puts one from an earlier turn in its place': (frame, all, count) => count === 5 ? [all[5]] : undefined,
  };
  for (const [name, attack] of Object.entries(attacks)) {
    const place = world();
    const {lan, minh} = await connect(place, {host: noWebRtc});
    const seen = [];
    place.server.change = (frame, from) => { if (frame instanceof ArrayBuffer && from === 'host') seen.push(frame); };
    for (let i = 0; i < 8; i++) lan.session.sendText(`lần một ${i}`);
    await during(place, () => lan.seen.length === 8);
    cutLine(place, lan);
    await during(place, () => lan.session.relayTurn === 2 && !lan.state.isBroken && !minh.state.isBroken);
    let count = 0;
    place.server.change = (frame, from) => frame instanceof ArrayBuffer && from === 'host' ? attack(frame, seen, ++count) : undefined;
    for (let i = 0; i < 8; i++) lan.session.sendText(`lần hai ${i}`);
    await minh.is('ended');
    assert.equal(minh.reason, 'broken', name);
    const after = minh.texts.slice(8);
    assert.deepEqual(after, ['lần hai 0', 'lần hai 1', 'lần hai 2', 'lần hai 3', 'lần hai 4'].slice(0, after.length), name);
  }
});

test('nobody can use up what the server passes on before both have said yes, or afterwards beside the way in use', async () => {
  const frame = new Uint8Array(300 * KiB);
  for (const scanned of [true, false]) {
    const place = world();
    const {lan} = await meet(place, {scanned});
    await lan.is('asking');
    const stranger = place.server.sockets.find(({room}) => room?.guest && room.host.role === 'host').room.guest;
    for (let i = 0; i < 50; i++) { stranger.send(frame); await settle(); }
    // Out with the first frame, and a new code for somebody else.
    assert.equal(lan.phase, 'waiting');
    assert.ok(place.server.relayed <= MiB, `${place.server.relayed}`);
  }
  const place = world();
  const {lan, minh} = await connect(place);
  assert.equal(lan.state.way, 'direct');
  for (let i = 0; i < 200 && lan.phase === 'ready'; i++) { lineOf(place, minh).send(frame); await settle(); }
  assert.deepEqual([lan.phase, lan.reason], ['ended', 'broken']);
  assert.ok(place.server.relayed < 17 * MiB, `${place.server.relayed}`);
});

test('a server that says again and again that a line broke only slows them down', async () => {
  const place = world();
  const {lan, minh, t} = await halfway(place, {host: noWebRtc});
  for (let i = 0; i < 12; i++) {
    for (const one of i % 2 ? [lan, minh] : [minh]) lineOf(place, one).tell({type: 'BACK', relayLimitBytes: -1, relayedBytes: 0});
    await place.clock.pass(200 * (i % 4));
  }
  // The other one did not hear of the last one, so this takes until somebody asks.
  await during(place, () => isDone(lan, t), {ms: 119000, what: () => tell({lan, minh})});
  assert.equal(minh.transfers.get(t).moved, 20 * MiB);
});

test('nobody can say where to go on except the two themselves', async () => {
  const {jsonRecord, dataRecord} = internals;
  // Lies of the receiver.
  for (const place of [{index: 0, offset: 20 * MiB + 1}, {index: 0, offset: 0}, {index: 1, offset: 0}, {index: 2, offset: 0}, {index: -1, offset: 0}, {index: 0, offset: -1}, {index: 0.5, offset: 0}, {index: 0}, {}]) {
    const where = world();
    const {lan, minh, t} = await halfway(where, {}, 40 * MiB);
    const {sendRecord} = minh.session;
    minh.session.sendRecord = record => {
      const message = record[0] === 1 && JSON.parse(internals.fromUtf8(record.subarray(1)));
      sendRecord.call(minh.session, message?.op === 'resume' ? jsonRecord({op: 'resume', t, ...place}) : record);
    };
    cutChannel(where);
    await during(where, () => lan.phase === 'ended');
    assert.equal(lan.reason, 'broken', JSON.stringify(place));
  }
  // It must not ask for the same again and again.
  const again = world();
  const {lan, minh, t} = await halfway(again);
  minh.session.sendRecord(jsonRecord({op: 'resume', t, index: 0, offset: 5 * MiB}));
  await lan.is('ended');
  assert.equal(lan.reason, 'broken');
  // Lies of the sender.
  for (const lie of [{offset: 5}, {index: 1}, {offset: 'x'}, null]) {
    const where = world();
    const people = await halfway(where, {}, 40 * MiB);
    const {sendRecord} = people.lan.session;
    people.lan.session.sendRecord = record => {
      const message = record[0] === 1 && JSON.parse(internals.fromUtf8(record.subarray(1)));
      if (message?.op !== 'file') return sendRecord.call(people.lan.session, record);
      sendRecord.call(people.lan.session, lie ? jsonRecord({...message, ...lie}) : dataRecord(message.t, new Uint8Array(10)));
    };
    cutChannel(where);
    await during(where, () => people.minh.transfers.get(people.t).status === 'failed');
    assert.equal(people.minh.aborted, 1);
    assert.equal(people.minh.phase, 'ready');
  }
  assert.equal(minh.phase === 'ended' || minh.phase === 'ready', true);
});

/* ---- Versions ---- */

test('with version 3.11.0 on either side everything is as before, on both ways and through servers of both versions', async () => {
  const older = {core: oldShare};
  for (const forgetsLater of [false, true]) {
    for (const versions of [{host: older}, {guest: older}, {}, {host: older, guest: older}]) {
      for (const createPeer of [undefined, () => null]) {
        const place = world({forgetsLater});
        const without = createPeer ? {createPeer} : {};
        const {lan, minh} = await pair(place, {scanned: !createPeer, host: {...versions.host, ...without}, guest: versions.guest ?? {}});
        lan.takesEverything();
        minh.takesEverything();
        const what = JSON.stringify([forgetsLater, Object.keys(versions), lan.state.way]);
        assert.equal(lan.state.way, createPeer ? 'relay' : 'direct', what);
        const files = [file('a.bin', 2 * MiB), file('b', '')];
        const there = lan.session.offer(files);
        const here = minh.session.offer([file('c', 'ngược lại')]);
        lan.session.sendText('chào');
        await during(place, () => isDone(lan, there) && isDone(minh, here) && lan.seen.length === 1, {what: () => `${what} ${tell({lan, minh})}`});
        assert.ok(minh.saved[0].bytes.equals(files[0].content) && lan.saved[0].bytes.toString() === 'ngược lại', what);
        for (const [one, other] of [[lan, versions.guest], [minh, versions.host]]) {
          if (one.session.constructor === oldShare.Session) continue;
          assert.equal(one.state.takesFolders, !other, what);
          if (other) assert.throws(() => one.session.offer([{...file('x', 1), path: 'thư mục/x'}], {name: 'thư mục', folders: 1}), {reason: 'noFolders'});
        }
        // A broken line in the middle of files is the end when one of the three does not know better.
        if (createPeer && (forgetsLater || versions.host || versions.guest)) {
          cutLine(place, lan);
          await lan.is('ended');
          await minh.is('ended');
          assert.deepEqual([lan.reason, minh.reason], ['lost', 'left'], what);
        }
      }
    }
  }
});

test('two new devices on an older server still go on when only the direct way changes', async () => {
  const place = world({forgetsLater: true});
  const {lan, minh, t} = await halfway(place);
  cutChannel(place);
  await during(place, () => isDone(lan, t));
  assert.equal(lan.state.way, 'direct');
  assert.equal(minh.transfers.get(t).moved, 20 * MiB);
});

test('a folder goes on where it broke off, also in the middle of its list and between small files', async () => {
  for (const options of [{}, {host: noWebRtc}]) {
    for (const after of [1, 2, 3, 5, 8, 30, 70, 111]) {
      const place = world();
      const people = await connect(place, options);
      const {lan, minh} = people;
      const paths = [];
      minh.saved = [];
      minh.takesEverything();
      const {sink} = minh;
      minh.sink = () => { const own = sink.call(minh); return {...own, start(index, one) { paths.push(one.path); return own.start(index, one); }}; };
      let isCut = false;
      afterRecords(place, after, () => { isCut = true; cutChannel(place); cutLine(place, after % 2 ? lan : minh); });
      const files = Array.from({length: 60}, (_, index) => ({...file(`${index}`, index % 7 ? index * 100 : 0), path: `Ảnh/${'ế'.repeat(80)}/${index}`}));
      files.push({...file('to', 3 * MiB), path: 'Ảnh/to'});
      const {listRecords} = internals;
      const t = lan.session.offer(files, {name: 'Ảnh', folders: 1});
      lan.session.sending.listed = listRecords(t, lan.session.sending.files, 5000); // Many parts.
      await during(place, () => isDone(lan, t), {what: () => `${after}: ${tell(people)}`});
      assert.ok(isCut);
      assert.deepEqual(paths, files.map(({path}) => path));
      minh.saved.forEach(({bytes}, index) => assert.ok(bytes.equals(files[index].content)));
      assert.equal(minh.saved.length, files.length);
    }
  }
});

/* ---- Anything, in any order ---- */

function randomFrom(seed) {
  let state = seed;
  return () => { state = Math.imul(state ^ (state >>> 15), 0x2c1b3c6d) + 0x9e3779b9 | 0; return ((state ^ (state >>> 12)) >>> 0) / 2 ** 32; };
}
/** For finding out what went wrong: SHARE_TRACE=1 SHARE_SEED=… SHARE_ROUNDS=1 */
function trace(place, people) {
  const say = (...words) => console.log((place.clock.now / 1000).toFixed(2).padStart(7), ...words);
  place.say = say;
  for (const [name, {session}] of Object.entries(people)) {
    const {listener} = session.options;
    let before = '';
    session.options.listener = event => {
      if (event.type === 'state') {
        const {phase, way, isBroken, isOffline, isAway, ending} = event.state;
        const now = JSON.stringify([phase, way, isBroken && 'broken', isOffline && 'offline', isAway && 'away', ending?.reason].filter(Boolean));
        if (now !== before) say(name, now);
        before = now;
      }
      listener(event);
    };
    const {sendSealed, onServer} = session;
    session.sendSealed = message => { if (message.op !== 'ice') say(name, 'says', message.op, message.try ?? '', message.turn ?? ''); return sendSealed.call(session, message); };
    session.onServer = frame => { if (frame.type !== 'SIGNAL' || frame.body.op === 'got') say(name, 'hears', JSON.stringify(frame).slice(0, 90)); return onServer.call(session, frame); };
  }
}
test('whatever happens in whatever order, what arrives is right, and as soon as the network stays everything is there', async () => {
  const rounds = Number(process.env.SHARE_ROUNDS ?? 20);
  const first = Number(process.env.SHARE_SEED ?? 1);
  for (let seed = first; seed < first + rounds; seed++) {
    const random = randomFrom(seed * 7919);
    const place = world({relayLimit: random() < 0.2 ? 0 : -1});
    const people = await connect(place, {scanned: random() < 0.5});
    const {lan, minh} = people;
    const what = () => `seed ${seed}: ${tell(people)} ${JSON.stringify([said, lan.seen, minh.seen, lan.texts, minh.texts, [...lan.session.texts.keys()], [...minh.session.texts.keys()], lan.session.lastTextSeen, minh.session.lastTextSeen])}`;
    if (process.env.SHARE_TRACE) trace(place, people);
    lan.takesEverything();
    minh.takesEverything();
    const folder = Array.from({length: 40}, (_, index) => ({...file(`${index}.txt`, Math.floor(random() * 90000)), path: `Ảnh/Ngày ${index % 4}/${index}.txt`}));
    const back = [file('ngược', Math.floor(random() * 3 * MiB)), file('nữa', 5)];
    const there = lan.session.offer(folder, {name: 'Ảnh', folders: 1});
    const here = minh.session.offer(back);
    const said = {lan: [], minh: []};
    for (let step = 0; step < 14; step++) {
      const one = random() < 0.5 ? 'lan' : 'minh';
      const person = people[one];
      const what = random();
      place.say?.('step', step, one, what.toFixed(2));
      if (what < 0.25) cutLine(place, person);
      else if (what < 0.45) cutChannel(place);
      else if (what < 0.55) silence(place, person);
      else if (what < 0.65) person.session.refresh();
      else if (what < 0.75) { place.network.works = !place.network.works; if (!place.network.works) cutChannel(place); }
      else if (what < 0.9) { said[one].push(`${one} ${step}`); person.session.sendText(`${one} ${step}`); }
      else { cutLine(place, lan); cutLine(place, minh); cutChannel(place); }
      if (random() < 0.7) await place.clock.pass(Math.floor(random() ** 3 * 12000));
      else for (let i = random() * 30; i > 0; i--) await new Promise(resolve => setImmediate(resolve));
    }
    place.network.works = true;
    await during(place, () => isDone(lan, there) && isDone(minh, here) && lan.seen.length === said.lan.length && minh.seen.length === said.minh.length, {ms: 119000, what});
    assert.deepEqual([minh.texts, lan.texts], [said.lan, said.minh], what());
    assert.equal(minh.saved.length, folder.length, what());
    minh.saved.forEach(({bytes}, index) => assert.ok(bytes.equals(folder[index].content), what()));
    lan.saved.forEach(({bytes}, index) => assert.ok(bytes.equals(back[index].content), what()));
    assert.ok(place.server.leastTalkLeft >= 0, `${place.server.leastTalkLeft} ${what()}`);
    await settle();
  }
});
