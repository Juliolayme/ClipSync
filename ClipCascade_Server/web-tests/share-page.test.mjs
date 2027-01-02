// Run with: node --test ClipCascade_Server/web-tests/share-page.test.mjs
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {readPage, Target} from './small-dom.mjs';
import {oldShare, Person, settle, share, until, world} from './share-world.mjs';

const resources = path.join(path.dirname(fileURLToPath(import.meta.url)), '../ClipCascade_Backend/src/main/resources');
const scripts = [...readFileSync(path.join(resources, 'templates/share.html'), 'utf8').matchAll(/<script src="\/assets\/js\/([\w.-]+)"/g)].map(match => match[1]);
const MiB = 1024 * 1024;

/** One browser with the Share page open. The server and the network are those of share-world.mjs. */
function open(place, {hash = '', isSecure = true, webRtc = true, language = 'vi', detector = false, pickers = {}, more = {}, info = {}, kept = new Map()} = {}) {
  const document = readPage(path.join(resources, 'templates/share.html'), ['shareEnabled']);
  const window = new Target();
  const page = {document, window, errors: [], downloads: [], sockets: [], shared: [], opened: 0, kept};
  const location = {origin: 'https://clip.test', protocol: 'https:', host: 'clip.test', pathname: '/share', hash, reload() { page.reloads = (page.reloads ?? 0) + 1; }};
  const media = query => ({matches: false, addEventListener() {}, media: query});
  class Socket { constructor(url) { page.sockets.push(url); return place.server.connect(); } }
  class Peer { constructor(options) { page.peerOptions = options; return place.network.createPeer(); } }
  const navigator = {language, userAgent: 'Mozilla/5.0 (Windows NT 10.0) Chrome/130.0 Safari/537.36', share: async data => { page.shared.push(data.url); }, ...more.navigator};
  Object.assign(window, {
    location, isSecureContext: isSecure, crypto: isSecure ? webcrypto : {getRandomValues() {}}, matchMedia: media, scrollTo() {}, document, navigator,
    history: {replaceState: (_, __, address) => { location.hash = ''; page.address = address; }}, localStorage: {getItem: () => null, setItem() {}},
    sessionStorage: {getItem: key => page.kept.get(key) ?? null, setItem: (key, value) => { page.kept.set(key, value); }}, ...pickers,
  });
  if (webRtc) window.RTCPeerConnection = Peer;
  if (detector) {
    window.BarcodeDetector = class { static async getSupportedFormats() { return ['qr_code']; } async detect() { return page.camera?.code ? [{rawValue: page.camera.code}] : []; } };
    navigator.mediaDevices = {getUserMedia: async () => {
      if (page.noCamera) throw new Error('denied');
      page.camera = {on: true, code: null};
      const {camera} = page;
      return {getTracks: () => [{stop() { camera.on = false; }}]};
    }};
  }
  const URL_ = class extends URL { static createObjectURL(blob) { page.downloads.push(blob); return 'blob:x'; } static revokeObjectURL() {} };
  const globals = {
    window, document, navigator, WebSocket: Socket, RTCPeerConnection: window.RTCPeerConnection, URL: URL_, CustomEvent: class { constructor(type) { this.type = type; } },
    fetch: async () => ({json: async () => ({version: 1, enabled: true, stunUrl: 'stun:stun.test', ...info})}), console: {warn: (...said) => page.errors.push(said.join(' '))},
    module: undefined, globalThis: window, setTimeout: (run, ms) => { const timer = setTimeout(run, ms); timer.unref(); return timer; },
  };
  for (const name of scripts) new Function(...Object.keys(globals), readFileSync(path.join(resources, 'static/assets/js', name), 'utf8'))(...Object.values(globals));
  document.fire('DOMContentLoaded');

  const byId = id => document.getElementById(id);
  // Not Object.assign, which would only copy what the getters say now.
  return Object.defineProperties(page, Object.getOwnPropertyDescriptors({
    byId, text: id => byId(id).textContent, click: id => byId(id).click(),
    get shown() { return document.querySelectorAll('[data-share-state]').filter(part => part.isShown).map(part => part.dataset.shareState).join(); },
    shows: (part, what = '') => until(() => page.shown === part && (!what || document.body.textContent.includes(what)), `${part} ${what}, not ${page.shown} ${page.errors}`),
    get digits() { return page.byId('share-digits').isShown ? page.text('share-digits') : null; },
    enter(code) { byId('tab-enter').click(); byId('share-code').value = code; byId('panel-enter').querySelector('[type=submit]').click(); },
    write(text) { byId('share-text').value = text; byId('share-text-form').fire('submit'); },
    choose(...files) { const input = byId('share-files'); input.files = files; input.fire('change'); },
    get items() { return byId('share-log').children; },
    get newest() { return page.items[0]; },
    press: action => page.newest.querySelector(`[data-action=${action}]`).click(),
    status: value => until(() => page.newest?.dataset.status === value, `${value}, not ${page.newest?.dataset.status}`),
    close() { window.fire('pagehide'); },
  }));
}
async function withCode(page) { await page.shows('start'); await until(() => page.digits, 'the digits'); return page.digits; }
async function pair(place, one = {}, other = {}) {
  const lan = open(place, one);
  const minh = open(place, other);
  const code = await withCode(lan);
  await withCode(minh);
  minh.enter(code);
  await lan.shows('number');
  await minh.shows('number');
  assert.equal(lan.text('share-number'), minh.text('share-number'));
  lan.click('number-yes');
  minh.click('guest-yes');
  await lan.shows('ready');
  await minh.shows('ready');
  return {lan, minh};
}

test('the page starts with a code, and two of them pair with the digits', async () => {
  const place = world();
  const {lan, minh} = await pair(place);
  assert.deepEqual(lan.sockets, ['wss://clip.test/sharing']);
  assert.deepEqual(lan.peerOptions, {iceServers: [{urls: 'stun:stun.test'}]});
  assert.equal(lan.text('other-name'), 'Chrome, Windows');
  assert.match(minh.text('other-way'), /Đang nối thẳng/);
  assert.deepEqual([...lan.errors, ...minh.errors], []);

  lan.write('Chào <b>bạn</b>');
  await until(() => minh.items.length === 1, 'the text');
  assert.equal(minh.newest.querySelector('pre').textContent, 'Chào <b>bạn</b>');
  await until(() => lan.newest.querySelector('[data-state=seen]'), 'the answer');
  assert.equal(lan.byId('share-text').value, '');
  minh.write('https://người.example/đường');
  await until(() => lan.items.length === 2, 'the link');
  assert.match(lan.newest.querySelector('a').getAttribute('href'), /^https:\/\/xn--/);
  assert.match(lan.newest.querySelector('a').textContent, /^Mở xn--/, 'a look-alike name shows its true form');
});

test('while asked the focus is on the heading, and nobody can press what is not theirs', async () => {
  const place = world();
  const lan = open(place);
  const minh = open(place);
  const code = await withCode(lan);
  await withCode(minh);
  minh.enter(code);
  await lan.shows('number', 'Chrome, Windows muốn kết nối');
  await minh.shows('number');
  assert.equal(lan.document.activeElement.id, 'number-heading');
  assert.equal(minh.byId('number-host').isShown, false);
  assert.equal(lan.byId('number-cancel').isShown, false);
  assert.equal(lan.byId('number-guest').isShown, false);
  assert.equal(minh.text('number-heading'), 'Máy kia có hiện số này không?');
  assert.deepEqual([minh.document.activeElement.id, minh.byId('number-cancel').isShown], ['number-heading', false]);
  lan.click('number-no');
  await minh.shows('ended', 'Người kia không đồng ý');
  assert.notEqual(await withCode(lan), code);
  assert.equal(lan.byId('share-notice').hidden, true);
  minh.click('end-again');
  await withCode(minh);
  assert.equal(minh.byId('panel-mine').isShown, true);
});

test('a link pairs at once and is taken out of the address', async () => {
  const place = world();
  const lan = open(place);
  await withCode(lan);
  lan.click('share-link');
  await until(() => lan.shared.length, 'the link');
  const minh = open(place, {hash: new URL(lan.shared[0]).hash});
  assert.equal(share.readLink(lan.shared[0]).server, 'https://clip.test');
  await lan.shows('number');
  await minh.shows('number', 'nhờ người kia bấm Đồng ý');
  assert.equal(minh.byId('number-guest').isShown, false, 'whoever scanned is not asked');
  assert.deepEqual([minh.window.location.hash, minh.address], ['', '/share']);
  minh.click('number-cancel');
  await withCode(minh);
  await until(() => lan.text('share-notice').includes('Vừa có máy kết nối rồi dừng'), 'the notice');
  await withCode(lan);

  const broken = open(place, {hash: '#1,abc'});
  await withCode(broken);
  assert.match(broken.text('share-notice'), /Link này không đầy đủ/);
});

test('every way to fail before someone is reached leaves the person where they can try again', async () => {
  const place = world();
  const minh = open(place);
  await withCode(minh);
  minh.enter('12');
  assert.equal(minh.text('share-code-error'), 'Gõ đủ 6 số.');
  minh.enter('999 999');
  await until(() => minh.text('share-notice').includes('Không có máy nào dùng mã này'), 'the sentence');
  assert.equal(minh.byId('panel-enter').isShown, true);
  place.server.sendsTooMany = 3;
  minh.enter('999999');
  await until(() => minh.text('share-notice').includes('sau 3 phút'), 'the other sentence');
  for (const [reason, said, scan] of [['joins', 'kết nối quá nhiều lần', false], ['paused', 'dò mã', true], ['traffic', 'vừa dùng Chia sẻ quá nhiều. Hãy thử lại sau 3 phút', false], ['wrong', 'thử sai', true]]) {
    place.server.reason = reason;
    minh.enter('999999');
    await until(() => minh.text('share-notice').includes(said), said);
    // Never advice that would be refused as well.
    assert.equal(minh.text('share-notice').includes('quét mã'), scan, reason);
  }
  minh.document.getElementById('tab-mine').click();
  await withCode(minh);
  place.server.sockets.at(-1).tell({type: 'EXPIRED'});
  await until(() => minh.text('mine-text').includes('hết hạn'), 'the end of the code');
  minh.click('mine-again');
  await withCode(minh);
  for (const [code, said] of [[1013, 'đang bận'], [1008, 'quá nhiều máy'], [1006, 'không trả lời']]) {
    const page = open({...place, server: {connect: () => { const socket = {send() {}, close() {}}; queueMicrotask(() => socket.onclose({code})); return socket; }}});
    await until(() => page.text('mine-text').includes(said), said);
    assert.equal(page.byId('mine-again').isShown, true);
  }
});

test('typed digits: both answer, and a no of the guest is the end for it', async () => {
  const place = world();
  const [lan, minh] = [open(place), open(place)];
  const code = await withCode(lan);
  await withCode(minh);
  minh.enter(code);
  await lan.shows('number');
  await minh.shows('number');
  lan.byId('number-yes').focus();
  lan.click('number-yes');
  assert.equal(lan.text('number-heading'), 'Đang đợi người kia');
  assert.deepEqual([lan.byId('number-host').isShown, lan.byId('number-cancel').isShown, lan.document.activeElement.id], [false, true, 'number-heading']);
  await settle();
  assert.deepEqual([lan.shown, minh.shown, place.network.peers.length], ['number', 'number', 0]);
  minh.click('guest-no');
  await minh.shows('ended', 'Kết nối này không an toàn');
  assert.notEqual(await withCode(lan), code);

  minh.click('end-again');
  await withCode(minh);
  minh.enter(await withCode(lan));
  await minh.shows('number');
  await lan.shows('number');
  minh.click('guest-yes');
  assert.equal(minh.text('number-heading'), 'Đang đợi người kia bấm Đồng ý');
  assert.equal(minh.byId('number-cancel').isShown, true);
  lan.click('number-yes');
  await minh.shows('ready');
  await lan.shows('ready');
});

test('three devices that begin and stop end it, and only a tap brings a new code', async () => {
  const place = world();
  const lan = open(place);
  for (const said of ['Vừa có máy kết nối rồi dừng', 'Đã 2 lần kết nối', null]) {
    const minh = open(place);
    const code = await withCode(lan);
    await withCode(minh);
    minh.enter(code);
    await lan.shows('number');
    minh.close();
    if (said) await until(() => lan.shown === 'start' && lan.text('share-notice').includes(said), said);
  }
  await lan.shows('ended', 'Có máy thử kết nối nhiều lần rồi dừng');
  assert.equal(lan.text('end-again'), 'Tạo mã mới');
  const before = lan.sockets.length;
  await settle();
  assert.equal(lan.sockets.length, before);
  lan.click('end-again');
  await withCode(lan);
  assert.equal(lan.byId('share-notice').hidden, true);
});

test('what was counted stays when the page is loaded again, and in this tab only', async () => {
  const place = world();
  const lan = open(place);
  for (let i = 0; i < 2; i++) {
    const code = await withCode(lan);
    const minh = open(place);
    await withCode(minh);
    minh.enter(code);
    await lan.shows('number');
    minh.close();
    await until(() => lan.shown === 'start' && lan.digits && lan.digits !== code, 'a new code');
  }
  lan.close();
  const again = open(place, {kept: lan.kept});
  const other = open(place);
  await withCode(other);
  const code = await withCode(again);
  const minh = open(place);
  await withCode(minh);
  minh.enter(code);
  await again.shows('number');
  minh.close();
  await again.shows('ended', 'Có máy thử kết nối nhiều lần rồi dừng');
  // Not by loading it once more either.
  again.close();
  const third = open(place, {kept: lan.kept});
  await third.shows('ended', 'Có máy thử kết nối nhiều lần rồi dừng');
  third.click('end-again');
  await withCode(third);
  // A browser that keeps nothing still counts while the page is open.
  const strict = open(place, {pickers: {sessionStorage: {getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); }}}});
  await withCode(strict);
});

test('while the number is compared a broken line only shows a sentence, on both sides', async () => {
  const place = world();
  const [lan, minh] = [open(place), open(place)];
  const code = await withCode(lan);
  await withCode(minh);
  minh.enter(code);
  await lan.shows('number');
  await minh.shows('number');
  const number = lan.text('share-number');
  assert.equal(lan.byId('number-line').isShown, false);
  minh.document.hidden = true;
  minh.document.fire('visibilitychange');
  place.server.closed(place.server.sockets.at(-1), 1006);
  await until(() => minh.byId('number-line').isShown, 'the sentence for the one without a line');
  assert.match(minh.text('number-line'), /Đang nối lại… Số vẫn giữ nguyên/);
  await until(() => lan.byId('number-line').isShown, 'the sentence for the other one');
  assert.match(lan.text('number-line'), /Máy kia tạm mất kết nối.*2 phút/);
  minh.document.hidden = false;
  minh.document.fire('visibilitychange');
  await until(() => !lan.byId('number-line').isShown && !minh.byId('number-line').isShown, 'both to go on');
  assert.deepEqual([lan.text('share-number'), minh.text('share-number')], [number, number]);
  lan.click('number-yes');
  minh.click('guest-yes');
  await lan.shows('ready');
  await minh.shows('ready');
});

test('when no line opens the page says the reason the server gives', async () => {
  for (const [refuses, said] of [['full', 'đang bận'], ['crowded', 'quá nhiều máy'], ['often', 'quá nhiều lần. Hãy thử lại sau 2 phút'], ['traffic', 'vừa dùng Chia sẻ quá nhiều'], [undefined, 'không trả lời']]) {
    const page = open({...world(), server: {connect: () => { const socket = {send() {}, close() {}}; queueMicrotask(() => socket.onclose({code: 1006})); return socket; }}}, {info: {refuses, minutes: 2}});
    await until(() => page.text('mine-text').includes(said), said);
  }
});

test('a page that was hidden goes on with the same code, and a guest waits for it', async () => {
  const place = world();
  const lan = open(place);
  const code = await withCode(lan);
  lan.click('share-link');
  await until(() => lan.shared.length, 'the link');
  lan.document.hidden = true;
  lan.document.fire('visibilitychange');
  place.server.closed(place.server.sockets[0], 1006);
  await until(() => lan.text('share-until').includes('Đang nối lại'), 'the hint');
  const minh = open(place, {hash: new URL(lan.shared[0]).hash});
  await minh.shows('wait', 'Máy kia đang không mở trang Chia sẻ');
  assert.match(minh.text('share-spoken'), /tối đa 1 phút/);
  assert.equal(lan.digits, code);
  lan.document.hidden = false;
  lan.document.fire('visibilitychange');
  await lan.shows('number');
  await minh.shows('number');
  assert.equal(lan.text('share-number'), minh.text('share-number'));

  const other = open(place);
  await withCode(other);
  other.click('share-link');
  await until(() => other.shared.length, 'the link');
  place.server.closed(place.server.sockets.at(-1), 1006);
  await until(() => other.text('share-until').includes('Đang nối lại'), 'the hint');
  const hoa = open(place, {hash: new URL(other.shared[0]).hash});
  await hoa.shows('wait', 'Máy kia đang không mở trang Chia sẻ');
  place.server.waitedLongEnough();
  await until(() => hoa.text('share-notice').includes('vẫn chưa quay lại'), 'the sentence');
});

test('when the day or the month is used up the page says which', async () => {
  for (const [usedUp, said] of [['day', 'hôm nay đã dùng hết'], ['month', 'lượng dữ liệu của tháng này']]) {
    const place = world({relayLimit: 0, usedUp});
    const [lan, minh] = [open(place, {webRtc: false}), open(place)];
    minh.enter(await withCode(lan));
    await lan.shows('number');
    await minh.shows('number');
    lan.click('number-yes');
    minh.click('guest-yes');
    await lan.shows('ended', said);
    await minh.shows('ended', said);
  }
});

test('"saved" is only said when the other device is sure of it', async () => {
  const disk = {createWritable: async () => ({write: async () => {}, close: async () => {}})};
  for (const [pickers, said] of [[{}, /^.*Máy kia đã nhận đủ/], [{showSaveFilePicker: async () => disk}, /Đã đến và lưu trên máy kia/]]) {
    const {lan, minh} = await pair(world(), {}, {pickers});
    lan.choose(new File(['x'], 'a.txt'));
    await minh.status('offered');
    minh.press('accept');
    await lan.status('done');
    assert.match(lan.newest.textContent, said);
  }
});

/* ---- The browser's own window for choosing a place (trial 3.12.0: a click by a program waited there, and the page said nothing) ---- */

const offer = async (lan, minh, name = 'a.txt') => {
  await until(() => !lan.byId('share-pick').disabled, 'the files before');
  lan.choose(new File(['hello'], name));
  await minh.status('offered');
};
const says = (page, what) => until(() => page.newest.textContent.includes(what), `${what}, not ${page.newest.textContent}`);

test('while the browser asks for a place the page says so, and a download works all the same', async () => {
  let choose;
  let removed = 0;
  const {lan, minh} = await pair(world(), {}, {pickers: {showSaveFilePicker: () => new Promise(resolve => { choose = resolve; })}});
  await offer(lan, minh);
  assert.equal(minh.newest.querySelector('[data-action=download]'), null, 'one way is enough while nothing is wrong');
  minh.press('accept');
  await says(minh, 'cửa sổ hỏi chỗ lưu');
  assert.equal(minh.newest.querySelector('[data-action=accept]').disabled, true);
  assert.match(lan.newest.textContent, /Đang đợi người kia/);
  minh.press('download');
  await minh.status('done');
  assert.equal(await minh.downloads[0].text(), 'hello');
  assert.doesNotMatch(minh.newest.textContent, /cửa sổ hỏi chỗ lưu/);
  // The window was still open, and now a place is chosen there after all: the empty file goes away again.
  choose({createWritable: async () => { throw new Error('must not be used'); }, remove: async () => { removed += 1; }});
  await until(() => removed === 1, 'the empty file to be removed');
  assert.equal(minh.newest.dataset.status, 'done');
  assert.equal(minh.downloads.length, 1);
});

test('when that window is closed the page says that nothing is saved, and offers both ways again', async () => {
  const {lan, minh} = await pair(world(), {}, {pickers: {showSaveFilePicker: async () => { throw Object.assign(new Error('x'), {name: 'AbortError'}); }}});
  await offer(lan, minh);
  minh.press('accept');
  await says(minh, 'chưa có gì được lưu. Bấm Nhận');
  assert.equal(minh.newest.dataset.status, 'offered');
  assert.equal(minh.newest.querySelector('[data-action=accept]').disabled, false);
  minh.press('accept');
  await says(minh, 'chưa có gì được lưu. Bấm Nhận');
  minh.press('download');
  await minh.status('done');
  assert.equal(await minh.downloads[0].text(), 'hello');
  // From now on it is there from the start.
  await offer(lan, minh, 'b.txt');
  minh.press('download');
  await minh.status('done');
  assert.equal(minh.downloads.length, 2);
});

test('a place where nothing can be written: the page says so, and the next time a download is offered too', async () => {
  const {lan, minh} = await pair(world(), {}, {pickers: {showSaveFilePicker: async () => ({createWritable: async () => { throw new Error('denied'); }})}});
  await offer(lan, minh);
  minh.press('accept');
  await minh.status('failed');
  assert.match(minh.newest.textContent, /Không lưu được vào chỗ bạn chọn.*Lưu vào mục tải xuống/);
  await offer(lan, minh);
  minh.press('download');
  await minh.status('done');
});

test('a window that does not open for something too large for a download is said, and nothing is refused', async () => {
  const {lan, minh} = await pair(world(), {}, {pickers: {showSaveFilePicker: async () => { throw Object.assign(new Error('x'), {name: 'SecurityError'}); }}});
  const large = new File(['x'], 'phim.mkv');
  Object.defineProperty(large, 'size', {value: 2000 * MiB});
  lan.choose(large);
  await minh.status('offered');
  minh.press('accept');
  await says(minh, 'không mở được cửa sổ chọn chỗ lưu');
  assert.equal(minh.newest.querySelector('[data-action=download]'), null);
  assert.equal(minh.newest.dataset.status, 'offered');
});

test('without https the page says so and does nothing', async () => {
  const page = open(world(), {isSecure: false, language: 'en'});
  await page.shows('insecure', 'Open this page with https');
  assert.equal(page.sockets.length, 0);
});

test('files: accept, decline, stop, and only one blue button at a time', async () => {
  const {lan, minh} = await pair(world());
  const file = (name, size) => new File([new Uint8Array(size).fill(7)], name);
  lan.choose(file('a.bin', 3 * MiB));
  await minh.status('offered');
  assert.equal(minh.newest.wasBroughtIntoView, true, 'the question is on the screen');
  assert.match(minh.text('share-spoken'), /Chrome, Windows muốn gửi cho bạn a\.bin/);
  const blue = () => minh.document.querySelectorAll('.btn-primary').filter(button => button.isShown).length;
  assert.equal(blue(), 1);
  assert.equal(lan.byId('share-pick').disabled, true);
  minh.press('decline');
  await lan.status('declined');
  assert.equal(lan.byId('share-pick').disabled, false);
  assert.equal(blue(), 1);

  lan.choose(file('a.bin', 3 * MiB), file('rỗng.txt', 0));
  await minh.status('offered');
  minh.press('accept');
  await minh.status('done');
  await lan.status('done');
  assert.deepEqual(minh.downloads.map(({size, type}) => [size, type]), [[3 * MiB, 'application/octet-stream'], [0, 'application/octet-stream']]);
  assert.match(minh.newest.textContent, /mục tải xuống/);
  assert.equal(minh.newest.querySelectorAll('.share-buttons button').length, 2);

  lan.choose(Object.assign(file('b.bin', 10), {slice: () => ({arrayBuffer: () => new Promise(() => {})})}));
  await minh.status('offered');
  minh.press('accept');
  await lan.status('moving');
  assert.equal(lan.window.fire('beforeunload').defaultPrevented, true);
  minh.press('stop');
  await lan.status('cancelled');
  assert.match(lan.newest.textContent, /Người kia đã dừng/);
  assert.match(minh.newest.textContent, /Bạn đã dừng/);
  assert.equal(lan.window.fire('beforeunload').defaultPrevented, false);

  lan.choose(Object.assign(file('c.bin', 10), {slice: () => { throw new Error('changed'); }}));
  await minh.status('offered');
  minh.press('accept');
  await lan.status('failed');
  assert.match(lan.newest.textContent, /Không đọc được tệp/);
  await minh.status('failed');
  assert.match(minh.newest.textContent, /Máy kia gặp lỗi/);
});

test('while there is no network both sides say that it goes on by itself, and it does', async () => {
  const place = world();
  const {lan, minh} = await pair(place, {webRtc: false});
  let go;
  const slow = new File([new Uint8Array(3 * MiB)], 'a.bin');
  const {slice} = slow;
  Object.defineProperty(slow, 'slice', {value(from, to) { return from === 0 || go === true ? slice.call(slow, from, to) : {arrayBuffer: () => new Promise(resolve => { go = () => { go = true; resolve(slice.call(slow, from, to).arrayBuffer()); }; })}; }});
  lan.choose(slow);
  await minh.status('offered');
  minh.press('accept');
  await until(() => go, 'the second piece');
  // Neither of them can reach the server for now.
  const {connect} = place.server;
  place.server.connect = () => { throw new Error('no network'); };
  for (const socket of place.server.sockets) place.server.closed(socket, 1006);
  for (const page of [lan, minh]) {
    await until(() => page.text('other-way') === 'Đang chờ mạng, sẽ tự gửi tiếp.', 'the sentence');
    assert.match(page.newest.textContent, /Đang chờ mạng, sẽ tự gửi tiếp/);
    assert.equal(page.text('share-spoken'), 'Đang chờ mạng, sẽ tự gửi tiếp.');
    assert.ok(page.newest.querySelector('[data-action=stop]') && page.byId('share-leave').isShown);
    assert.deepEqual([page.byId('share-pick').disabled, page.byId('share-pick-folder').disabled], Array(2).fill(page === lan), 'only one at a time');
    assert.equal(page.shown, 'ready');
  }
  minh.write('viết lúc mất mạng');
  place.server.connect = connect;
  for (const page of [lan, minh]) page.window.fire('online');
  await until(() => /đi qua máy chủ/.test(lan.text('other-way')) && /đi qua máy chủ/.test(minh.text('other-way')), 'the way');
  assert.equal(minh.text('share-spoken'), 'Đã nối lại.');
  go();
  await until(() => minh.downloads.length === 1, 'the file');
  assert.equal(minh.downloads[0].size, 3 * MiB);
  await until(() => lan.items.some(item => item.querySelector('pre')?.textContent === 'viết lúc mất mạng'), 'the text');
});

const inFolder = (path, content = path) => Object.defineProperty(new File([content], path.split('/').pop()), 'webkitRelativePath', {value: path});
test('a folder is chosen, offered with its name and size, and arrives as one zip file', async () => {
  const {lan, minh} = await pair(world());
  const input = lan.byId('share-folder');
  input.files = [inFolder('Ảnh Đà Lạt/a.jpg'), inFolder('Ảnh Đà Lạt/.DS_Store'), inFolder('Ảnh Đà Lạt/Ngày 1/b.jpg'), inFolder('Ảnh Đà Lạt/Ngày 1/Thumbs.db')];
  input.fire('change');
  await minh.status('offered');
  assert.match(minh.text('share-spoken'), /muốn gửi cho bạn Ảnh Đà Lạt/);
  assert.match(minh.newest.textContent, /Ảnh Đà Lạt.*Thư mục có 2 tệp, \d+ B.*tệp zip: Ảnh Đà Lạt\.zip/);
  minh.press('accept');
  await minh.status('done');
  await lan.status('done');
  assert.equal(minh.downloads.length, 1);
  const names = Buffer.from(await minh.downloads[0].arrayBuffer()).toString();
  assert.ok(names.includes('Ảnh Đà Lạt/Ngày 1/b.jpg') && !names.includes('DS_Store') && !names.includes('Thumbs'));
  assert.equal(minh.newest.querySelectorAll('.share-buttons button').length, 1);
  assert.match(lan.newest.textContent, /Máy kia đã nhận đủ/);

  input.files = [];
  input.fire('change');
  await until(() => lan.text('ready-notice').includes('không có tệp nào'), 'the sentence');
  input.files = Array.from({length: 5001}, (_, index) => inFolder(`x/${index}`, ''));
  input.fire('change');
  await until(() => lan.text('ready-notice').includes('tối đa 5000 tệp'), 'the limit');
  assert.equal(lan.byId('share-pick-folder').disabled, false);
});

/** What the browser gives for something that is dropped. content is a text, or a list for a folder, or null for a file that cannot be read. */
const entry = (name, content) => (Array.isArray(content) ? {name, isDirectory: true, createReader() {
  let left = content;
  return {readEntries(resolve) { const some = left.slice(0, 2); left = left.slice(2); queueMicrotask(() => resolve(some)); }};
}} : {name, isDirectory: false, file(resolve, reject) { queueMicrotask(() => (content === null ? reject(new Error('denied')) : resolve(new File([content], name)))); }});
const drop = (page, ...entries) => page.window.fire('drop', {dataTransfer: {types: ['Files'], items: entries.map(one => ({webkitGetAsEntry: () => one})), files: entries.map(({name}) => new File(['x'], name))}});

test('folders that are dropped are read to the bottom, with single files beside them', async () => {
  const {lan, minh} = await pair(world());
  drop(lan, entry('Tài liệu', [entry('1.txt', '1'), entry('trống', []), entry('sâu', [entry('hơn', [entry('2.txt', '22')]), entry('3.txt', '3'), entry('desktop.ini', 'x')]), entry('hỏng', null)]), entry('lẻ.txt', 'lẻ'));
  await minh.status('offered');
  assert.match(minh.newest.textContent, /Tài liệu.*Thư mục có 4 tệp/);
  assert.match(lan.text('ready-notice'), /Có 1 tệp không đọc được/);
  minh.press('accept');
  await minh.status('done');
  const names = Buffer.from(await minh.downloads[0].arrayBuffer()).toString();
  for (const path of ['Tài liệu/1.txt', 'Tài liệu/sâu/hơn/2.txt', 'Tài liệu/sâu/3.txt', 'lẻ.txt']) assert.ok(names.includes(path), path);
  await lan.status('done');
  drop(lan, entry('một.txt', '1'), entry('hai.txt', '2'));
  await minh.status('offered');
  assert.match(minh.newest.textContent, /2 tệp/);
  assert.doesNotMatch(minh.newest.textContent, /Thư mục/);
});

test('an older version on the other side is named when somebody wants to send a folder', async () => {
  const place = world();
  const lan = open(place);
  const code = await withCode(lan);
  const minh = new Person(place, 'guest', {core: oldShare, join: {code: code.replace(' ', '')}});
  await lan.shows('number');
  lan.click('number-yes');
  await minh.is('confirming');
  minh.session.approve();
  await lan.shows('ready');
  lan.click('share-pick-folder');
  assert.match(lan.text('ready-notice'), /guest device đang dùng bản cũ, chưa nhận được thư mục/);
  drop(lan, entry('x', [entry('1', '1')]));
  await settle();
  assert.equal(lan.items.length, 0);
  lan.choose(new File(['x'], 'a.txt'));
  await until(() => minh.transfers.size === 1, 'a single file');
});

test('more than the browser can keep is said before it starts', async () => {
  const {lan, minh} = await pair(world());
  lan.choose(Object.assign(new File([], 'phim.mkv'), {}, {slice() {}}));
  minh.newest?.remove();
  Object.defineProperty(File.prototype, 'size', {configurable: true, get() { return 2 * 1024 * MiB; }});
  try {
    await minh.status('offered');
    minh.press('decline');
    await lan.status('declined');
    lan.choose(new File([], 'phim.mkv'));
    await until(() => minh.newest.textContent.includes('tối đa 1 GB'), 'the sentence');
    assert.equal(minh.newest.querySelector('[data-action=accept]'), null);
  } finally {
    delete File.prototype.size;
  }
});

test('ending asks when something is on its way, and both sides see how it ended', async () => {
  const {lan, minh} = await pair(world());
  lan.choose(new File(['x'], 'a'));
  await minh.status('offered');
  minh.click('share-leave');
  const buttons = () => minh.document.querySelectorAll('dialog button');
  await until(() => buttons().length === 2, 'the question');
  buttons()[0].click();
  await settle();
  assert.equal(minh.shown, 'ready');
  minh.click('share-leave');
  await until(() => buttons().length === 2, 'the question again');
  buttons()[1].click();
  await minh.shows('ended', 'Bạn đã kết thúc');
  await lan.shows('ended', 'Máy kia đã rời đi');
  assert.match(lan.newest.textContent, /kết thúc trước khi gửi xong/);
  assert.ok(lan.byId('end-list').isShown);
  lan.click('end-again');
  await withCode(lan);
  assert.equal(lan.items.length, 0);
});

test('closing the page tells the other side and opens nothing new', async () => {
  for (const [stage, options] of [['start'], ['ready'], ['ready', {webRtc: false}]]) {
    const place = world();
    const page = stage === 'ready' ? (await pair(place, options)).lan : open(place);
    await until(() => page.shown === stage, stage);
    if (stage === 'start') await withCode(page);
    const before = page.sockets.length;
    page.close();
    assert.equal(place.server.rooms.size, 0, 'before anything that takes a moment');
    await settle();
    assert.equal(page.sockets.length, before, stage);
    assert.equal(place.server.rooms.size, 0);
  }
});

test('through the server the page says so, and how much still fits', async () => {
  const place = world({relayLimit: 5 * MiB});
  const {lan, minh} = await pair(place, {webRtc: false});
  assert.match(minh.text('other-way'), /đi qua máy chủ.*Còn gửi được khoảng 5,1 MB/);
  lan.choose(new File([new Uint8Array(6 * MiB)], 'to'));
  assert.match(lan.text('ready-notice'), /quá lớn để đi qua máy chủ/);
  assert.equal(lan.items.length, 0);
  lan.choose(new File([new Uint8Array(4 * MiB)], 'vừa'));
  assert.equal(lan.byId('ready-notice').hidden, true);
  await minh.status('offered');
  minh.press('accept');
  await lan.status('done');
  assert.match(lan.text('other-way'), /khoảng 1,\d MB/);

  const poor = world({relayLimit: 0});
  const one = open(poor, {webRtc: false});
  const other = open(poor);
  other.enter(await withCode(one));
  await one.shows('number');
  one.click('number-yes');
  await other.shows('number');
  other.click('guest-yes');
  await one.shows('ended', 'Hai mạng này không cho hai máy nối với nhau');
  await other.shows('ended', 'Hai mạng này không cho hai máy nối với nhau');
});

test('the scan tab is only there with a camera and a detector, and the camera goes off by itself', async () => {
  const place = world();
  const lan = open(place);
  await withCode(lan);
  assert.equal(lan.byId('tab-scan').hidden, true);
  lan.click('share-link');
  await until(() => lan.shared.length, 'the link');

  const minh = open(place, {detector: true});
  await withCode(minh);
  minh.click('tab-scan');
  await until(() => minh.text('scan-text').includes('Đưa camera vào mã'), 'the camera');
  minh.document.hidden = true;
  minh.document.fire('visibilitychange');
  assert.equal(minh.camera.on, false, 'off while the page is hidden');
  minh.document.hidden = false;
  minh.document.fire('visibilitychange');
  await until(() => minh.camera.on, 'the camera again');
  minh.camera.code = 'https://example.com';
  await until(() => minh.text('scan-text').includes('không phải mã'), 'the sentence');
  minh.camera.code = lan.shared[0].replace('clip.test', 'other.test');
  await until(() => minh.text('scan-text').includes('https://other.test'), 'the other sentence');
  minh.camera.code = lan.shared[0];
  await lan.shows('number');
  assert.equal(minh.camera.on, false);

  const denied = open(place, {detector: true});
  await withCode(denied);
  denied.noCamera = true;
  denied.click('tab-scan');
  await until(() => denied.text('scan-text').includes('Không mở được camera'), 'the sentence');
});

test('changing the language changes everything that is on the page', async () => {
  const {lan, minh} = await pair(world());
  lan.write('chào');
  lan.choose(new File(['x'], 'a.txt'));
  await minh.status('offered');
  for (const page of [lan, minh]) page.window.ClipCascadeI18n.setLanguage('en');
  assert.match(lan.text('other-way'), /Connected directly/);
  assert.match(lan.newest.textContent, /Waiting for the other person/);
  assert.match(minh.newest.textContent, /Do you want to receive this\?.*Decline.*Receive/);
  minh.close();
  await lan.shows('ended', 'The other device left');
  lan.window.ClipCascadeI18n.setLanguage('vi');
  assert.match(lan.text('end-heading'), /Máy kia đã rời đi/);
});

/* ---- iPhone and iPad ---- */
const iPad = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15';

test('an iPad gets several files with one press, and the screen stays on only while they move', async () => {
  const place = world();
  const handed = [];
  const locks = [];
  let refusal = null;
  const navigator = {userAgent: iPad, maxTouchPoints: 5, canShare: ({files}) => files.length > 0,
    async share({files}) { handed.push(files.map(({name}) => name).join()); if (refusal) throw Object.assign(new Error('no'), {name: refusal}); },
    wakeLock: {request: async type => { const lock = {type, released: false, async release() { this.released = true; }}; locks.push(lock); return lock; }}};
  const {lan, minh} = await pair(place, {}, {more: {navigator}});
  assert.equal(lan.text('other-name'), 'Safari, iPad');
  assert.deepEqual([minh.byId('tab-scan').hidden, minh.byId('apple-scan').hidden], [true, false]);
  assert.equal(locks.length, 0);
  const files = ['một.jpg', 'hai.jpg'].map(name => new File([new Uint8Array(3 * MiB)], name));
  lan.choose(...files);
  await minh.status('offered');
  assert.equal(locks.length, 0, 'not while the person thinks');
  minh.press('accept');
  await minh.status('done');
  await until(() => locks.length === 1 && locks[0].released, 'the screen to be let go');
  assert.deepEqual([minh.downloads.length, minh.newest.querySelector('[data-tone]').dataset.tone], [0, 'warn']);
  assert.match(minh.newest.textContent, /chưa lưu vào máy/);
  const buttons = () => minh.newest.querySelectorAll('.share-buttons button');
  assert.deepEqual(buttons().map(button => button.textContent), ['Chọn chỗ lưu…', 'Lưu một.jpg', 'Lưu hai.jpg']);
  buttons()[0].click();
  assert.deepEqual(handed, ['một.jpg,hai.jpg']);
  for (refusal of ['AbortError', 'InvalidStateError']) buttons()[0].click();
  await settle();
  assert.deepEqual([minh.errors, minh.document.querySelector('.toast')], [[], null], 'closed again, or pressed twice');
  refusal = 'NotAllowedError';
  buttons()[0].click();
  await until(() => minh.document.querySelector('.toast')?.textContent.includes('Hãy lưu từng tệp một'), 'the sentence');
  buttons()[2].click();
  assert.equal(minh.downloads.length, 1, 'one file as a download');

  lan.choose(files[0]);
  await minh.status('offered');
  minh.press('accept');
  await minh.status('done');
  assert.equal(minh.downloads.length, 2, 'a single file by itself');
  assert.match(minh.newest.textContent, /mục Tải về/);
});

test('pressing "Send a link" twice on an iPhone does not say that something failed', async () => {
  const place = world();
  let copied = 0;
  const lan = open(place, {more: {navigator: {userAgent: iPad, maxTouchPoints: 5, clipboard: {async writeText() { copied++; }},
    async share() { throw Object.assign(new Error('open already'), {name: 'InvalidStateError'}); }}}});
  await withCode(lan);
  lan.click('share-link');
  await settle();
  assert.deepEqual([copied, lan.document.querySelector('.toast')], [0, null]);
});
