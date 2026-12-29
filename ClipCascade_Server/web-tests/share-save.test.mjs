// Run with: node --test ClipCascade_Server/web-tests/share-save.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import {loadScripts} from './load-scripts.mjs';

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
  world.getFileHandle = async (name, {create = false} = {}) => {
    if (files.get(name) === 'folder') throw named('TypeMismatchError');
    if (!files.has(name) && !create) throw named('NotFoundError');
    if (!files.has(name)) files.set(name, '');
    return world.handle(name);
  };
  return world;
}

function saver({pickers = {}, userAgent = 'Windows', finger = false} = {}) {
  return loadScripts(['share-save.js'], {
    navigator: {userAgent}, console: {warn() {}},
    window: {matchMedia: () => ({matches: finger}), ...pickers},
  }).ClipCascadeShareSave;
}
const list = (...sizes) => sizes.map((size, index) => ({name: `${index}.bin`, size}));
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
  await fill(await save.open(files, 5 * MiB, result => { done = result; }), files);
  assert.deepEqual([asked, done], [[{suggestedName: '0.bin'}], null]);
  assert.equal(disk.files.get('mine.bin').length, 5 * MiB);
  assert.ok(disk.writes <= 6, `${disk.writes} writes`);
});

test('several files go into a chosen folder and never over what is there', async () => {
  const disk = folder({existing: ['0.bin', '0 (1).bin', 'other']});
  disk.files.set('1.bin', 'folder');
  const save = saver({pickers: {showDirectoryPicker: async () => disk}});
  const files = list(10, 20);
  await fill(await save.open(files, 30, () => {}), files);
  assert.deepEqual([...disk.files.keys()].sort(), ['0 (1).bin', '0 (2).bin', '0.bin', '1 (1).bin', '1.bin', 'other']);
  assert.equal(disk.files.get('0.bin'), 'old');
  assert.equal(disk.files.get('1 (1).bin').length, 20);
});

test('stopping removes what was made, and only that', async () => {
  const disk = folder({existing: ['0.bin']});
  const save = saver({pickers: {showDirectoryPicker: async () => disk}});
  const files = list(10, 20);
  const sink = await save.open(files, 30, () => {});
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
  await assert.rejects(async () => fill(await save.open(files, 5 * MiB, () => {}), files), {reason: 'space'});
});

test('closing the picker is a change of mind, a picker that does not work means memory', async () => {
  const files = list(3);
  assert.equal(await saver({pickers: {showSaveFilePicker: async () => { throw named('AbortError'); }}}).open(files, 3, () => {}), null);
  const save = saver({pickers: {showSaveFilePicker: async () => { throw named('SecurityError'); }}});
  let got;
  await fill(await save.open(files, 3, result => { got = result; }), files);
  assert.equal(got[0].name, '0.bin');
  await assert.rejects(save.open(list(2000 * MiB), 2000 * MiB, () => {}), {name: 'SecurityError'});
});

test('without a picker files stay in memory, whole and without the type they claim', async () => {
  const save = saver();
  const files = [{name: 'a.html', size: 40 * MiB, type: 'text/html'}, {name: 'rỗng', size: 0, type: ''}];
  let got;
  await fill(await save.open(files, 40 * MiB, result => { got = result; }), files, 3 * MiB + 1);
  assert.deepEqual(got.map(({name, blob}) => [name, blob.size, blob.type]), [['a.html', 40 * MiB, 'application/octet-stream'], ['rỗng', 0, 'application/octet-stream']]);
  assert.ok(Buffer.from(await got[0].blob.arrayBuffer()).every(byte => byte === 1));
});

test('what fits depends on the browser and the device', () => {
  const big = 400 * MiB;
  assert.equal(saver().fits(list(big), big), true);
  assert.equal(saver().fits(list(1025 * MiB), 1025 * MiB), false);
  assert.equal(saver({userAgent: 'Android'}).fits(list(big), big), false);
  assert.equal(saver({finger: true}).fits(list(big), big), false);
  const picker = saver({userAgent: 'Android', pickers: {showSaveFilePicker() {}}});
  assert.equal(picker.fits(list(big), big), true);
  assert.equal(picker.fits(list(big, 1), big + 1), false, 'there is no folder picker');
});

test('files are read in pieces', async () => {
  const source = saver().sourceOf(new File(['0123456789'], 'số.txt', {type: 'text/plain'}));
  assert.deepEqual([source.name, source.size, source.type], ['số.txt', 10, 'text/plain']);
  assert.equal(Buffer.from(await source.read(3, 4)).toString(), '3456');
});
