import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const {STRINGS, translate} = require('../Strings.js');
const {
  canWait, folderProblem, formatBytes, percent, waitingTime, recentTransfers, splitTransfers, transferTitle, shortName, fileNames, transferStatus, transferTone, transferWay,
  devicesState,
} = require('../FileSharingRules.js');

const vi = (key, params) => translate('vi', key, params);
const en = (key, params) => translate('en', key, params);
const folder = () => 'Downloads/ClipCascade';
const transfer = {
  id: '1', outgoing: false, device: 'Máy của Lan', name: 'Phim.mp4', files: 1, finishedFiles: 0,
  total: 50_000_000, moved: 12_345_678, speed: 0, phase: 'moving', outcome: null, way: 'tcp', folder: 'downloads',
};
const status = (changes, t = vi, language = 'vi') => transferStatus({...transfer, ...changes}, t, language, folder);

test('sizes read like in Android’s own file list', () => {
  const cases = [[0, '0 KB'], [1, '1 KB'], [999, '1 KB'], [1000, '1 KB'], [45_600, '46 KB'], [999_499, '1000 KB'], [999_500, '1.0 MB'],
    [12_345_678, '12.3 MB'], [123_456_789, '123 MB'], [2_147_483_648, '2.1 GB'], [5e12, '5.0 TB'], [5e15, '5000 TB'], [-5, '0 KB']];
  for (const [bytes, text] of cases) assert.equal(formatBytes(bytes, 'en'), text, String(bytes));
  assert.equal(formatBytes(12_345_678, 'vi'), '12,3 MB');
});

test('every way a transfer can end has a sentence', () => {
  const source = fs.readFileSync(path.join(root, 'android/app/src/main/java/com/clipcascade/files/Transfers.kt'), 'utf8');
  const list = /enum class Outcome\([^]*?\{([^]*?)\n\}/.exec(source)[1];
  const codes = [...list.matchAll(/^ {4}[A-Z_]+\("(\w+)"/gm)].map(match => match[1]);
  assert.ok(codes.length > 15 && codes.includes('done'));
  for (const code of codes.filter(code => code !== 'done')) assert.ok(STRINGS.en[`share.end.${code}`], code);
  const sentences = Object.keys(STRINGS.en).filter(key => key.startsWith('share.end.')).map(key => key.slice(10));
  assert.deepEqual(sentences.sort(), codes.filter(code => code !== 'done').sort());
});

test('a transfer says what it is doing', () => {
  assert.equal(transferTitle(transfer, vi), 'Từ Máy của Lan');
  assert.equal(transferTitle({...transfer, outgoing: true, device: ''}, en), 'To another device');
  assert.equal(fileNames({...transfer, files: 3}, vi), 'Phim.mp4 và 2 tệp khác');
  const long = `Hóa đơn.pdf${' '.repeat(200)}${'ế'.repeat(20)}.exe`;
  assert.equal(fileNames({...transfer, name: long, files: 3}, vi), `Hóa đơn.pdf${' '.repeat(24)}…${'ế'.repeat(20)}.exe và 2 tệp khác`);
  assert.equal(shortName(`${'😀'.repeat(56)}.exe`), `${'😀'.repeat(56)}.exe`);
  assert.equal(status({phase: 'waiting'}), 'Đang chờ đến lượt');
  assert.equal(status({phase: 'away'}), 'Đang đợi thiết bị kia kết nối lại…');
  assert.equal(status({}), '12,3 MB trên 50,0 MB');
  assert.equal(status({speed: 3_210_000}), '12,3 MB trên 50,0 MB · 3,2 MB/s');
  assert.equal(percent(transfer), 24);
  assert.equal(percent({...transfer, total: 0, moved: 0}), 0);
  assert.equal(percent({...transfer, total: 0, moved: 0, outcome: 'done'}), 100);
});

test('the end says what happened, what to do and what was kept', () => {
  assert.equal(status({outcome: 'done', finishedFiles: 1}), 'Đã lưu 1 tệp vào Downloads/ClipCascade.');
  assert.equal(status({outcome: 'done', outgoing: true, files: 2, finishedFiles: 2}, en, 'en'), 'Sent 2 files.');
  assert.equal(status({outcome: 'cancelled'}), 'Đã hủy.');
  assert.equal(status({outcome: 'lost', files: 3, finishedFiles: 2}),
    `${STRINGS.vi['share.end.lost']} 2 trên 3 tệp đã đến trước đó và được giữ lại.`);
  assert.deepEqual(['done', 'cancelled', 'cancelledThere', 'lost', null].map(outcome => transferTone({...transfer, outcome})),
    ['ok', 'muted', 'muted', 'danger', 'muted']);
});

test('a transfer without a network says that it goes on, and for how long it waits', () => {
  const waits = {...transfer, phase: 'paused', secondsLeft: 540};
  assert.equal(status(waits), 'Đang chờ mạng, sẽ tự gửi tiếp');
  assert.equal(waitingTime(waits, vi), 'Chờ thêm tối đa 9 phút, phần đã đến vẫn được giữ.');
  assert.equal(waitingTime({...waits, secondsLeft: 60}, en), 'It waits for up to 1 more minute and keeps what has arrived.');
  assert.equal(waitingTime({...waits, secondsLeft: 30}, vi), 'Chờ thêm tối đa 30 giây.');
  assert.equal(waitingTime(transfer, vi), '');
  assert.equal(waitingTime({...waits, outcome: 'cancelled'}, vi), '');
  assert.equal(transferTone(waits), 'warn');
  assert.deepEqual(splitTransfers([waits]).current, [waits]);
});

test('a folder goes by its name and counts its files', () => {
  const sent = {...transfer, name: 'Ảnh Đà Lạt', folders: 1, files: 500, finishedFiles: 123};
  assert.equal(fileNames(sent, vi), 'Ảnh Đà Lạt');
  assert.equal(status(sent), '123 / 500 tệp · 12,3 MB trên 50,0 MB');
  assert.equal(status({...sent, speed: 1_000_000}, en, 'en'), '123 / 500 files · 12.3 MB of 50.0 MB · 1.0 MB/s');
  assert.equal(status({...sent, outcome: 'done'}), 'Đã lưu 500 tệp vào Downloads/ClipCascade.');
});

test('whoever is too old for folders is named', () => {
  assert.equal(folderProblem({words: false}, {folders: false}), 'server');
  assert.equal(folderProblem({words: true}, {folders: false}), 'device');
  assert.equal(folderProblem({words: true}, {folders: true}), null);
});

test('the home screen shows everything that is going on and the last three', () => {
  const list = [null, 'done', 'done', 'lost', 'done', null].map((outcome, id) => ({id, outcome}));
  assert.deepEqual(recentTransfers(list).map(item => item.id), [0, 3, 4, 5]);
  assert.deepEqual(recentTransfers([]), []);
});

test('what goes on comes first, and what just ended keeps its place', () => {
  const {current, earlier} = splitTransfers([
    {id: 0, outcome: 'done'}, {id: 1, outcome: null}, {id: 2, outcome: 'lost', justEnded: true}, {id: 3, outcome: null}, {id: 4, outcome: 'done'},
  ]);
  assert.deepEqual(current.map(item => item.id), [1, 2, 3]);
  assert.deepEqual(earlier.map(item => item.id), [0, 4]);
});

test('the list of devices explains why it is empty', () => {
  assert.equal(devicesState({connected: false, devices: []}), 'sync');
  assert.equal(devicesState({connected: true, devices: []}), 'alone');
  assert.equal(devicesState({connected: true, devices: [{id: '1'}]}), 'ready');
});

test('a device that is off counts when the server can keep something for it', () => {
  const state = (problem, held) => ({connected: true, devices: [], held: {problem, devices: [{id: '1', held}]}});
  assert.equal(devicesState(state(null, true)), 'ready');
  assert.equal(devicesState(state(null, false)), 'alone');
  assert.equal(devicesState(state('encryption', true)), 'alone');
  assert.equal(devicesState({...state(null, true), connected: false}), 'sync');
  assert.equal(devicesState({connected: true, devices: [], held: null}), 'alone');
  assert.ok(canWait(state(null, true), {held: true}));
  // The words of the engine for what is the matter.
  const source = fs.readFileSync(path.join(root, 'android/app/src/main/java/com/clipcascade/held/HeldFiles.kt'), 'utf8');
  const problemsOf = name => [...source.split(`private val ${name} get()`)[1].split('\n    }\n')[0].matchAll(/ -> "(\w+)"$/gm)].map(match => match[1]);
  const problems = problemsOf('problem');
  assert.deepEqual(problems, ['server', 'off', 'encryption']);
  for (const problem of problems) assert.ok(STRINGS.en[`share.offProblem.${problem}`], problem);
  assert.deepEqual(problemsOf('linkProblem'), ['server', 'off', 'links']);
  for (const problem of problemsOf('linkProblem')) assert.ok(STRINGS.en[`links.problem.${problem}`], problem);
  const phases = /enum class HeldPhase \{([^}]*)\}/.exec(source)[1].match(/[A-Z]+/g).map(phase => phase.toLowerCase());
  for (const phase of phases.filter(phase => phase !== 'moving')) assert.ok(STRINGS.en[`share.phase.${phase}`], phase);
});

test('what the server keeps says where it is and how it ended', () => {
  const sent = {...transfer, outgoing: true, way: 'held', used: 1_500_000_000, limit: 2_147_483_648};
  const way = (changes, t = vi) => transferWay({...sent, ...changes}, t);
  assert.equal(way({}), 'Đang gửi lên máy chủ');
  assert.equal(way({phase: 'held'}), '');
  assert.equal(way({outgoing: false}), 'Gửi lúc máy này đang tắt');
  assert.equal(way({outgoing: false, outcome: 'done'}, en), 'Sent while this device was off');
  assert.equal(transferWay({...transfer, way: 'tcp'}, vi), '');
  assert.equal(transferWay({...transfer, way: 'relay'}, vi), STRINGS.vi['share.viaServer']);
  assert.equal(transferWay({...transfer, way: 'relay', outcome: 'done'}, vi), '');
  assert.equal(status({...sent, phase: 'held', hoursLeft: 23}), 'Đang chờ Máy của Lan bật lên. Còn 23 giờ.');
  assert.equal(status({...sent, phase: 'held', hoursLeft: 23, isThere: true}), 'Đang chờ Máy của Lan nhận. Còn 23 giờ.');
  assert.equal(status({...sent, outcome: 'done', finishedFiles: 1}, en, 'en'), 'Máy của Lan has received it.');
  assert.equal(status({...sent, outcome: 'heldFull'}), 'Máy chủ đang giữ 1,5 GB trong mức 2,1 GB của bạn. Hủy bớt tệp đang chờ hoặc link rồi thử lại.');
  assert.equal(status({...sent, outcome: 'heldExpired'}, en, 'en'), 'Máy của Lan did not receive the files within 24 hours, so the server deleted them. Send them again.');
  // Nothing says how long something on the server waits for the network of this phone.
  assert.equal(waitingTime({...sent, outgoing: false, phase: 'paused'}, vi), '');
  assert.equal(fileNames({...sent, name: '', files: 3}, vi), 'Tệp đã gửi trước đó');
  for (const key of Object.keys(STRINGS.vi).filter(key => key.startsWith('share.end.held'))) {
    assert.doesNotMatch(status({...sent, outcome: key.slice(10)}), /[{}]/, key);
  }
});

test('only the files named after Android need a phone', () => {
  for (const part of ['files', 'held']) {
    const folderPath = path.join(root, 'android/app/src/main/java/com/clipcascade', part);
    for (const name of fs.readdirSync(folderPath)) {
      const needsPhone = /^import (android|com\.facebook|okhttp3|org\.json)/m.test(fs.readFileSync(path.join(folderPath, name), 'utf8'));
      assert.equal(needsPhone, name.startsWith('Android'), name);
    }
  }
});
