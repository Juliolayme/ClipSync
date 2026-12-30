import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {readDevices, deviceName, deviceDetails, timeOf, listDevices, signOutDevice} = require('../SignedInDevices.js');
const {translate} = require('../Strings.js');
const vi = (key, params) => translate('vi', key, params);

const NOW = new Date(2026, 11, 30, 15, 4).getTime();
const HOUR = 3600000;
const SERVER = 'https://clip.example.com';
const device = values => ({
  id: 'a', name: 'Máy bàn', kind: 'windows', system: '', signedInAt: NOW - 50 * HOUR, lastUsedAt: NOW - HOUR, connected: false, current: false, ...values,
});
const list = devices => ({version: 1, now: NOW, devices});

test('the list, in the time of this phone and without what turns a text around', () => {
  const [own, odd] = readDevices(list([
    device({current: true, connected: true}),
    {id: 'b', name: `  ab\u202e\n\u200bc${'x'.repeat(100)}`, kind: 5, connected: 'yes', lastUsedAt: 'soon', signedInAt: -1},
    {id: 7}, null, 'x',
  ]), NOW + 1000);
  assert.deepEqual(own, device({current: true, connected: true, signedInAt: NOW - 50 * HOUR + 1000, lastUsedAt: NOW - HOUR + 1000}));
  assert.deepEqual(odd, {id: 'b', name: `abc${'x'.repeat(61)}`, kind: '', system: '', signedInAt: null, lastUsedAt: null, connected: false, current: false});
  for (const answer of [null, {}, {version: 2, now: 1, devices: []}, {version: 1, devices: []}, {version: 1, now: 1, devices: 'x'}]) {
    assert.equal(readDevices(answer, NOW), null);
  }
});

test('what a person calls a device', () => {
  const name = values => deviceName(device(values), vi);
  assert.equal(name({}), 'Máy bàn');
  assert.equal(name({name: 'Chrome', kind: 'browser', system: 'windows'}), 'Chrome trên Windows');
  assert.equal(name({name: '', kind: 'browser', system: 'toString'}), 'Trình duyệt');
  assert.equal(name({name: '', kind: 'android'}), 'Máy Android');
  assert.equal(name({name: '', kind: 'computer'}), 'Máy tính chưa rõ tên');
  assert.equal(name({name: '', kind: 'constructor'}), 'Thiết bị chưa rõ tên');
});

test('since when, and when it was used last', () => {
  assert.equal(timeOf(NOW, vi, NOW), 'hôm nay lúc 15:04');
  assert.equal(timeOf(NOW - 16 * HOUR, vi, NOW), 'hôm qua lúc 23:04');
  assert.equal(timeOf(new Date(2026, 0, 5, 7, 8).getTime(), vi, NOW), 'ngày 05/01/2026 lúc 07:08');
  assert.deepEqual(deviceDetails(device(), vi, NOW), ['Máy tính Windows · Dùng gần nhất hôm nay lúc 14:04', 'Đăng nhập ngày 28/12/2026 lúc 13:04']);
  assert.deepEqual(deviceDetails(device({connected: true, name: ''}), vi, NOW)[0], 'Đang kết nối');
  assert.deepEqual(deviceDetails(device({current: true, signedInAt: null}), vi, NOW), ['Máy tính Windows']);
});

// A server as the phone meets it: every address answers something.
const server = (answers, seen = []) => async (url, {method, headers}) => {
  assert.ok(url.startsWith(`${SERVER}/`));
  const path = url.slice(SERVER.length);
  seen.push([method, path, headers?.['X-CSRF-TOKEN']]);
  const [status, body = ''] = answers[`${method} ${path}`] || answers[method] || [404];
  if (status === 0) throw new TypeError('Network request failed');
  return {ok: status < 400, status, text: async () => body, json: async () => JSON.parse(body)};
};
const LOGIN = [200, '<html>'];
const VALID = {'GET /validate-session': [200, 'OK'], 'GET /csrf-token': [200, '{"token":"abc"}']};

test('asking for the list, and why there may be none', async () => {
  const answer = await listDevices(server({...VALID, 'GET /my-devices': [200, JSON.stringify(list([device()]))]}), SERVER);
  assert.deepEqual(answer.devices.map(({id}) => id), ['a']);
  for (const [answers, problem] of [
    [{...VALID}, 'needsUpdate'], // 404
    [{...VALID, 'GET /my-devices': LOGIN}, 'needsUpdate'],
    [{GET: LOGIN}, 'signIn'],
    [{GET: [401]}, 'signIn'],
    [{GET: [0]}, 'connection'],
    [{GET: [503]}, 'connection'],
    [{GET: [500]}, 'server'],
  ]) assert.deepEqual(await listDevices(server(answers), SERVER), {problem}, problem);
});

test('signing out one device, or all others', async () => {
  const seen = [];
  assert.deepEqual(await signOutDevice(server({...VALID, DELETE: [204]}, seen), SERVER, 'a/b'), {});
  assert.deepEqual(seen.at(-1), ['DELETE', '/my-devices/a%2Fb', 'abc']);
  assert.deepEqual(await signOutDevice(server({...VALID, DELETE: [204]}, seen), SERVER), {});
  assert.deepEqual(seen.at(-1), ['DELETE', '/my-devices', 'abc']);
  assert.deepEqual(await signOutDevice(server(VALID), SERVER, 'a'), {}, 'it was signed out already');
  for (const [answers, problem, id] of [
    [VALID, 'server'], // 404 for all others: an older server
    [{...VALID, DELETE: [403]}, 'server', 'a'],
    [{GET: LOGIN, DELETE: [403]}, 'signIn', 'a'],
    [{...VALID, DELETE: [0]}, 'connection', 'a'],
  ]) assert.deepEqual(await signOutDevice(server(answers), SERVER, id), {problem}, problem);
});
