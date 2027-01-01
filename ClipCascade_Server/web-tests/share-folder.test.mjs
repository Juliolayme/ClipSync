// Run with: node --test ClipCascade_Server/web-tests/share-folder.test.mjs
// Whole folders on the Share page, see docs/v1/SHARE.md and docs/v1/NEXT3.md, section 3.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {file, pair, settle, share, until, world} from './share-world.mjs';

const {internals} = share;
const MiB = 1024 * 1024;
const {paths} = JSON.parse(readFileSync(new URL('../../docs/v1/next3_vectors.json', import.meta.url), 'utf8'));
const inFolder = (path, bytes) => ({...file(path.split('/').pop(), bytes), path});

test('the paths of the vectors are taken or refused as everywhere else', () => {
  for (const path of paths.good) assert.equal(share.arePaths([path]), true, path);
  assert.equal(share.arePaths(paths.good), true);
  for (const path of paths.bad) assert.equal(share.arePaths([path]), false, JSON.stringify(path.slice(0, 40)));
  for (const together of paths.bad_together) {
    assert.equal(share.arePaths(together), false, together.join());
    for (const path of together) assert.equal(share.arePaths([path]), true, path);
  }
  // The same letter in its other Unicode form, half a character, and something that is no text.
  for (const path of ['a\u0301.txt', 'x/\ud83d', 7, null, ['a']]) assert.equal(share.arePaths([path]), false);
});

test('any names become paths that every device can save, each one once', () => {
  const cases = [
    [['Ảnh Đà Lạt/Ngày 1/a.jpg'], ['Ảnh Đà Lạt/Ngày 1/a.jpg']],
    [['Ảnh Đà Lạt/a.jpg'.normalize('NFD')], ['Ảnh Đà Lạt/a.jpg'.normalize('NFC')]],
    [['a/b?.txt', 'a/b*.txt', 'a/B_.txt'], ['a/b_.txt', 'a/b_ (1).txt', 'a/B_ (2).txt']],
    [['a/con/nul.txt', 'a/x:y\\z', 'a/ .hidden ', 'C:/x'], ['a/_con/_nul.txt', 'a/x_y_z', 'a/.hidden', 'C_/x']],
    [['a/b', 'a?/c', 'A?'], ['a/b', 'a_/c', 'A_ (1)']], // The last one is a file where a folder is already.
    [['../../etc/passwd', '//x'], ['file/file/etc/passwd', 'x']],
    [['a/\u202egpj.exe'], ['a/gpj.exe']],
    [['.gitignore', '.git/config', 'a/..b', 'a/...', '.a?', '.a_'], ['.gitignore', '.git/config', 'a/..b', 'a/file', '.a_', '.a_ (1)']],
    [['ẞ', 'ß', 'ss'], ['ẞ', 'ß (1)', 'ss (2)']],
  ];
  for (const [given, expected] of cases) {
    assert.deepEqual(share.cleanPaths(given), expected);
    assert.equal(share.arePaths(share.cleanPaths(given)), true, given.join());
  }
  const [long] = share.cleanPaths([`x/${'ế'.repeat(300)}.jpg`]);
  assert.ok(Buffer.byteLength(long.split('/')[1]) <= 240 && long.endsWith('ế.jpg'));
  assert.deepEqual(['.DS_Store', 'thumbs.db', 'Desktop.ini', 'thumbs.db.txt', 'a'].map(share.isClutter), [true, true, true, false, false]);
});

test('a folder arrives with its paths, after a yes to its name and size, and the list only after that', async () => {
  for (const host of [{}, {createPeer: () => null}]) {
    const {lan, minh} = await pair(world(), {host});
    assert.deepEqual([lan.state.takesFolders, minh.state.takesFolders], [true, true]);
    const started = [];
    const offers = [];
    minh.saved = [];
    minh.onTransfer = ({t, status, files, list, total}) => {
      if (status !== 'offered') return;
      offers.push([files.length, list, total]);
      queueMicrotask(() => minh.session.accept(t, minh.sink({start(index, {name, path}) { started.push([index, name, path]); this.parts = []; minh.now = this.parts; },
        write(bytes) { minh.now.push(Buffer.from(bytes)); }, end() { minh.saved.push(Buffer.concat(minh.now)); }, finish() {}})));
    };
    const files = [inFolder('Ảnh Đà Lạt/Ngày 1/a.jpg', 100000), inFolder('Ảnh Đà Lạt/Ngày 1/rỗng', ''), inFolder('Ảnh Đà Lạt/b.jpg'.normalize('NFD'), 'b'), file('lẻ.txt', 'một tệp bên cạnh')];
    const t = lan.session.offer(files, {name: 'Ảnh Đà Lạt', folders: 1});
    await lan.transfer(t, 'done');
    const total = files.reduce((sum, {size}) => sum + size, 0);
    assert.deepEqual(offers, [[0, {count: 4, bytes: total, name: 'Ảnh Đà Lạt', folders: 1}, total]]);
    assert.deepEqual(started, [[0, 'a.jpg', 'Ảnh Đà Lạt/Ngày 1/a.jpg'], [1, 'rỗng', 'Ảnh Đà Lạt/Ngày 1/rỗng'], [2, 'b.jpg', 'Ảnh Đà Lạt/b.jpg'], [3, 'lẻ.txt', 'lẻ.txt']]);
    minh.saved.forEach((bytes, index) => assert.ok(bytes.equals(files[index].content)));
    for (const one of [lan, minh]) assert.deepEqual([one.transfers.get(t).finished, one.transfers.get(t).moved], [4, total]);
    await lan.transfer(lan.session.offer([file('sau.txt', 'x')]), 'offered');
  }
});

test('five thousand files with long names go in one folder, one more does not', async () => {
  const {lan, minh} = await pair(world());
  const files = Array.from({length: 5000}, (_, index) => ({name: '', path: `Thư mục rất dài ${'ế'.repeat(60)}/${index % 70}/${index} ${'ộ'.repeat(40)}.txt`, size: index % 3, read: async (offset, length) => new Uint8Array(length).fill(index)}));
  assert.throws(() => lan.session.offer([...files, file('x', 1)], {name: 'x', folders: 1}), {reason: 'folderTooLarge'});
  assert.throws(() => lan.session.offer(files), {reason: 'tooManyFiles'});
  assert.throws(() => lan.session.offer([inFolder(Array(33).fill('x').join('/'), 1)], {name: 'x', folders: 1}), {reason: 'badPaths'});
  let parts = 0;
  const {sendRecord} = lan.session;
  lan.session.sendRecord = record => {
    assert.ok(record.length <= 1 + 60 * 1024);
    parts += record[0] === 1 && Buffer.from(record).toString().startsWith('\u0001{"op":"list"') ? 1 : 0;
    sendRecord.call(lan.session, record);
  };
  const seen = new Set();
  minh.onTransfer = ({t, status}) => { if (status === 'offered') queueMicrotask(() => minh.session.accept(t, minh.sink({start(index, {path}) { seen.add(path); }, write() {}, finish() {}}))); };
  const t = lan.session.offer(files, {name: 'Thư mục rất dài', folders: 1});
  await lan.transfer(t, 'done');
  assert.equal(seen.size, 5000);
  assert.ok(parts > 10, `${parts} parts`);
  assert.equal(minh.transfers.get(t).files.length, 5000);
});

test('a list that is wrong in any way stops the transfer before a single file is made', async () => {
  const {jsonRecord} = internals;
  const list = {count: 3, bytes: 6, name: 'x', folders: 1};
  const good = [['x/a', 1], ['x/b', 2], ['x/c', 3]];
  const say = (...parts) => parts.map((files, part) => jsonRecord({op: 'list', t: 2, part, files}));
  const wrong = {
    'a path that leads out': say([['x/a', 1], ['../b', 2], ['x/c', 3]]), 'the same twice': say([['x/a', 1], ['x/A', 2], ['x/c', 3]]), 'another sum': say([['x/a', 1], ['x/b', 2], ['x/c', 4]]),
    'too many': say(good, [['x/d', 0]]).slice(0, 1).concat(say([['x/e', 0]])), 'too many at once': say([...good, ['x/d', 0]]), 'an empty part': say([]), 'a part left out': [jsonRecord({op: 'list', t: 2, part: 1, files: good})],
    'the first part twice': [...say(good.slice(0, 1)), ...say(good.slice(0, 1))], 'no list': [jsonRecord({op: 'list', t: 2, part: 0})], 'no path': say([[1, 1], ['x/b', 2], ['x/c', 3]]), 'a negative size': say([['x/a', -1], ['x/b', 4], ['x/c', 3]]),
    'a file before the list': [jsonRecord({op: 'file', t: 2, index: 0})], 'a file in the middle of the list': [...say(good.slice(0, 2)), jsonRecord({op: 'file', t: 2, index: 0})], 'the end without a list': [jsonRecord({op: 'sent', t: 2})],
  };
  for (const [name, records] of Object.entries(wrong)) {
    const {lan, minh} = await pair(world());
    let started = 0;
    minh.onTransfer = ({t, status}) => { if (status === 'offered') queueMicrotask(() => minh.session.accept(t, minh.sink({start() { started++; }}))); };
    minh.saved = [];
    lan.session.lastSent = 2;
    lan.session.channel.send(jsonRecord({op: 'offer', t: 2, list}));
    await minh.transfer(2, 'moving');
    for (const record of records) lan.session.channel.send(record);
    await minh.transfer(2, 'failed');
    assert.deepEqual([started, minh.phase], [0, 'ready'], name);
  }
  for (const offer of [{...list, count: 0}, {...list, count: 5001}, {...list, count: '3'}, {...list, bytes: -1}, {...list, folders: 0}, {...list, folders: 4}, {...list, name: 5}, null, []]) {
    const {lan, minh} = await pair(world());
    lan.session.channel.send(jsonRecord({op: 'offer', t: 2, list: offer}));
    await minh.is('ended');
    assert.equal(minh.reason, 'broken', JSON.stringify(offer));
  }
  // The name of the folder is only shown, and still it is cleaned.
  const {lan, minh} = await pair(world());
  lan.session.channel.send(jsonRecord({op: 'offer', t: 2, list: {...list, name: '../\u202eexe'}}));
  await minh.transfer(2, 'offered');
  assert.equal(minh.transfers.get(2).list.name, '.._exe');
});

test('a list for something that is no folder is refused, and a folder may be declined and stopped like anything else', async () => {
  const {jsonRecord} = internals;
  const {lan, minh} = await pair(world());
  minh.takesEverything();
  lan.session.lastSent = 2;
  lan.session.channel.send(jsonRecord({op: 'offer', t: 2, files: [{name: 'a', size: 1}]}));
  await minh.transfer(2, 'moving');
  lan.session.channel.send(jsonRecord({op: 'list', t: 2, part: 0, files: [['a', 1]]}));
  await minh.transfer(2, 'failed');
  minh.onTransfer = null;
  const folder = [inFolder('x/a', 5 * MiB), inFolder('x/b', 10)];
  const first = lan.session.offer(folder, {name: 'x', folders: 1});
  await minh.transfer(first, 'offered');
  minh.session.decline(first);
  await lan.transfer(first, 'declined');
  minh.takesEverything();
  const second = lan.session.offer(folder, {name: 'x', folders: 1});
  await until(() => minh.transfers.get(second)?.moved > MiB, 'a part');
  lan.session.cancel(second);
  await minh.transfer(second, 'cancelled');
  await settle();
  assert.equal(minh.aborted, 2);
});

test('what does not fit through the server is known before the folder is offered', async () => {
  const {lan} = await pair(world({relayLimit: MiB}), {host: {createPeer: () => null}});
  const many = Array.from({length: 3000}, (_, index) => inFolder(`x/${index}`, 1));
  assert.throws(() => lan.session.offer(many, {name: 'x', folders: 1}), {reason: 'overLimit'}, 'each file costs something of its own');
  lan.session.offer(many.slice(0, 1000), {name: 'x', folders: 1});
});

test('thousands of names that become the same are told apart at once', () => {
  const signs = '<>:"|?*';
  const deep = `${'ă'.repeat(100)}/`.repeat(4);
  const paths = Array.from({length: share.MAX_FOLDER_FILES}, (_, index) => `${deep}${[1, 7, 49, 343, 2401].map(part => signs[Math.floor(index / part) % 7]).join('')}`);
  assert.equal(share.arePaths(paths), true);
  const started = performance.now();
  const clean = share.cleanPaths(paths);
  assert.ok(performance.now() - started < 3000, `${performance.now() - started} ms`); // Each one counted from 1 took half a minute.
  assert.deepEqual([clean[0], clean[1], clean.at(-1)], [`${deep}_____`, `${deep}_____ (1)`, `${deep}_____ (4999)`]);
  assert.equal(new Set(clean).size, paths.length);
  assert.deepEqual(share.cleanPaths(['a/?', 'a/_ (1)', 'a/*', 'a/|', 'a/_ (3)']), ['a/_', 'a/_ (1)', 'a/_ (2)', 'a/_ (3)', 'a/_ (3) (1)']);
});

test('an entry of a list that is far too long ends the transfer before thousands of them fill the memory', async () => {
  const {lan, minh} = await pair(world());
  minh.takesEverything();
  const t = lan.session.offer([inFolder('x/a', 'a'), inFolder('x/b', 'b')], {name: 'x', folders: 1});
  lan.session.sending.listed = [internals.jsonRecord({op: 'list', t, part: 0, files: [[`x/${'a'.repeat(50000)}`, 1]]})];
  await minh.transfer(t, 'failed');
  assert.equal(minh.session.receiving.entries.length, 0);
});
