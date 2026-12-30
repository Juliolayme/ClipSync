// Run with: node --test ClipCascade_Server/web-tests/signed-in.test.mjs
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {settle} from './load-scripts.mjs';
import {readPage, Target} from './small-dom.mjs';

const resources = path.join(path.dirname(fileURLToPath(import.meta.url)), '../ClipCascade_Backend/src/main/resources');
const NOW = new Date(2026, 11, 30, 15, 0).getTime();
const HOUR = 60 * 60 * 1000;
const device = (id, more) => ({id, name: '', kind: '', system: '', signedInAt: NOW - 48 * HOUR, lastUsedAt: NOW - HOUR, connected: false, current: false, ...more});
const OWN = device('own', {name: 'Chrome', kind: 'browser', system: 'windows', current: true});
const PHONE = device('p/1', {name: 'RMX3301', kind: 'android', connected: true});

/** The signed-in page with the list open. answer(method, url) gives the answers. */
async function open(devices, {language = 'vi', ahead = 0, isOpen = true} = {}) {
  const document = readPage(path.join(resources, 'static/index.html'));
  const page = {document, asked: [], devices, passwords: 0};
  const ask = async (method, url) => {
    page.asked.push(`${method} ${url}`);
    const {error} = page;
    page.error = undefined; // Only for one question.
    if (error) throw error;
    return {version: 1, now: NOW, devices: page.devices};
  };
  const window = Object.assign(new Target(), {navigator: {language}, ClipCascadeApi: {getJson: url => ask('GET', url), send: ask}});
  const globals = {
    window, document, navigator: window.navigator, console: {warn() {}}, module: undefined, globalThis: window, setTimeout() {},
    CustomEvent: class { constructor(type) { this.type = type; } }, localStorage: {getItem: () => null, setItem() {}},
    Date: class extends Date { static now() { return NOW + ahead; } },
  };
  for (const name of ['strings.js', 'i18n.js', 'ui.js', 'signed-in.js']) {
    new Function(...Object.keys(globals), readFileSync(path.join(resources, 'static/assets/js', name), 'utf8'))(...Object.values(globals));
  }
  document.fire('DOMContentLoaded');
  page.byId = id => document.getElementById(id);
  page.rows = () => page.byId('signed-in-list').children.map(row => row.textContent);
  page.i18n = window.ClipCascadeI18n;
  page.list = window.ClipCascadeSignedIn;
  page.list.init({changePassword: () => page.passwords++});
  page.answer = async yes => {
    const dialog = document.querySelector('dialog[role=alertdialog]');
    page.question = dialog.textContent;
    dialog.querySelector(yes ? '.btn-danger-fill' : '.btn').click();
    await settle();
  };
  page.byId('signed-in-details').open = isOpen;
  page.byId('signed-in-details').fire('toggle');
  await settle();
  return page;
}

test('each device says what it is, when it was used, and which one this is', async () => {
  const page = await open([OWN, PHONE,
    device('c', {kind: 'computer'}), device('u', {lastUsedAt: NOW - 24 * HOUR}), device('b', {kind: 'browser', system: 'iphone', name: 'Safari'}),
    device('w', {name: 'Máy của Lan', kind: 'windows', lastUsedAt: NOW - 100 * HOUR}), device('m', {kind: 'mac'}), device('x', {kind: 'browser'}), device('n', {kind: 'toaster'})]);
  assert.deepEqual(page.asked, ['GET /my-devices']);
  assert.deepEqual(page.rows(), [
    'Chrome trên Windows Máy nàyĐăng nhập ngày 28/12/2026 lúc 15:00',
    'RMX3301 Máy Android · Đang kết nối · Đăng nhập ngày 28/12/2026 lúc 15:00Đăng xuất máy này',
    'Máy tính chưa rõ tên Máy tính · Dùng gần nhất hôm nay lúc 14:00 · Đăng nhập ngày 28/12/2026 lúc 15:00Đăng xuất máy này',
    'Thiết bị chưa rõ tên Dùng gần nhất hôm qua lúc 15:00 · Đăng nhập ngày 28/12/2026 lúc 15:00Đăng xuất máy này',
    'Safari trên iPhone Dùng gần nhất hôm nay lúc 14:00 · Đăng nhập ngày 28/12/2026 lúc 15:00Đăng xuất máy này',
    'Máy của Lan Máy tính Windows · Dùng gần nhất ngày 26/12/2026 lúc 11:00 · Đăng nhập ngày 28/12/2026 lúc 15:00Đăng xuất máy này',
    'Máy Mac Dùng gần nhất hôm nay lúc 14:00 · Đăng nhập ngày 28/12/2026 lúc 15:00Đăng xuất máy này',
    'Trình duyệt Dùng gần nhất hôm nay lúc 14:00 · Đăng nhập ngày 28/12/2026 lúc 15:00Đăng xuất máy này',
    'Thiết bị chưa rõ tên Dùng gần nhất hôm nay lúc 14:00 · Đăng nhập ngày 28/12/2026 lúc 15:00Đăng xuất máy này',
  ]);
  page.i18n.setLanguage('en');
  assert.match(page.rows()[1], /^RMX3301 Android device · Connected · Signed in on 28\/12\/2026 at 15:00Sign out this device$/);
  const shifted = await open([OWN, PHONE], {ahead: 5 * HOUR});
  assert.match(shifted.rows()[0], /28\/12\/2026 lúc 20:00/, 'in the time that the clock here shows');
});

test('a name is only ever text', async () => {
  const page = await open([OWN, device('t', {name: '<img src=x>{time}', kind: 'android'})]);
  assert.match(page.rows()[1], /^<img src=x>\{time\} Máy Android/);
  assert.equal(page.byId('signed-in-list').querySelectorAll('img').length, 0);
});

test('signing one out asks first, then says it and offers to change the password', async () => {
  const page = await open([OWN, PHONE]);
  const button = page.byId('signed-in-list').querySelectorAll('button');
  assert.equal(button.length, 1, 'none for this device');
  assert.equal(button[0].getAttribute('aria-label'), 'Đăng xuất RMX3301');
  button[0].click();
  await page.answer(false);
  assert.match(page.question, /Đăng xuất RMX3301\?.*khóa mã hóa cũ vẫn còn trên máy đó.*đổi mật khẩu/);
  assert.equal(page.asked.length, 1);
  button[0].click();
  page.devices = [OWN];
  await page.answer(true);
  assert.deepEqual(page.asked.slice(1), ['DELETE /my-devices/p%2F1', 'GET /my-devices']);
  assert.equal(page.rows().length, 1);
  assert.equal(page.byId('signed-in-alone').hidden, false);
  assert.equal(page.byId('signed-in-others').hidden, true);
  assert.match(page.byId('signed-in-done').textContent, /Đã đăng xuất RMX3301\. Nếu bạn bị mất máy/);
  assert.equal(page.document.activeElement.tag, 'summary');
  page.byId('signed-in-done').querySelector('button').click();
  assert.equal(page.passwords, 1);
});

test('one that is signed out already counts as done, and a failure keeps the list', async () => {
  const page = await open([OWN, PHONE]);
  const press = async error => {
    page.byId('signed-in-list').querySelector('button').click();
    page.error = error;
    await page.answer(true);
  };
  await press(Object.assign(new Error(), {status: 404}));
  assert.equal(page.byId('signed-in-done').hidden, false);
  page.byId('signed-in-done').hidden = true;
  await press(new Error('no network'));
  assert.equal(page.byId('signed-in-done').hidden, true);
  assert.equal(page.document.querySelector('.toast-danger').textContent, 'Chưa đăng xuất được RMX3301. Hãy kiểm tra kết nối rồi thử lại.');
  assert.equal(page.rows().length, 2);
});

test('all others at once', async () => {
  const page = await open([OWN, PHONE, device('u')]);
  page.byId('signed-in-others').click();
  page.devices = [OWN];
  await page.answer(true);
  assert.match(page.question, /^Đăng xuất mọi máy khác\?/);
  assert.deepEqual(page.asked.slice(1), ['DELETE /my-devices', 'GET /my-devices']);
});

test('a long list begins short', async () => {
  const page = await open([OWN, ...Array.from({length: 300}, (_, i) => device(String(i)))]);
  assert.equal(page.rows().length, 10);
  assert.equal(page.byId('signed-in-more').textContent, 'Hiện cả 301 thiết bị');
  page.byId('signed-in-more').click();
  assert.equal(page.rows().length, 301);
  assert.equal(page.byId('signed-in-more').hidden, true);
});

test('nothing is asked while it is closed, and no answer is said with a way to try again', async () => {
  const page = await open([OWN], {isOpen: false});
  await page.list.refresh();
  assert.deepEqual(page.asked, []);
  page.error = new Error('no network');
  page.list.show();
  page.byId('signed-in-details').fire('toggle');
  await settle();
  assert.match(page.byId('signed-in-failed').textContent, /Chưa tải được danh sách/);
  assert.equal(page.byId('signed-in-loading').hidden, true);
  page.byId('signed-in-failed').querySelector('button').click();
  await settle();
  assert.equal(page.byId('signed-in-failed').hidden, true);
  assert.equal(page.rows().length, 1);
});
