// Run with: node --test ClipCascade_Server/web-tests/share-save.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import {execFileSync} from 'node:child_process';
import {mkdtempSync, readdirSync, readFileSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {crc32} from 'node:zlib';
import {loadScripts} from './load-scripts.mjs';
import {share} from './share-world.mjs';

const MiB = 1024 * 1024;
const named = (name, message = name) => Object.assign(new Error(message), {name});

/** A folder on a disk that only exists here. */
function folder({existing = [], space = Infinity} = {}) {
  const files = new Map(existing.map(name => [name, 'old']));
  const world = {files, writes: 0, async removeEntry(name) { files.delete(name); }};
  world.handle = name => ({
    name, async remove() { files.delete(name); },
    async createWritable() {
      const parts = [];
      return {
        async write(blob) {
          world.writes++;
          space -= blob.size;
          if (space < 0) throw named('QuotaExceededError');
          parts.push(blob);
        },
        async close() { files.set(name, Buffer.from(await new Blob(parts).arrayBuffer())); },
        async abort() { parts.length = 0; },
      };
    },
  });
  world.folders = new Map();
  world.getDirectoryHandle = async (name, {create = false} = {}) => {
    if (!world.folders.has(name)) {
      if (!create) throw named('NotFoundError');
      world.folders.set(name, folder());
      files.set(name, 'folder');
    }
    return world.folders.get(name);
  };
  /** Every path below this one, with what is in it. */
  world.all = (before = '') => [...files].flatMap(([name, content]) => (content === 'folder' ? world.folders.get(name)?.all(`${before}${name}/`) ?? [] : [[before + name, String(content)]]));
  world.getFileHandle = async (name, {create = false} = {}) => {
    if (/\.lnk$/.test(name)) throw named('TypeError'); // As Chrome does with some endings.
    if (files.get(name) === 'folder') throw named('TypeMismatchError');
    if (!files.has(name) && !create) throw named('NotFoundError');
    if (!files.has(name)) files.set(name, '');
    return world.handle(name);
  };
  return world;
}

function saver({pickers = {}, userAgent = 'Windows', finger = false} = {}) {
  return loadScripts(['share-zip.js', 'share-save.js'], {
    navigator: {userAgent}, console: {warn() {}},
    window: {matchMedia: () => ({matches: finger}), ClipCascadeShare: share, ...pickers},
  }).ClipCascadeShareSave;
}
const list = (...sizes) => sizes.map((size, index) => ({name: `${index}.bin`, size}));
const all = files => ({files, total: files.reduce((sum, {size}) => sum + size, 0), list: null});
async function fill(sink, files, piece = 61440) {
  for (const [index, file] of files.entries()) {
    await sink.start(index, file);
    for (let left = file.size; left > 0; left -= piece) await sink.write(new Uint8Array(Math.min(left, piece)).fill(index + 1));
    await sink.end(index);
  }
  await sink.finish();
}

test('one file goes straight to the place that was chosen, in large pieces', async () => {
  const disk = folder();
  const asked = [];
  const save = saver({pickers: {showSaveFilePicker: async options => { asked.push(options); return disk.handle('mine.bin'); }}});
  const files = list(5 * MiB);
  let done = 'not yet';
  await fill(await save.open(all(files), result => { done = result; }), files);
  assert.deepEqual([asked, done], [[{suggestedName: '0.bin'}], null]);
  assert.equal(disk.files.get('mine.bin').length, 5 * MiB);
  assert.ok(disk.writes <= 6, `${disk.writes} writes`);
});

test('several files go into a chosen folder and never over what is there', async () => {
  const disk = folder({existing: ['0.bin', '0 (1).bin', 'other']});
  disk.files.set('1.bin', 'folder');
  const save = saver({pickers: {showDirectoryPicker: async () => disk}});
  const files = list(10, 20);
  await fill(await save.open(all(files), () => {}), files);
  assert.deepEqual([...disk.files.keys()].sort(), ['0 (1).bin', '0 (2).bin', '0.bin', '1 (1).bin', '1.bin', 'other']);
  assert.equal(disk.files.get('0.bin'), 'old');
  assert.equal(disk.files.get('1 (1).bin').length, 20);
});

test('stopping removes what was made, and only that', async () => {
  const disk = folder({existing: ['0.bin']});
  const save = saver({pickers: {showDirectoryPicker: async () => disk}});
  const files = list(10, 20);
  const sink = await save.open(all(files), () => {});
  await sink.start(0, files[0]);
  await sink.write(new Uint8Array(10));
  await sink.end(0);
  await sink.start(1, files[1]);
  await sink.abort();
  assert.deepEqual([...disk.files], [['0.bin', 'old']]);
});

test('a full disk is told as such', async () => {
  const disk = folder({space: MiB});
  const save = saver({pickers: {showSaveFilePicker: async () => disk.handle('a')}});
  const files = list(5 * MiB);
  await assert.rejects(async () => fill(await save.open(all(files), () => {}), files), {reason: 'space'});
});

test('closing the picker is a change of mind, a picker that does not work means memory', async () => {
  const files = list(3);
  assert.equal(await saver({pickers: {showSaveFilePicker: async () => { throw named('AbortError'); }}}).open(all(files), () => {}), null);
  const save = saver({pickers: {showSaveFilePicker: async () => { throw named('SecurityError'); }}});
  let got;
  await fill(await save.open(all(files), result => { got = result; }), files);
  assert.equal(got[0].name, '0.bin');
  await assert.rejects(save.open(all(list(2000 * MiB)), () => {}), {name: 'SecurityError'});
});

test('without a picker files stay in memory, whole and without the type they claim', async () => {
  const save = saver();
  const files = [{name: 'a.html', size: 40 * MiB, type: 'text/html'}, {name: 'rỗng', size: 0, type: ''}];
  let got;
  await fill(await save.open(all(files), result => { got = result; }), files, 3 * MiB + 1);
  assert.deepEqual(got.map(({name, blob}) => [name, blob.size, blob.type]), [['a.html', 40 * MiB, 'application/octet-stream'], ['rỗng', 0, 'application/octet-stream']]);
  assert.ok(Buffer.from(await got[0].blob.arrayBuffer()).every(byte => byte === 1));
});

test('what fits depends on the browser and the device', () => {
  const big = 400 * MiB;
  assert.equal(saver().fits(all(list(big))), true);
  assert.equal(saver().fits(all(list(1025 * MiB))), false);
  assert.equal(saver({userAgent: 'Android'}).fits(all(list(big))), false);
  assert.equal(saver({finger: true}).fits(all(list(big))), false);
  const picker = saver({userAgent: 'Android', pickers: {showSaveFilePicker() {}}});
  assert.equal(picker.fits(all(list(big))), true);
  assert.equal(picker.fits(all(list(big, 1))), false, 'there is no folder picker');
});

test('files are read in pieces', async () => {
  const source = saver().sourceOf(new File(['0123456789'], 'số.txt', {type: 'text/plain'}));
  assert.deepEqual([source.name, source.size, source.type], ['số.txt', 10, 'text/plain']);
  assert.equal(Buffer.from(await source.read(3, 4)).toString(), '3456');
});

/* ---- Folders ---- */

const inFolder = (...entries) => {
  const files = entries.map(([path, content]) => ({name: path.split('/').pop(), path, size: Buffer.byteLength(content), content}));
  return {files, total: files.reduce((sum, {size}) => sum + size, 0), list: {count: files.length, bytes: 0, name: 'Ảnh', folders: 1}};
};
/** As it comes: when it is accepted nobody knows yet what is in it. */
async function fillFolder(sink, {files}) {
  for (const [index, file] of files.entries()) {
    await sink.start(index, file);
    const bytes = Buffer.from(file.content);
    for (let from = 0; from < bytes.length; from += 100000) await sink.write(new Uint8Array(bytes.subarray(from, from + 100000)));
    await sink.end(index);
  }
  await sink.finish();
}

test('a folder goes into the chosen one, under a name that is free, and nothing there is touched', async () => {
  const disk = folder({existing: ['Ảnh', 'lẻ.txt', 'Ảnh (1)']});
  const save = saver({pickers: {showDirectoryPicker: async () => disk}});
  const transfer = inFolder(['Ảnh/a.txt', 'một'], ['Ảnh/Ngày 1/b.txt', 'hai'], ['Ảnh/rỗng', ''], ['lẻ.txt', 'ba'], ['Ảnh/Ngày 1/tắt.lnk', 'x']);
  assert.deepEqual([save.folderAs(transfer), save.fits({...transfer, total: 5000 * MiB})], ['disk', true]);
  let done = 'not yet';
  await fillFolder(await save.open({...transfer, files: []}, result => { done = result; }), transfer);
  assert.equal(done, null);
  assert.deepEqual(disk.all().filter(([name]) => name.startsWith('Ảnh (2)') || name.startsWith('lẻ')), [
    ['lẻ.txt', 'old'], ['Ảnh (2)/a.txt', 'một'], ['Ảnh (2)/Ngày 1/b.txt', 'hai'], ['Ảnh (2)/Ngày 1/tắt.lnk_', 'x'], ['Ảnh (2)/rỗng', ''], ['lẻ (1).txt', 'ba']]);
});

test('when a folder stops early the finished files stay and the other one goes', async () => {
  const disk = folder();
  const save = saver({pickers: {showDirectoryPicker: async () => disk}});
  const {files} = inFolder(['x/a', 'một'], ['x/b', 'hai']);
  const sink = await save.open({...inFolder(['x/a', '1']), files: []}, () => {});
  assert.equal(sink.keepsPart, true);
  await sink.start(0, files[0]);
  await sink.write(new Uint8Array(Buffer.from('một')));
  await sink.end(0);
  await sink.start(1, files[1]);
  await sink.write(new Uint8Array(1));
  await sink.abort();
  assert.deepEqual(disk.all(), [['x/a', 'một']]);
});

test('without a folder picker one zip file is made, which other programs can read', async () => {
  const save = saver();
  const long = `${'ế'.repeat(80)}.txt`;
  const transfer = inFolder(['Ảnh/a.txt', 'một'], ['Ảnh/rỗng', ''], ['Ảnh/Ngày 1/to.bin', 'x7'.repeat(20 * MiB)], [`Ảnh/Ngày 1/${long}`, 'dài'], ['lẻ.txt', 'bên cạnh']);
  assert.equal(save.folderAs(transfer), 'zip');
  let got;
  await fillFolder(await save.open({...transfer, files: []}, result => { got = result; }), transfer);
  assert.equal(got.length, 1);
  assert.deepEqual([got[0].name, got[0].blob.type], ['Ảnh.zip', 'application/zip']);
  const where = mkdtempSync(path.join(tmpdir(), 'zip-'));
  const zip = path.join(where, 'a.zip');
  writeFileSync(zip, Buffer.from(await got[0].blob.arrayBuffer()));
  // Two readers that have nothing to do with this one.
  execFileSync('python3', ['-I', '-c', `
import sys, zipfile
archive = zipfile.ZipFile(sys.argv[1])
assert archive.testzip() is None
assert all(one.compress_type == 0 and one.flag_bits == 0x800 and one.external_attr >> 16 == 0o100644 for one in archive.infolist())
archive.extractall(sys.argv[2])`, zip, path.join(where, 'out')]);
  assert.deepEqual(readdirSync(path.join(where, 'out'), {recursive: true, withFileTypes: true}).filter(one => one.isFile()).length, 5);
  for (const {path: name, content} of transfer.files) assert.ok(readFileSync(path.join(where, 'out', name)).equals(Buffer.from(content)), name);
});

test('the checksum agrees with the one of Node, in pieces of every length', () => {
  const {crc32: own} = loadScripts(['share-zip.js']).ClipCascadeZip;
  const bytes = Uint8Array.from({length: 1000}, (_, index) => index * 31 + (index >> 3));
  for (let length = 0; length < 40; length++) assert.equal(own(bytes.subarray(3, 3 + length)), crc32(bytes.subarray(3, 3 + length)), `${length}`);
  let crc = 0;
  for (let from = 0, step = 1; from < bytes.length; from += step++) crc = own(bytes.subarray(from, from + step), crc);
  assert.equal(crc, crc32(bytes));
});

test('a zip file that would be too large for its format or for the memory is never begun', () => {
  const zip = loadScripts(['share-zip.js']).ClipCascadeZip;
  assert.deepEqual([zip.fits(5000, 1024 * MiB), zip.fits(1, 4095 * MiB), zip.fits(1, 4096 * MiB), zip.fits(70000, 1)], [true, true, false, false]);
  const save = saver();
  const list = {count: 3, bytes: 0, name: 'x', folders: 1};
  assert.deepEqual([save.fits({files: [], total: 1024 * MiB, list}), save.fits({files: [], total: 1024 * MiB + 1, list})], [true, false]);
});
