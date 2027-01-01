// Run with: node --test ClipCascade_Server/web-tests/held-pages.test.mjs
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {b64u, HeldServer, newInbox, openInboxNote, openRecords, random, sealedLink} from './held-world.mjs';
import {readPage, Target} from './small-dom.mjs';
import {until} from './share-world.mjs';

const resources = path.join(path.dirname(fileURLToPath(import.meta.url)), '../ClipCascade_Backend/src/main/resources');
const MiB = 1024 * 1024;

/** One browser with /get or /give open. */
function open(name, server, hash, {isSecure = true, language = 'vi', enabled = ['linksEnabled'], pickers = {}, more = {}} = {}) {
  const html = path.join(resources, `templates/${name}.html`);
  const document = readPage(html, enabled);
  const window = new Target();
  const page = {document, window, errors: [], downloads: [], server};
  const media = () => ({matches: false, addEventListener() {}});
  const navigator = {language, userAgent: 'Mozilla/5.0 (Windows NT 10.0) Chrome/130.0 Safari/537.36', ...more};
  Object.assign(window, {
    location: {hash, reload() { page.reloads = (page.reloads ?? 0) + 1; }}, isSecureContext: isSecure, crypto: isSecure ? webcrypto : {}, fetch: server.fetch,
    matchMedia: media, scrollTo() {}, document, navigator, localStorage: {getItem: () => null, setItem() {}}, ...pickers,
  });
  const URL_ = class extends URL { static createObjectURL(blob) { page.downloads.push(blob); return 'blob:x'; } static revokeObjectURL() {} };
  const globals = {
    window, document, navigator, URL: URL_, CustomEvent: class { constructor(type) { this.type = type; } }, module: undefined, globalThis: window,
    console: {warn: (...said) => page.errors.push(said.join(' '))}, setTimeout: (run, ms) => { const timer = setTimeout(run, page.quick ? Math.min(ms, 5) : ms); timer.unref(); return timer; },
  };
  const scripts = [...readFileSync(html, 'utf8').matchAll(/<script src="\/assets\/js\/([\w.-]+)"/g)].map(match => match[1]);
  for (const script of scripts) new Function(...Object.keys(globals), readFileSync(path.join(resources, 'static/assets/js', script), 'utf8'))(...Object.values(globals));
  document.fire('DOMContentLoaded');
  const byId = id => document.getElementById(id);
  return Object.defineProperties(page, Object.getOwnPropertyDescriptors({
    byId, text: id => byId(id).textContent, click: id => byId(id).click(),
    get shown() { return document.querySelectorAll('[data-held-state]').filter(part => part.isShown).map(part => part.dataset.heldState).join(); },
    get words() { return document.querySelectorAll('[data-held-state]').filter(part => part.isShown).map(part => part.textContent).join(); },
    shows: (part, what = '') => until(() => page.shown === part && page.words.includes(what), `${part} ${what}, not ${page.shown}: ${page.words} ${page.errors}`),
    choose(...files) { byId('give-files').files = files; byId('give-files').fire('change'); },
    chooseFolder(...files) { byId('give-folder').files = files; byId('give-folder').fire('change'); },
  }));
}

const source = (name, content) => ({path: name, size: content.length, read: async (offset, length) => content.subarray(offset, offset + length)});
const folder = [source('Ảnh Đà Lạt/a.bin', Buffer.from(random(2 * MiB))), source('Ảnh Đà Lạt/rỗng', Buffer.alloc(0))];
const single = [source('báo cáo.pdf', Buffer.from(random(MiB + 5)))];
async function linkTo(files, note, options) {
  const server = new HeldServer();
  const link = await sealedLink(files, note);
  server.addLink(link, options);
  return {server, hash: link.hash};
}
const oneFile = {name: 'báo cáo.pdf', folders: 0};

test('a link shows what is behind it, and the file goes to the downloads', async () => {
  const {server, hash} = await linkTo(single, oneFile);
  const page = open('get', server, hash);
  await page.shows('offer', 'báo cáo.pdf');
  assert.deepEqual([page.text('offer-size'), page.text('offer-from'), page.text('offer-until')], ['1 MB', 'Từ máy có tên “Máy của Lan”', 'Link còn dùng được 24 giờ.']);
  assert.match(page.words, /không phải từ ClipCascade/);
  page.click('offer-download');
  await page.shows('done', 'trình duyệt đưa tệp vào mục tải xuống');
  assert.deepEqual([page.downloads.length, page.downloads[0].type, page.downloads[0].size], [1, 'application/octet-stream', MiB + 5]);
  page.byId('done-files').firstElementChild.click();
  assert.equal(page.downloads.length, 2, 'the button saves it again');
  assert.equal(page.byId('done-files').textContent, 'Lưu báo cáo.pdf');
  assert.deepEqual(page.errors, []);
});

test('an iPhone downloads one file by itself, asks for a press inside another app, and keeps the screen on meanwhile', async () => {
  const safari = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1';
  const handed = [];
  const locks = [];
  const more = {
    canShare: ({files}) => files.length > 0, share: async ({files}) => { handed.push(files.map(({name, size}) => `${name} ${size}`).join()); },
    wakeLock: {request: async type => { const lock = {type, released: false, async release() { this.released = true; }}; locks.push(lock); return lock; }},
  };
  const {server, hash} = await linkTo(single, oneFile);
  const page = open('get', server, hash, {more: {...more, userAgent: safari}});
  await page.shows('offer');
  page.click('offer-download');
  await page.shows('done', 'mục Tải về');
  assert.equal(page.downloads.length, 1);
  await until(() => locks.length === 1 && locks[0].released, 'the screen to be let go');
  const [all, one] = page.byId('done-files').children;
  assert.deepEqual([all.textContent, one.textContent], ['Chọn chỗ lưu…', 'Lưu báo cáo.pdf']);
  all.click();
  one.click();
  assert.deepEqual([handed.join(), page.downloads.length], [`báo cáo.pdf ${MiB + 5}`, 2]);

  for (const inside of [{userAgent: safari.replace(/ Version.*/, ' Mobile/15E148')}, {userAgent: safari, standalone: true}]) {
    const other = open('get', server, hash, {more: {...more, ...inside}});
    await other.shows('offer');
    other.click('offer-download');
    await other.shows('done', 'chưa lưu vào máy');
    assert.equal(other.downloads.length, 0, 'nothing by itself');
    assert.equal(other.byId('done-files').children.length, 1);
    other.byId('done-files').firstElementChild.click();
    assert.equal(other.downloads.length, 0);
    assert.deepEqual(other.errors, []);
  }
  assert.equal(handed.length, 3);

  const old = open('get', server, hash, {more: {userAgent: safari, standalone: true}});
  await old.shows('offer');
  old.click('offer-download');
  await old.shows('done', 'chưa lưu vào máy');
  old.byId('done-files').firstElementChild.click();
  assert.equal(old.downloads.length, 1, 'without that window a download is the only way');
});

test('a folder becomes a zip file, which is said before', async () => {
  const {server, hash} = await linkTo(folder);
  const page = open('get', server, hash, {language: 'en'});
  await page.shows('offer', '2 files, 2 MB');
  assert.match(page.text('offer-as'), /one zip file: Ảnh Đà Lạt\.zip/);
  page.click('offer-download');
  await page.shows('done');
  assert.equal(page.downloads[0].type, 'application/zip');
});

test('names of strangers are text', async () => {
  const trap = '<img src=x onerror=alert(1)>';
  const {server, hash} = await linkTo(single, {name: `${trap}\u202e`, folders: 0, from: trap});
  const page = open('get', server, hash);
  await page.shows('offer', '_img src=x onerror=alert(1)_');
  assert.ok(page.text('offer-from').includes(trap));
  assert.equal(page.document.querySelectorAll('img').length, 0);
});

test('every link that does not work says why, and what to do', async () => {
  const {server, hash} = await linkTo(single, oneFile);
  const [, id, secret] = hash.split(',').length === 3 ? hash.split(',') : [];
  const shows = async (where, words, options) => {
    const page = open(where.name, where.server ?? server, where.hash, options);
    await page.shows('message', words);
    return page;
  };
  await shows({name: 'get', hash}, 'Địa chỉ này là http://', {isSecure: false});
  await shows({name: 'get', hash: ''}, 'Link thiếu phần sau dấu #');
  await shows({name: 'get', hash: `#1,${id}`}, 'Link thiếu phần sau dấu #');
  await shows({name: 'get', hash: `#1,${id},${b64u(random(32))}`}, 'Link thiếu phần sau dấu #');
  await shows({name: 'get', hash: `#1,${b64u(random(16))},${secret}`}, 'Có thể đã hết hạn, hết lượt tải, hoặc người gửi đã xóa');
  const inbox = newInbox();
  await shows({name: 'give', hash: inbox.hash}, 'Link này không nhận tệp nữa');
  await shows({name: 'give', hash: inbox.hash}, 'This link takes no more files', {language: 'en'});
  await shows({name: 'give', hash: inbox.hash.slice(0, -3)}, 'chưa gửi được gì');
  await shows({name: 'give', hash: `#1,${inbox.id},${b64u([4, ...random(64)])}`}, 'chưa gửi được gì');

  const refusing = {fetch: async () => Response.json({reason: 'wait', minutes: 7}, {status: 429})};
  await shows({name: 'get', hash, server: refusing}, 'Hãy thử lại sau 7 phút');
  await shows({name: 'get', hash, server: {fetch: async () => Response.json({reason: 'off'}, {status: 403})}}, 'Máy chủ này chưa bật link');
  let isDown = true;
  const page = await shows({name: 'get', hash, server: {fetch: (...asked) => (isDown ? Promise.reject(new TypeError('Failed')) : server.fetch(...asked))}}, 'Máy chủ không trả lời');
  isDown = false;
  page.click('message-retry');
  await page.shows('offer', 'báo cáo.pdf');
});

test('without the setting both pages say so and run nothing', () => {
  for (const name of ['get', 'give']) {
    const document = readPage(path.join(resources, `templates/${name}.html`), []);
    const [card] = document.querySelectorAll('.card').filter(one => one.isShown);
    assert.match(card.textContent, /Links are switched off here/);
  }
});

test('what cannot work is said before the button', async () => {
  const {server, hash} = await linkTo(single, {...oneFile, bytes: 5});
  server.links.values().next().value.plainBytes = 1100 * MiB; // The server knows better than the note.
  const large = open('get', server, hash);
  await large.shows('offer', 'Chrome hoặc Edge');
  assert.equal(large.byId('offer-download').hidden, true);

  const used = await linkTo(single, oneFile);
  used.server.usedUp = 'month';
  const page = open('get', used.server, used.hash);
  await page.shows('offer', 'Hãy thử lại tháng sau');
  assert.equal(page.byId('offer-download').hidden, true);
});

test('with a picker the file goes to the disk, and closing the picker costs nothing', async () => {
  const {server, hash} = await linkTo(single, oneFile);
  const written = [];
  let isClosed = true;
  const showSaveFilePicker = async () => {
    if (isClosed) throw Object.assign(new Error('closed'), {name: 'AbortError'});
    return {remove: async () => { written.length = 0; }, createWritable: async () => ({write: async blob => { written.push(blob.size); }, close: async () => {}, abort: async () => {}})};
  };
  const page = open('get', server, hash, {pickers: {showSaveFilePicker}});
  await page.shows('offer', 'Bạn chọn chỗ lưu');
  page.click('offer-download');
  await until(() => !page.byId('offer-download').disabled, 'the button');
  assert.deepEqual([page.shown, server.taken], ['offer', 0]);
  isClosed = false;
  page.click('offer-download');
  await page.shows('done', 'Đã lưu vào chỗ bạn chọn');
  assert.equal(written.reduce((sum, size) => sum + size, 0), MiB + 5);
  assert.equal(page.downloads.length, 0);
});

test('a download that broke off waits, stops after a while, and goes on with the button', async () => {
  const {server, hash} = await linkTo(folder);
  const page = open('get', server, hash);
  page.quick = true;
  await page.shows('offer');
  let isDown = true;
  server.fault = (method, address, number) => (number > 3 && isDown ? {status: 429, reason: 'usedUp', until: 'day'} : null);
  page.click('offer-download');
  await page.shows('moving', 'Hãy thử lại ngày mai');
  assert.equal(page.byId('moving-go-on').hidden, false);
  assert.equal(page.window.fire('beforeunload').defaultPrevented, true, 'leaving asks first');
  isDown = false;
  page.click('moving-go-on');
  await page.shows('done');
  assert.equal(server.taken, 1);
  assert.equal(page.window.fire('beforeunload').defaultPrevented, false);

  const other = await linkTo(folder);
  const waiting = open('get', other.server, other.hash);
  await waiting.shows('offer');
  other.server.fault = (method, address, number) => (number > 3 ? 'before' : null);
  waiting.click('offer-download');
  await waiting.shows('moving', 'Đang chờ mạng, sẽ tự tải tiếp');
  waiting.click('moving-stop');
  other.server.fault = () => null;
  await waiting.shows('offer', 'Bạn đã dừng');
  waiting.click('offer-download');
  await waiting.shows('done');
  assert.equal(other.server.taken, 1, 'beginning again costs no other download');
});

test('a link that ends before the button or in the middle, and files that are damaged', async () => {
  const {server, hash} = await linkTo(folder);
  const page = open('get', server, hash);
  await page.shows('offer');
  server.fault = (method, address, number) => { if (number === 4) server.links.clear(); return null; };
  page.click('offer-download');
  await page.shows('message', 'Link đã dừng trước khi tải xong');

  const gone = await linkTo(folder);
  const late = open('get', gone.server, gone.hash);
  await late.shows('offer');
  gone.server.links.clear();
  late.click('offer-download');
  await late.shows('message', 'hết lượt tải'); // Nothing had begun.

  const damaged = await linkTo(folder);
  damaged.server.damage = () => true;
  const other = open('get', damaged.server, damaged.hash);
  await other.shows('offer');
  other.click('offer-download');
  await other.shows('offer', 'Tệp bị hỏng trên đường');
  assert.equal(other.downloads.length, 0);
});

/* ---- Sending ---- */

const file = (name, content, more = {}) => Object.assign(new File([content], name), more);

test('files go to the owner of the link with the name of who sends them', async () => {
  const server = new HeldServer();
  const inbox = server.addInbox({bytesLeft: 100 * MiB});
  const page = open('give', server, inbox.hash);
  await page.shows('form', 'Gửi được tối đa 100 MB. Link còn dùng được 24 giờ.');
  assert.equal(page.byId('give-send').disabled, true);
  page.byId('give-name').value = 'Chị Hoa';
  const [one, two] = [Buffer.from(random(3 * MiB)), Buffer.from('hai')];
  page.choose(file('một.bin', one), file('hai.txt', two));
  await page.shows('form', 'một.bin và 1 tệp khác');
  assert.equal(page.text('chosen-size'), '2 tệp, 3 MB');
  page.byId('give-form').fire('submit');
  await page.shows('done', 'Người kia bấm Nhận');
  const [parcel] = server.parcels.values();
  const note = openInboxNote(inbox, parcel.id, parcel.note);
  assert.deepEqual([note.name, note.count, note.folders, note.from], ['một.bin', 2, 0, 'Chị Hoa']);
  const got = openRecords(note, parcel.records);
  assert.deepEqual(got.map(([name]) => name), ['một.bin', 'hai.txt']);
  assert.ok(got[0][1].equals(one) && got[1][1].equals(two));
  page.click('done-again');
  await page.shows('form');
  assert.equal(page.byId('give-chosen').hidden, true);
});

test('a folder goes with its paths, without what computers put there', async () => {
  const server = new HeldServer();
  const inbox = server.addInbox();
  const page = open('give', server, inbox.hash);
  await page.shows('form');
  page.chooseFolder(file('a.jpg', 'a', {webkitRelativePath: 'Ảnh Đà Lạt/Ngày 1/a.jpg'}), file('.DS_Store', 'x', {webkitRelativePath: 'Ảnh Đà Lạt/.DS_Store'}));
  await page.shows('form', 'Ảnh Đà Lạt');
  assert.equal(page.text('chosen-size'), '1 tệp, 1 B');
  page.byId('give-form').fire('submit');
  await page.shows('done');
  const [parcel] = server.parcels.values();
  assert.deepEqual(openRecords(openInboxNote(inbox, parcel.id, parcel.note), parcel.records).map(([name]) => name), ['Ảnh Đà Lạt/Ngày 1/a.jpg']);
  page.click('done-again');
  await page.shows('form');
  page.chooseFolder();
  await page.shows('form', 'Thư mục này không có tệp nào');
});

test('what is too much is said before it is sent', async () => {
  const server = new HeldServer();
  const page = open('give', server, server.addInbox({bytesLeft: MiB}).hash);
  await page.shows('form');
  page.choose(file('to.bin', random(MiB)));
  await page.shows('form', 'mà link chỉ còn gửi được 1 MB');
  assert.equal(page.byId('give-send').disabled, true);
  page.byId('give-form').fire('submit');
  page.click('give-clear');
  page.choose(file('nhỏ.bin', 'x'));
  await page.shows('form', 'nhỏ.bin');
  assert.deepEqual([page.byId('give-notice').hidden, page.byId('give-send').disabled, server.parcels.size], [true, false, 0]);

  const used = new HeldServer();
  used.usedUp = 'day';
  const other = open('give', used, used.addInbox().hash);
  await other.shows('form', 'Hãy thử lại ngày mai');
  assert.equal(other.byId('give-pick').disabled, true);
});

test('every refusal has a sentence, and nothing chosen is lost', async () => {
  for (const [reason, status, words] of [['full', 429, 'Link này đã hết chỗ'], ['tooMany', 429, 'nhờ họ nhận bớt'], ['serverFull', 507, 'Ổ đĩa của máy chủ gần đầy'],
    ['usedUp', 429, 'ngày mai'], ['wait', 429, 'sau 3 phút']]) {
    const server = new HeldServer();
    const page = open('give', server, server.addInbox().hash);
    await page.shows('form');
    page.choose(file('a.txt', 'a'));
    await page.shows('form', 'a.txt');
    server.fault = (method, address, number) => (number === 2 ? {status, reason, until: 'day', minutes: 3} : null);
    page.byId('give-form').fire('submit');
    await page.shows('moving', words);
    page.click('moving-go-on');
    await page.shows('done');
    assert.equal(server.parcels.size, 1, reason);
  }
});

test('stopping, a file that has changed, and a link that ends', async () => {
  const server = new HeldServer();
  const page = open('give', server, server.addInbox().hash);
  await page.shows('form');
  page.choose(file('a.bin', random(4 * MiB)));
  await page.shows('form', 'a.bin');
  server.fault = (method, address, number) => (number > 3 && method !== 'DELETE' ? 'before' : null);
  page.byId('give-form').fire('submit');
  await page.shows('moving', 'Đang chờ mạng');
  server.fault = () => null;
  page.click('moving-stop');
  await page.shows('form', 'Máy chủ không giữ lại gì');
  assert.equal(server.parcels.size, 0);
  assert.equal(page.byId('give-chosen').hidden, false, 'it can be sent again');

  const changed = file('a.bin', random(MiB));
  changed.slice = () => ({arrayBuffer: async () => { throw new Error('NotReadableError'); }});
  page.click('give-clear');
  page.choose(changed);
  await page.shows('form', 'a.bin');
  page.byId('give-form').fire('submit');
  await page.shows('form', 'Không đọc được tệp');
  assert.equal(server.parcels.size, 0);

  page.choose(file('b.bin', random(4 * MiB)));
  await page.shows('form', 'b.bin');
  const asked = server.asked.length;
  server.fault = (method, address, number) => { if (number === asked + 3) for (const all of [server.inboxes, server.parcels]) all.clear(); return null; };
  page.byId('give-form').fire('submit');
  await page.shows('message', 'Link này không nhận tệp nữa');
});

test('closing the page takes an unfinished upload back', async () => {
  const server = new HeldServer();
  const page = open('give', server, server.addInbox().hash);
  await page.shows('form');
  page.choose(file('a.bin', random(4 * MiB)));
  await page.shows('form', 'a.bin');
  server.fault = (method, address, number) => (number > 3 && method !== 'DELETE' ? 'before' : null);
  page.byId('give-form').fire('submit');
  await page.shows('moving', 'Đang chờ mạng');
  page.window.fire('pagehide');
  await until(() => server.parcels.size === 0, 'the server to forget it');
  assert.equal(server.requests.find(({method}) => method === 'DELETE').keepalive, true);
});

test('the language changes in the middle of everything', async () => {
  const {server, hash} = await linkTo(folder);
  const page = open('get', server, hash);
  await page.shows('offer', 'Ảnh Đà Lạt');
  page.document.querySelector('[data-language=en]').click();
  assert.match(page.words, /Somebody has files for you.*2 files, 2 MB.*From a device called/s);
  const other = open('give', new HeldServer(), '');
  await other.shows('message', 'chưa gửi được gì');
  other.document.querySelector('[data-language=en]').click();
  assert.match(other.words, /nothing can be sent/);
});
