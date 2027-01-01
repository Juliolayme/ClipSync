// Run with: node --test ClipCascade_Server/web-tests/held-core.test.mjs
import assert from 'node:assert/strict';
import {createECDH, createHash, webcrypto} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {HeldServer, openInboxNote, random, b64u, sealedLink} from './held-world.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const held = require('../ClipCascade_Backend/src/main/resources/static/assets/js/held-core.js');
const vectors = JSON.parse(readFileSync(path.join(here, '../../docs/v1/held_vectors.json'), 'utf8'));
const {recordsOf, heldBytes, PIECE, sealRecord, openRecord, openLinkNote, sealInboxNote, readList, cutToBytes, Unpacker, Packer, MAX_NOTE_BYTES} = held.internals;

const bytes = text => new Uint8Array(Buffer.from(text, 'base64url'));
const hex = data => createHash('sha256').update(data).digest('hex');
const aes = key => webcrypto.subtle.importKey('raw', key, 'AES-GCM', false, ['encrypt', 'decrypt']);
const noteOf = sizes => ({count: sizes.length, bytes: sizes.reduce((sum, size) => sum + size, 0)});
/** As share-save.js gives them. */
const source = (name, content) => ({name: name.split('/').pop(), path: name, size: content.length, read: async (offset, length) => new Uint8Array(content.subarray(offset, offset + length))});
/** Keeps what arrives, and in which order. */
function sink({fails = null} = {}) {
  const files = [];
  const said = [];
  return {
    files, said,
    async start(index, {path: name, size}) { said.push(`start ${index}`); files[index] = {name, size, parts: []}; },
    async write(part) { if (fails) throw fails; files.at(-1).parts.push(Buffer.from(part)); },
    async end(index) { said.push(`end ${index}`); },
    async finish() { said.push('finish'); },
    get contents() { return files.map(({name, parts}) => [name, Buffer.concat(parts)]); },
  };
}

/* ---- The vectors ---- */

test('sizes', () => {
  for (const {plainBytes, records, ...one} of vectors.sizes) assert.deepEqual([recordsOf(plainBytes), heldBytes(plainBytes)], [records, one.heldBytes]);
});

test('contents are packed, sealed, opened and unpacked as the vectors say', async () => {
  for (const {name, files, key, firstNonce, plain, records} of vectors.contents) {
    const packer = new Packer(files.map(([path, content]) => source(path, Buffer.from(content, 'base64url'))));
    assert.equal(b64u(await packer.piece(0)), plain, name);
    assert.deepEqual([packer.records, packer.plainBytes], [records.length, bytes(plain).length]);
    const own = await aes(bytes(key));
    assert.equal(b64u(await sealRecord(webcrypto, own, bytes(plain), 0, true, bytes(firstNonce))), records[0], name);
    const opened = await openRecord(webcrypto, own, bytes(records[0]), 0, true);
    const got = sink();
    // Also when it comes in the smallest pieces.
    const unpacker = new Unpacker(got, opened.length, noteOf(files.map(([, content]) => bytes(content).length)));
    for (let at = 0; at < opened.length; at += 7) await unpacker.take(opened.subarray(at, at + 7));
    assert.deepEqual(got.contents.map(([name, content]) => [name, content.toString('base64url')]), files);
    assert.deepEqual(got.said, files.flatMap((_, index) => [`start ${index}`, `end ${index}`]));
  }
});

test('a large file in several records', async () => {
  const {path: name, size, contentSha256, key, nonces, plainBytes, recordSha256} = vectors.large;
  const content = Buffer.from(Uint8Array.from({length: size}, (_, i) => (i * 31 + Math.floor(i / 256)) % 256));
  assert.equal(hex(content), contentSha256);
  const packer = new Packer([source(name, content)]);
  assert.equal(packer.plainBytes, plainBytes);
  const own = await aes(bytes(key));
  const got = sink();
  const unpacker = new Unpacker(got, plainBytes, noteOf([size]));
  for (const [number, nonce] of nonces.entries()) {
    const isLast = number === nonces.length - 1;
    const record = await sealRecord(webcrypto, own, await packer.piece(number), number, isLast, bytes(nonce));
    assert.equal(hex(record), recordSha256[number]);
    await unpacker.take(await openRecord(webcrypto, own, record, number, isLast));
  }
  assert.equal(hex(got.contents[0][1]), contentSha256);
});

test('a record that was changed, moved or cut off does not open', async () => {
  for (const {name, key, record, n, last, opens} of vectors.badRecords) {
    const opened = await openRecord(webcrypto, await aes(bytes(key)), bytes(record), n, last).then(() => true, () => false);
    assert.equal(opened, opens, name);
  }
});

test('a list that nobody may send is refused with the reason', () => {
  for (const {name, plain, why} of vectors.badPlains) {
    assert.throws(() => readList(bytes(plain), bytes(plain).length), error => error.reason === 'damaged' && error.detail.why === why, name);
  }
});

test('the note of a link opens with its secret and its id only', async () => {
  const {json, link} = vectors.notes;
  const note = JSON.parse(json);
  const {key, ...shown} = await openLinkNote(webcrypto, {id: link.id, key: bytes(link.secret)}, link.note);
  assert.deepEqual({v: 1, key: b64u(key), ...shown}, note);
  for (const {name, secret, id, note: sealed} of link.bad) {
    await assert.rejects(openLinkNote(webcrypto, {id, key: bytes(secret)}, sealed), {reason: 'note'}, name);
  }
});

test('the note for an inbox is sealed as the vectors say', async () => {
  const {json, nonce, inbox} = vectors.notes;
  const visitor = createECDH('prime256v1');
  visitor.setPrivateKey(Buffer.from(inbox.visitorPrivate, 'base64url'));
  const point = visitor.getPublicKey();
  const jwk = {kty: 'EC', crv: 'P-256', x: b64u(point.subarray(1, 33)), y: b64u(point.subarray(33))};
  const curve = {name: 'ECDH', namedCurve: 'P-256'};
  const pair = {
    publicKey: await webcrypto.subtle.importKey('jwk', jwk, curve, true, []),
    privateKey: await webcrypto.subtle.importKey('jwk', {...jwk, d: inbox.visitorPrivate}, curve, false, ['deriveBits']),
  };
  const address = {id: inbox.inbox, key: bytes(inbox.public)};
  assert.equal(b64u(await sealInboxNote(webcrypto, address, inbox.id, JSON.parse(json), pair, bytes(nonce))), inbox.note);
  // Nobody uses the same key twice.
  const [one, other] = [await sealInboxNote(webcrypto, address, inbox.id, JSON.parse(json)), await sealInboxNote(webcrypto, address, inbox.id, JSON.parse(json))];
  assert.notEqual(b64u(one.subarray(0, 65)), b64u(other.subarray(0, 65)));
  assert.equal(await held.isPublicKey(webcrypto, bytes(inbox.public)), true);
  const {note} = inbox.bad.find(({name}) => name.includes('curve'));
  assert.equal(await held.isPublicKey(webcrypto, bytes(note).subarray(0, 65)), false);
  assert.equal(await held.isPublicKey(webcrypto, bytes(inbox.public).subarray(0, 64)), false);
});

/* ---- Addresses, lists and pieces ---- */

test('the part of the address after the #', () => {
  const id = 'AQIDBAUGBwgJCgsMDQ4PEA';
  const [secret, key] = [random(32), random(65)].map(b64u);
  assert.deepEqual(held.readLink(`#1,${id},${secret}`), {id, key: bytes(secret)});
  assert.deepEqual(held.readInbox(`#1,${id},${key}`), {id, key: bytes(key)});
  for (const wrong of ['', '#', `#1,${id}`, `#1,${id},`, `#2,${id},${secret}`, `#1,${id},${secret.slice(1)}`, `#1,${id},${secret}A`, `#1,${id.slice(1)},${secret}`,
    `#1,${id},${secret},`, `1,${id},${secret}`, `#1,../../../../login?xxxxxx,${secret}`]) {
    assert.equal(held.readLink(wrong), null, wrong);
    assert.equal(held.readInbox(wrong), null, wrong);
  }
});

test('any piece can be read again, whatever the files are like', async () => {
  const contents = [['a', 0], ['b', 3 * PIECE + 11], ['c', 0], ['d', 1], ['e', PIECE], ['f', 0]].map(([name, size]) => [name, Buffer.from(random(size))]);
  const packer = new Packer(contents.map(([name, content]) => source(name, content)));
  const pieces = [];
  for (let number = packer.records - 1; number >= 0; number--) pieces.unshift(await packer.piece(number));
  const whole = Buffer.concat(pieces);
  assert.equal(whole.length, packer.plainBytes);
  const {files, start} = readList(whole, whole.length);
  assert.deepEqual(files, contents.map(([name, content]) => [name, content.length]));
  assert.ok(whole.subarray(start).equals(Buffer.concat(contents.map(([, content]) => content))));
  assert.ok(pieces.slice(0, -1).every(piece => piece.length === PIECE));
});

test('files that cannot go are refused before anything is sent', () => {
  const file = name => source(name, Buffer.from('x'));
  assert.throws(() => new Packer(Array.from({length: 20001}, (_, index) => file(`${index}`))), {reason: 'tooManyFiles'});
  assert.throws(() => new Packer(Array.from({length: 20000}, (_, index) => file(`${'x'.repeat(110)}/${'y'.repeat(110)}/${index}`))), {reason: 'tooManyFiles'}, 'a list of more than 4 MiB');
  assert.throws(() => new Packer([file(Array(33).fill('a').join('/'))]), {reason: 'badPaths'});
  // Two that would be the same get a number, as everywhere.
  assert.deepEqual(new Packer([file('A.txt'), file('a.txt')]).paths, ['A.txt', 'a (1).txt']);
});

test('a name is cut at a whole character', () => {
  assert.equal(cutToBytes('Ảnh Đà Lạt', 255), 'Ảnh Đà Lạt');
  assert.equal(cutToBytes('ế'.repeat(100), 255), 'ế'.repeat(85));
  assert.equal(cutToBytes('👋🏽'.repeat(2), 9), '👋🏽');
});

/* ---- With a server ---- */

/** The clock jumps to the next thing that waits, so ten minutes take no time. */
function clock() {
  const world = {now: 0, waits: []};
  return Object.assign(world, {
    time: () => world.now,
    setTimeout(run, ms) {
      if (ms >= 30000) return null; // For a request that never ends. None does here.
      const timer = setImmediate(() => { world.now += ms; world.waits.push(ms); run(); });
      return timer;
    },
    clearTimeout: clearImmediate,
  });
}
const files = [source('Ảnh Đà Lạt/a.bin', Buffer.from(random(2 * PIECE + 9))), source('Ảnh Đà Lạt/rỗng', Buffer.alloc(0)), source('Ảnh Đà Lạt/Ngày 1/b.bin', Buffer.from(random(9 * PIECE)))];
async function download(options = {}) {
  const server = new HeldServer();
  const link = await sealedLink(files);
  server.addLink(link, options);
  const time = clock();
  const own = new held.Download({link: held.readLink(link.hash), crypto: webcrypto, fetch: server.fetch, clock: time, listener: () => { own.told = (own.told ?? 0) + 1; }});
  return {server, link, own, time};
}
async function arrived(got) {
  assert.deepEqual(got.contents.map(([name, content]) => [name, hex(content)]), await Promise.all(files.map(async file => [file.path, hex(await file.read(0, file.size))])));
  assert.equal(got.said.at(-1), 'finish');
}

test('a download says what there is, takes more and more at a time, and gives its ticket back', async () => {
  const {server, own} = await download();
  const {note, plainBytes, usedUp} = await own.look();
  assert.deepEqual([note.name, note.count, note.folders, note.bytes, note.from], ['Ảnh Đà Lạt', 3, 1, 11 * PIECE + 9, 'Máy của Lan']);
  assert.deepEqual([usedUp, plainBytes > note.bytes, own.moved], [null, true, 0]);
  assert.equal(server.taken, 0, 'looking costs nothing');
  const got = sink();
  await own.run(got);
  await arrived(got);
  assert.deepEqual(server.asked.filter(line => line.includes('records')).map(line => line.split('records/')[1]), ['0?count=1', '1?count=2', '3?count=4', '7?count=5']);
  assert.deepEqual([server.taken, own.moved, own.finished, own.told], [1, plainBytes, 3, 12]);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(server.asked.at(-1).startsWith('DELETE'), true);
  assert.ok(server.requests.every(({credentials, cache}) => credentials === 'omit' && cache === 'no-store'), 'no cookie goes along');
});

test('a download goes on from the record that is missing after every kind of break', async () => {
  const {server, own, time} = await download();
  await own.look();
  const waited = [];
  server.fault = (method, address, number) => {
    waited.push(own.isWaiting);
    if (number === 3) return 'before';
    if (number === 5) return 'middle';
    if (number === 6) return 'proxy';
    if (number === 7) return 'busy';
    return null;
  };
  const got = sink();
  await own.run(got);
  await arrived(got);
  assert.equal(server.taken, 1);
  assert.deepEqual(time.waits, [1000, 1000, 2000, 2000]);
  assert.ok(waited.includes(true) && !own.isWaiting);
});

test('a page whose ticket is gone asks for another, and stops when the link is gone', async () => {
  const {server, own} = await download();
  await own.look();
  server.fault = (method, address, number) => { if (number === 4) server.tickets.clear(); return null; };
  const got = sink();
  await own.run(got);
  await arrived(got);
  assert.equal(server.taken, 2);

  const ended = await download({downloads: 1});
  await ended.own.look();
  ended.server.fault = (method, address, number) => { if (number === 4) ended.server.tickets.clear(); return null; };
  await assert.rejects(ended.own.run(sink()), {reason: 'gone', canGoOn: false});

  const never = await download();
  await never.own.look();
  never.server.fault = method => { if (method === 'GET') never.server.tickets.clear(); return null; };
  await assert.rejects(never.own.run(sink()), {reason: 'gone'});
  assert.ok(never.server.taken <= 4, `${never.server.taken} downloads taken for nothing`);
});

test('after ten minutes without a network it stops, and goes on when somebody presses the button', async () => {
  const {server, own, time} = await download();
  await own.look();
  const got = sink();
  server.fault = (method, address, number) => (number > 4 ? 'before' : null);
  await assert.rejects(own.run(got), {reason: 'lost', canGoOn: true});
  assert.ok(time.now >= 600000 && time.now < 640000, `${time.now} ms`);
  const before = own.moved;
  assert.ok(before > 0);
  server.fault = () => null;
  await own.run();
  await arrived(got);
  assert.deepEqual(got.said.filter(line => line.startsWith('start')).length, 3, 'nothing begins anew');
});

test('when the traffic is used up it can go on later from the same place', async () => {
  const {server, own} = await download();
  await own.look();
  server.fault = (method, address, number) => (number === 5 ? {status: 429, reason: 'usedUp', until: 'day'} : null);
  const got = sink();
  await assert.rejects(own.run(got), error => error.reason === 'usedUp' && error.detail.until === 'day' && error.canGoOn);
  await own.run();
  await arrived(got);
});

test('a damaged record is fetched once more, then it ends', async () => {
  const {server, own} = await download();
  await own.look();
  let damaged = 1;
  server.damage = number => number === 1 && damaged-- > 0;
  const got = sink();
  await own.run(got);
  await arrived(got);

  const always = await download();
  await always.own.look();
  always.server.damage = number => number === 1;
  await assert.rejects(always.own.run(sink()), {reason: 'damaged', canGoOn: false});
});

test('a list that leads out of the folder, or is not as long as the files, writes nothing', async () => {
  for (const paths of [['../a'], ['/etc/passwd'], ['a/../../b'], ['C:/x'], ['a', 'a'], ['a', 'a/b'], ['a\\b'], ['a\u0000'], ['']]) {
    const server = new HeldServer();
    const link = await sealedLink(paths.map(name => ({...source('x', Buffer.from('x')), path: name})));
    server.addLink(link);
    const own = new held.Download({link: held.readLink(link.hash), crypto: webcrypto, fetch: server.fetch, clock: clock()});
    await own.look();
    const got = sink();
    await assert.rejects(own.run(got), {reason: 'damaged'}, String(paths));
    assert.deepEqual(got.said, [], String(paths));
  }
});

test('files that are not those of the note write nothing, because the place was chosen for those', async () => {
  for (const lie of [{count: 1}, {bytes: 5}]) {
    const server = new HeldServer();
    const link = await sealedLink(files, lie);
    server.addLink(link);
    const own = new held.Download({link: held.readLink(link.hash), crypto: webcrypto, fetch: server.fetch, clock: clock()});
    await own.look();
    const got = sink();
    await assert.rejects(own.run(got), {reason: 'damaged'});
    assert.deepEqual(got.said, []);
  }
});

test('what the disk refuses is told, and stopping really stops', async () => {
  const full = await download();
  await full.own.look();
  const error = Object.assign(new Error('full'), {reason: 'space'});
  await assert.rejects(full.own.run(sink({fails: error})), problem => problem.reason === 'saving' && problem.detail.error === error);

  const stopped = await download();
  await stopped.own.look();
  stopped.server.fault = (method, address, number) => { if (number === 4) stopped.own.stop(); return null; };
  await assert.rejects(stopped.own.run(sink()), {reason: 'stopped'});
  const asked = stopped.server.asked.length;
  await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(stopped.server.asked.length, asked);
});

/* ---- Uploading ---- */

function upload(options = {}) {
  const server = new HeldServer();
  const inbox = server.addInbox(options);
  const time = clock();
  const own = new held.Upload({inbox: held.readInbox(inbox.hash), files, name: 'Ảnh Đà Lạt', folders: 1, from: '  Chị Hoa  ',
    crypto: webcrypto, fetch: server.fetch, clock: time, ...options.more});
  return {server, inbox, own, time};
}
/** What the device that made the inbox gets out of it. */
async function received(server, inbox) {
  const [parcel] = server.parcels.values();
  assert.equal(parcel.isReady, true);
  assert.ok(Buffer.from(parcel.note, 'base64url').length <= MAX_NOTE_BYTES);
  const note = openInboxNote(inbox, parcel.id, parcel.note);
  const key = await aes(bytes(note.key));
  const got = sink();
  const unpacker = new Unpacker(got, parcel.plainBytes, note);
  for (const [number, record] of parcel.records.entries()) {
    await unpacker.take(await openRecord(webcrypto, key, new Uint8Array(record), number, number === parcel.records.length - 1));
  }
  await got.finish();
  await arrived(got);
  return note;
}

test('an upload arrives whole, and only the device that made the link can open it', async () => {
  const {server, inbox, own} = upload();
  await own.run();
  const note = await received(server, inbox);
  assert.deepEqual([note.v, note.name, note.count, note.folders, note.bytes, note.from], [1, 'Ảnh Đà Lạt', 3, 1, 11 * PIECE + 9, 'Chị Hoa']);
  assert.deepEqual(server.asked.filter(line => line.startsWith('PUT')).map(line => line.split('records/')[1]), ['0', '1', '3', '7']);
  assert.equal(own.moved, own.plainBytes);
  const asked = server.asked.length;
  await own.cancel(); // Too late, it has arrived.
  assert.equal(server.asked.length, asked);
});

test('an upload goes on where the server is, whatever breaks and whenever', async () => {
  for (const kind of ['before', 'after', 'proxy', 'busy']) {
    for (let broken = 1; broken <= 7; broken++) {
      const {server, inbox, own} = upload();
      server.fault = (method, address, number) => (number === broken || number === broken + 1 ? kind : null);
      await own.run();
      await received(server, inbox);
      assert.equal(server.parcels.size, 1, `${kind} at ${broken}`);
    }
  }
});

test('nothing goes twice when only the answer was lost', async () => {
  const {server, inbox, own} = upload();
  server.fault = (method, address, number) => (method === 'PUT' && number === 3 ? 'after' : null);
  await own.run();
  await received(server, inbox);
  assert.deepEqual(server.asked.filter(line => line.startsWith('PUT')).map(line => line.split('records/')[1]), ['0', '1', '3', '4', '6', '10']);
});

test('after the server was started again the same words give another ticket', async () => {
  const {server, inbox, own} = upload();
  server.fault = (method, address, number) => { if (number === 4) server.tickets.clear(); return null; };
  await own.run();
  await received(server, inbox);
  assert.equal(server.asked.filter(line => line.endsWith('/parcels')).length, 2);
});

test('an upload that is refused says why, and goes on when there is room again', async () => {
  const {server, inbox, own} = upload();
  server.fault = (method, address, number) => (number === 3 ? {status: 507, reason: 'serverFull'} : null);
  await assert.rejects(own.run(), {reason: 'serverFull', canGoOn: true});
  await own.run();
  await received(server, inbox);

  const full = upload({bytesLeft: PIECE});
  await assert.rejects(full.own.run(), {reason: 'full'});
  const gone = upload();
  gone.server.fault = (method, address, number) => { if (number === 4) for (const all of [gone.server.inboxes, gone.server.parcels]) all.clear(); return null; };
  await assert.rejects(gone.own.run(), {reason: 'gone', canGoOn: false});
});

test('a file that changes on the way ends it, and what was sent is taken back', async () => {
  const changing = source('a', Buffer.from(random(4 * PIECE)));
  let reads = 0;
  const own = upload({more: {files: [{...changing, read: async (offset, length) => (++reads > 2 ? new Uint8Array(length - 1) : changing.read(offset, length))}]}});
  await assert.rejects(own.own.run(), {reason: 'changed', canGoOn: false});
  await own.own.cancel();
  assert.equal(own.server.parcels.size, 0);
  assert.equal(own.server.asked.at(-1).startsWith('DELETE'), true);

  const closing = upload();
  closing.server.fault = (method, address, number) => { if (number === 3) closing.closed = closing.own.cancel(true); return null; };
  await assert.rejects(closing.own.run(), {reason: 'stopped'});
  await closing.closed;
  assert.equal(closing.server.parcels.size, 0);
  assert.equal(closing.server.requests.at(-1).keepalive, true, 'the browser sends it although the page is gone');
});
