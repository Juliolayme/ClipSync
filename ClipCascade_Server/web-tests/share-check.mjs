/*
 * The Share page in Chrome, part of browser-check.mjs: pairs two pages, sends texts and files both
 * ways, directly and through the server, and prints the facts about the layout that matter.
 */
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {closeSync, existsSync, mkdirSync, mkdtempSync, openSync, readdirSync, readFileSync, statSync, writeFileSync, writeSync} from 'node:fs';
import {networkInterfaces, tmpdir} from 'node:os';
import path from 'node:path';

const MiB = 1024 * 1024;
const shown = `[...document.querySelectorAll('[data-share-state]')].filter(part => part.offsetParent).map(part => part.dataset.shareState).join()`;
const shows = part => `${shown} === '${part}'`;
const waitsWithCode = `${shows('start')} && document.getElementById('share-digits').offsetParent && document.querySelector('#share-qr path')`;
const newest = kind => `document.querySelector('#share-log > li[data-kind=${kind}]')`;
const status = value => `${newest('files')}?.dataset.status === '${value}'`;

// Each of these is run in a page before its own scripts.
const noWebRtc = `delete window.RTCPeerConnection;`;
const noPickers = `delete window.showSaveFilePicker; delete window.showDirectoryPicker;`;
const catchShare = `navigator.share = async data => { window.sharedLink = data.url; };`;
/** Straight to a disk, although nobody can press the buttons of a file picker here. */
const diskPicker = `window.showSaveFilePicker = async ({suggestedName}) => (await navigator.storage.getDirectory()).getFileHandle(suggestedName, {create: true});`;
const rememberPeers = `window.peers = []; window.RTCPeerConnection = class extends RTCPeerConnection {
  constructor(...options) { if (window.noDirect) throw new Error('no direct way'); super(...options); window.peers.push(this); } };`;
/** Straight into a folder, as if it was chosen. */
const folderPicker = `window.showDirectoryPicker = async () => navigator.storage.getDirectory();`;
/** Files that are read from a slow disk, so that there is time to cut something: milliseconds for each MiB. */
const slowDisk = `{ const {arrayBuffer} = Blob.prototype;
  Blob.prototype.arrayBuffer = async function () { if (window.slowly) await new Promise(resolve => setTimeout(resolve, window.slowly)); return arrayBuffer.call(this); }; }`;
const cutEverything = `window.noNetwork = true; window.sockets.at(-1).close(); window.peers.at(-1).close();`;
const backAgain = `window.noNetwork = false; window.dispatchEvent(new Event('online'));`;
/** A page whose line to the server can be cut, and stays cut for a while. */
const rememberSockets = `window.sockets = []; window.WebSocket = class extends WebSocket {
  constructor(...options) { if (window.noNetwork) throw new Error('no network'); super(...options); window.sockets.push(this); } };`;
/** A camera that sees one code, for a browser that has none. */
const camera = `window.tracks = [];
  window.BarcodeDetector = class { static async getSupportedFormats() { return ['qr_code']; } async detect() { return window.seenCode ? [{rawValue: window.seenCode}] : []; } };
  Object.defineProperty(navigator, 'mediaDevices', {value: {async getUserMedia() {
    if (window.noCamera) throw new Error('denied');
    const canvas = document.createElement('canvas'); canvas.width = canvas.height = 64; setInterval(() => { const pen = canvas.getContext('2d'); pen.fillStyle = 'hsl(' + Date.now() % 360 + ' 50% 50%)'; pen.fillRect(0, 0, 64, 64); }, 50);
    const stream = canvas.captureStream(10); window.tracks.push(...stream.getTracks()); return stream; }}});`;

/** Overflow, the weakest contrast of any text, and the smallest thing to press in the middle part of the page. */
export const layoutFacts = `(() => {
  const parse = color => { const [r, g, b, a = 1] = color.match(/[\\d.]+/g).map(Number); return {r, g, b, a}; };
  const over = (top, below) => Object.fromEntries(['r', 'g', 'b'].map(part => [part, top[part] * top.a + below[part] * (1 - top.a)]));
  const light = ({r, g, b}) => [r, g, b].map(value => value / 255).map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)
    .reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
  // Tiles are see-through, so everything down to the first full colour counts. The last one is the wall without its spots.
  const behind = node => {
    const color = parse(getComputedStyle(node).backgroundColor);
    return color.a === 1 ? color : over(color, node.parentElement ? behind(node.parentElement) : {r: 255, g: 255, b: 255});
  };
  let contrast = {value: 99}, target = {value: 9999};
  for (const node of document.querySelectorAll('body *')) {
    if (!node.offsetParent || node.disabled || node.classList.contains('visually-hidden')) continue;
    const text = [...node.childNodes].filter(child => child.nodeType === 3).map(child => child.data.trim()).join('');
    if (text) {
      const [one, other] = [light(parse(getComputedStyle(node).color)), light(behind(node))];
      const value = (Math.max(one, other) + 0.05) / (Math.min(one, other) + 0.05);
      if (value < contrast.value) contrast = {value: Math.round(value * 100) / 100, what: text.slice(0, 40)};
    }
    if (node.closest('main') && node.matches('button, a, input, textarea')) {
      const value = Math.round(Math.min(node.offsetHeight, node.offsetWidth));
      if (value < target.value) target = {value, what: (node.textContent || node.id).trim().slice(0, 40)};
    }
  }
  return {overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth, contrast, target};
})()`;

/** The most memory any page process took while something ran. */
export async function watchMemory(call, sleep, run) {
  let peak = 0;
  let going = true;
  const watch = (async () => {
    while (going) {
      const {processInfo} = await call('SystemInfo.getProcessInfo');
      for (const {id, type} of processInfo) {
        try {
          if (type === 'renderer') peak = Math.max(peak, Number(/VmRSS:\s+(\d+)/.exec(readFileSync(`/proc/${id}/status`, 'utf8'))[1]) / 1024);
        } catch (error) { /* It has ended. */ }
      }
      await sleep(100);
    }
  })();
  const result = await run();
  going = false;
  await watch;
  return {result, peak: Math.round(peak)};
}

export function createShareCheck({Page, call, step, same, shoot, sleep, signIn, base, problems}) {
  const folder = mkdtempSync(path.join(tmpdir(), 'share-'));
  const phone = {language: 'vi', theme: 'light', width: 390};
  const facts = [];

  async function open(name, {before = '', account = null, look = phone, iPhone = false} = {}) {
    const page = await Page.open(name);
    if (iPhone) await page.beIPhone();
    page.folder = mkdtempSync(path.join(folder, `${name}-`));
    await call('Browser.setDownloadBehavior', {behavior: 'allow', downloadPath: page.folder, browserContextId: page.context});
    if (before) await page.call('Page.addScriptToEvaluateOnNewDocument', {source: before});
    if (account) {
      await signIn(page, ...account);
      await page.waitFor(`location.pathname === '/'`);
    } else await page.goto('/share');
    await page.look(look);
    return page;
  }
  async function withCode(page) {
    await page.goto('/share');
    await page.waitFor(waitsWithCode);
    return page.text('#share-digits');
  }
  async function typeCode(page, code) {
    await page.click('#tab-enter');
    await page.fill('share-code', code);
    await page.click('#panel-enter [type=submit]');
  }
  const linkOf = async page => { await page.click('#share-link'); await page.waitFor('window.sharedLink'); return page.evaluate('window.sharedLink'); };
  const openLink = (page, link) => page.goto(link.slice(base.length));

  /** Whoever typed the digits has to answer as well, whoever scanned is not asked. */
  async function compareAndAgree(host, guest, {isTyped = false} = {}) {
    for (const page of [host, guest]) await page.waitFor(shows('number'), 'the number');
    const number = await host.text('#share-number');
    same(/^\d{4}$/.test(number), true, `a number of four digits, not ${number}`);
    same(await guest.text('#share-number'), number, 'the number on the other side');
    same(await host.evaluate(`document.activeElement.id`), 'number-heading', 'what has the focus while asked');
    const guestSees = await guest.evaluate(`['number-host', 'number-guest', 'number-cancel'].filter(id => !document.getElementById(id).hidden).join()`);
    same(guestSees, isTyped ? 'number-guest' : 'number-cancel', 'what the guest can press');
    await host.click('#number-yes');
    if (!isTyped) return;
    same(await guest.evaluate(`document.activeElement.id`), 'number-heading', 'what has the focus while the guest is asked');
    await host.waitFor(`document.getElementById('number-heading').textContent === 'Đang đợi người kia'`);
    await sleep(500);
    same(await guest.evaluate(shown), 'number', 'the guest while it has not answered');
    await guest.click('#guest-yes');
  }
  async function bothReady(host, guest, way) {
    for (const page of [host, guest]) await page.waitFor(shows('ready'), 'the connection', 40000);
    const words = {direct: 'nối thẳng', relay: 'qua máy chủ'}[way];
    for (const page of [host, guest]) same((await page.text('#other-way')).includes(words), true, `the way ${way}: ${await page.text('#other-way')}`);
  }
  async function pairWithDigits(host, guest, way = 'direct') {
    const code = await withCode(host);
    await withCode(guest);
    await typeCode(guest, code);
    await compareAndAgree(host, guest, {isTyped: true});
    await bothReady(host, guest, way);
  }

  async function write(page, text) {
    await page.fill('share-text', text);
    await page.click('#share-text-send');
    await page.waitFor(`document.getElementById('share-text').value === '' && ${newest('text')}.querySelector('[data-state=seen]')`, 'the text to arrive');
  }
  /** With the mouse, as a person does. page.click() would also reach what nobody can press. */
  async function press(page, selector) {
    const [x, y] = await page.evaluate(`(() => { const node = document.querySelector(${JSON.stringify(selector)}); node.scrollIntoView({block: 'center'});
      const {left, top, width, height} = node.getBoundingClientRect(); const place = [left + width / 2, top + height / 2];
      if (node.disabled || !node.contains(document.elementFromPoint(...place))) throw new Error('Nobody can press ' + node.outerHTML); return place; })()`);
    for (const type of ['mousePressed', 'mouseReleased']) await page.call('Input.dispatchMouseEvent', {type, x, y, button: 'left', clickCount: 1});
  }
  const readText = page => page.evaluate(`${newest('text')}.querySelector('pre').textContent`);

  /** A file of its own with this many bytes. */
  function makeFile(name, size) {
    const file = path.join(folder, name);
    const piece = Buffer.alloc(MiB);
    const output = openSync(file, 'w');
    for (let written = 0; written < size; written += piece.length) {
      for (let index = 0; index < piece.length; index += 4096) piece.writeUInt32LE((written + index) >>> 0, index);
      writeSync(output, piece, 0, Math.min(piece.length, size - written));
    }
    closeSync(output);
    return file;
  }
  async function choose(page, ...files) {
    const {result} = await page.call('Runtime.evaluate', {expression: `document.getElementById('share-files')`});
    await page.call('DOM.setFileInputFiles', {objectId: result.objectId, files});
  }
  const hash = data => createHash('sha256').update(data).digest('hex');
  async function downloaded(page, name, size) {
    const file = path.join(page.folder, name);
    for (let i = 0; i < 300; i++) {
      if (existsSync(file) && statSync(file).size === size) return readFileSync(file);
      await sleep(100);
    }
    throw new Error(`${name} was not downloaded`);
  }
  /** The hash of the last download with such a name. The browser puts numbers behind those it has already. */
  async function newestDownload(page, name, size) {
    for (let i = 0; i < 300; i++) {
      const files = readdirSync(page.folder).filter(one => name.test(one)).map(one => path.join(page.folder, one)).sort((one, other) => statSync(other).mtimeMs - statSync(one).mtimeMs);
      if (files.length && statSync(files[0]).size === size && Date.now() - statSync(files[0]).mtimeMs > 300) return hash(readFileSync(files[0]));
      await sleep(100);
    }
    throw new Error(`Nothing like ${name} was downloaded: ${readdirSync(page.folder)}`);
  }
  async function sendFile(from, to, file, size, {ms = 15000} = {}) {
    await choose(from, file);
    await to.waitFor(status('offered'), 'the question');
    await to.click('#share-log [data-action=accept]');
    const began = Date.now();
    await from.waitFor(status('done'), `${path.basename(file)} to arrive`, ms);
    const seconds = (Date.now() - began) / 1000;
    await to.waitFor(status('done'), 'the end on the other side');
    return seconds;
  }
  async function look(page, label) {
    for (const theme of ['light', 'dark']) {
      await page.call('Emulation.setDeviceMetricsOverride', {width: 360, height: 740, deviceScaleFactor: 1, mobile: true});
      await page.evaluate(`document.documentElement.dataset.theme = '${theme}'`);
      await sleep(250);
      await page.still();
      const {overflow, contrast, target} = await page.evaluate(layoutFacts);
      facts.push(`${label}, ${theme}: overflow ${overflow}px, weakest contrast ${contrast.value} (${contrast.what}), smallest target ${target.value}px (${target.what})`);
      if (overflow > 0 || contrast.value < 4.5 || target.value < 44) problems.push(`Share page at 360 px, ${facts.at(-1)}`);
      await page.checkLayout(`share-${label}-360-${theme}`);
      await page.save(`share-${label}-360-${theme}`);
    }
  }

  return {
    async whenSwitchedOff() {
      await step('without the setting the Share page is not offered', async () => {
        const page = await Page.open('share-off');
        await page.goto('/login');
        same(await page.evaluate(`document.querySelector('a[href="/share"]')`), null, 'link on the sign-in page');
        await page.goto('/share');
        same(await page.evaluate(`document.querySelector('h1').dataset.i18n`), 'share.offHeading', 'what the page says');
        same(await page.evaluate(`['start-server.bat', 'CC_SHARE_ENABLED=true'].filter(needed => document.querySelector('main').textContent.includes(needed)).length`), 2, 'what to do');
        same(await page.evaluate(`document.scripts.length`), 3, 'scripts');
        await shoot(page, 'share-off', '/share');
      });
    },

    async run(account) {
      const lan = await open('lan', {before: `${catchShare}${noPickers}${rememberPeers}${rememberSockets}${slowDisk}`});
      const minh = await open('minh', {before: `${noPickers}${rememberPeers}${rememberSockets}`});

      await step('the Share page in both languages and themes, and links to it', async () => {
        await shoot(minh, 'share', '/share', {ready: waitsWithCode});
        await minh.goto('/login');
        same(await minh.evaluate(`document.querySelector('a[href="/share"]').offsetParent !== null`), true, 'link on the sign-in page');
        const first = await withCode(minh);
        same(/^\d{3} \d{3}$/.test(first), true, 'six digits');
        same(await minh.evaluate(`document.cookie + performance.getEntriesByType('resource').filter(({name}) => !name.startsWith(location.origin)).length`), '0', 'cookies and files from elsewhere');
        await look(minh, 'code');
        same(await minh.evaluate(`document.getElementById('tab-scan').hidden`), true, 'no scan tab without a detector');
        await minh.evaluate(`document.getElementById('tab-mine').focus()`);
        await minh.call('Input.dispatchKeyEvent', {type: 'keyDown', key: 'ArrowRight'});
        same(await minh.evaluate(`document.activeElement.id + document.getElementById('panel-enter').hidden`), 'tab-enterfalse', 'arrow keys');
        same(await minh.spokenName('#share-code'), '6 số trên máy kia', 'name of the box for digits');
        await minh.click('#panel-enter [type=submit]');
        same(await minh.text('#share-code-error'), 'Gõ đủ 6 số.', 'what an empty box says');
        await look(minh, 'enter');
      });

      await step('two pages pair with six digits and send texts both ways', async () => {
        const code = await withCode(lan);
        await withCode(minh);
        await typeCode(minh, '000 000' === code ? '000 001' : '000 000');
        await minh.waitFor(`document.getElementById('share-notice').textContent.includes('Không có máy nào dùng mã này')`, 'the sentence for a wrong code');
        await typeCode(minh, code);
        for (const page of [lan, minh]) await page.waitFor(shows('number'));
        same((await lan.text('#number-heading')).includes('Chrome, Linux'), true, 'who asks');
        await look(lan, 'asked');
        await look(minh, 'compare');
        await compareAndAgree(lan, minh, {isTyped: true});
        await bothReady(lan, minh, 'direct');
        const trap = '<img src=x onerror=console.error("XSS")> 👋🏽';
        await write(lan, trap);
        same(await readText(minh), trap, 'the text');
        same(await minh.evaluate(`document.querySelectorAll('main img').length + document.querySelectorAll('#share-log a').length`), 0, 'nothing made from it');
        await write(minh, 'https://example.com/a?b=1&c=2');
        same(await lan.evaluate(`(({href, target, rel, textContent}) => [href, target, rel, textContent].join('|'))(${newest('text')}.querySelector('a'))`),
          'https://example.com/a?b=1&c=2|_blank|noopener noreferrer|Mở example.com', 'the button for a link');
        same(await readText(lan), 'https://example.com/a?b=1&c=2', 'the address in full');
        await write(lan, 'javascript:alert(1)');
        same(await minh.evaluate(`document.querySelectorAll('#share-log a').length`), 0, 'only web addresses get a button');
      });

      await step('files arrive whole, both ways, and can be declined and stopped', async () => {
        const small = makeFile('báo cáo.bin', 3 * MiB + 5);
        await choose(lan, small);
        await minh.waitFor(status('offered'));
        await look(minh, 'offer');
        same(await minh.evaluate(`document.getElementById('share-spoken').textContent.includes('báo cáo.bin')`), true, 'told to screen readers');
        await minh.click('#share-log [data-action=decline]');
        await lan.waitFor(status('declined'));
        await sendFile(lan, minh, small, 3 * MiB + 5);
        same(hash(await downloaded(minh, 'báo cáo.bin', 3 * MiB + 5)), hash(readFileSync(small)), 'the content');
        same(await lan.evaluate(`${newest('files')}.textContent.includes('Máy kia đã nhận đủ')`), true, 'what is said about a download');
        const back = [makeFile('một.txt', 10), makeFile('hai.txt', 0)];
        await choose(minh, ...back);
        await lan.waitFor(status('offered'));
        await lan.click('#share-log [data-action=accept]');
        await minh.waitFor(status('done'));
        same(await lan.evaluate(`${newest('files')}.querySelectorAll('.share-buttons .btn').length`), 2, 'buttons to save again');
        await look(lan, 'ready');

        const large = makeFile('200.bin', 200 * MiB);
        await choose(lan, large);
        await minh.waitFor(status('offered'));
        await minh.click('#share-log [data-action=accept]');
        await lan.waitFor(`${status('moving')} && ${newest('files')}.querySelector('progress').value > 1e6`, 'the first part');
        await lan.click('#share-log [data-action=stop]');
        for (const page of [lan, minh]) await page.waitFor(status('cancelled'));
        const {result: seconds, peak} = await watchMemory(call, sleep, () => sendFile(lan, minh, large, 200 * MiB, {ms: 90000}));
        same(hash(await downloaded(minh, '200.bin', 200 * MiB)), hash(readFileSync(large)), 'the content');
        console.log(`    200 MB directly, kept in memory: ${seconds.toFixed(1)} s, ${(200 / seconds).toFixed(0)} MB/s, most memory of one page ${peak} MB`);
      });

      const moved = page => page.evaluate(`${newest('files')}?.querySelector('progress')?.value ?? 0`);
      await step('200 MB go on by themselves after the network was gone in the middle, on one side and on both', async () => {
        const large = path.join(folder, '200.bin');
        for (const cut of [[lan], [minh], [lan, minh]]) {
          await lan.evaluate('window.slowly = 25');
          await choose(lan, large);
          await minh.waitFor(status('offered'));
          await minh.click('#share-log [data-action=accept]');
          await minh.waitFor(`${newest('files')}?.querySelector('progress')?.value > 60 * 1024 * 1024`, 'a good part', 60000);
          for (const page of cut) await page.evaluate(cutEverything);
          for (const page of [lan, minh]) {
            await page.waitFor(`document.getElementById('other-way').textContent.includes('sẽ tự gửi tiếp') && ${newest('files')}.textContent.includes('sẽ tự gửi tiếp')`, 'the sentence', 20000);
          }
          const before = await moved(minh);
          await sleep(3000);
          same(await moved(minh), before, 'what has arrived while there is no network');
          if (cut.length === 2) { await look(lan, 'waiting-for-network'); await look(minh, 'waiting-for-network-in'); }
          const began = Date.now();
          for (const page of cut) await page.evaluate(backAgain);
          await minh.waitFor(`${newest('files')}?.querySelector('progress')?.value > ${before + 5 * MiB}`, 'it to go on', 30000);
          const seconds = (Date.now() - began) / 1000;
          same(await moved(minh) >= before, true, 'nothing begins anew');
          await lan.evaluate('window.slowly = 0');
          for (const page of [lan, minh]) await page.waitFor(status('done'), 'the end', 60000);
          same(await newestDownload(minh, /^200.*\.bin$/, 200 * MiB), hash(readFileSync(large)), 'the content');
          console.log(`    without network on ${cut.length} side(s): goes on ${seconds.toFixed(1)} s after it is back`);
        }
      });

      /** Five hundred small files with names in Vietnamese, in both forms that computers write them. */
      function makeFolder(name) {
        const top = path.join(folder, name);
        const files = new Map();
        for (let index = 0; index < 500; index++) {
          const parts = [name, `Ngày ${index % 9}`, ...(index % 50 === 0 ? ['Kỷ niệm', 'Đèo Prenn', 'ảnh gốc'] : []), `${index} Phở bò, bún chả và cà phê sữa đá.txt`];
          const own = index % 3 ? parts : [name, ...parts.slice(1).map(part => part.normalize('NFD'))];
          mkdirSync(path.join(folder, ...own.slice(0, -1)), {recursive: true});
          const content = index % 25 === 0 ? '' : `Tệp số ${index}\n`.repeat(index * 5);
          writeFileSync(path.join(folder, ...own), content);
          files.set(parts.join('/').normalize('NFC'), hash(content));
        }
        writeFileSync(path.join(top, '.DS_Store'), 'x');
        return {top, files};
      }
      async function chooseFolder(page, top) {
        const {result} = await page.call('Runtime.evaluate', {expression: `document.getElementById('share-folder')`});
        await page.call('DOM.setFileInputFiles', {objectId: result.objectId, files: [top]});
      }
      const hoaFiles = `(async () => {
        const all = {};
        const walk = async (folder, before) => { for await (const [name, handle] of folder.entries()) {
          if (handle.kind === 'directory') await walk(handle, before + name + '/');
          else all[before + name] = [...new Uint8Array(await crypto.subtle.digest('SHA-256', await (await handle.getFile()).arrayBuffer()))].map(byte => byte.toString(16).padStart(2, '0')).join('');
        } };
        await walk(await navigator.storage.getDirectory(), '');
        return JSON.stringify(all); })()`;
      const {top, files: inside} = makeFolder('Ảnh Đà Lạt');

      await step('a folder of 500 files with Vietnamese names arrives as a zip file, also when the network drops', async () => {
        await chooseFolder(lan, top);
        await minh.waitFor(status('offered'), 'the question');
        same(await minh.evaluate(`${newest('files')}.textContent.includes('Thư mục có 500 tệp') && ${newest('files')}.textContent.includes('Ảnh Đà Lạt.zip')`), true, `what is asked: ${await minh.evaluate(`${newest('files')}.textContent`)}`);
        await look(minh, 'folder-offer');
        await lan.evaluate('window.slowly = 10');
        await minh.click('#share-log [data-action=accept]');
        await minh.waitFor(`/[1-9]\\d* \\/ 500 tệp/.test(${newest('files')}.textContent)`, 'the count of files');
        await look(minh, 'folder-moving');
        await minh.evaluate(cutEverything);
        await lan.waitFor(`document.getElementById('other-way').textContent.includes('sẽ tự gửi tiếp')`, 'the sentence', 20000);
        await minh.evaluate(backAgain);
        for (const page of [lan, minh]) await page.waitFor(status('done'), 'the end', 60000);
        await lan.evaluate('window.slowly = 0');
        const zip = path.join(minh.folder, 'Ảnh Đà Lạt.zip');
        for (let i = 0; i < 100 && !existsSync(zip); i++) await sleep(100);
        await sleep(500);
        const listed = JSON.parse(execFileSync('python3', ['-I', '-c', `
import hashlib, json, sys, zipfile
archive = zipfile.ZipFile(sys.argv[1])
print(json.dumps({one.filename: hashlib.sha256(archive.read(one)).hexdigest() for one in archive.infolist()}))`, zip], {maxBuffer: 10 * MiB}).toString());
        same(Object.keys(listed).length, 500, 'files');
        for (const [name, digest] of inside) same(listed[name], digest, name);
      });

      await step('leaving with files on the way asks first, and the other side is told', async () => {
        await choose(lan, path.join(folder, '200.bin'));
        await minh.waitFor(status('offered'));
        await minh.click('#share-leave');
        await minh.waitFor(`document.querySelector('dialog[role=alertdialog]')`, 'the question');
        await minh.click('dialog[role=alertdialog] .btn');
        same(await minh.evaluate(shown), 'ready', 'after "Cancel"');
        await minh.click('#share-leave');
        await minh.click('dialog[role=alertdialog] .btn-danger-fill');
        await minh.waitFor(shows('ended'));
        await lan.waitFor(shows('ended'));
        same(await minh.text('#end-heading'), 'Bạn đã kết thúc', 'heading for the one who left');
        same(await lan.text('#end-heading'), 'Máy kia đã rời đi', 'heading for the other one');
        same(await lan.evaluate(`document.querySelectorAll('#end-list #share-log > li').length > 5`), true, 'the list is still there');
        await look(lan, 'ended');
        await lan.click('#end-again');
        await lan.waitFor(waitsWithCode);
        same(await lan.evaluate(`document.querySelectorAll('#share-log > li').length`), 0, 'a new list');
      });

      await step('refusing gives a new code', async () => {
        const code = await withCode(lan);
        await withCode(minh);
        await typeCode(minh, code);
        await lan.waitFor(shows('number'));
        await lan.click('#number-no');
        await minh.waitFor(shows('ended'));
        same(await minh.text('#end-heading'), 'Người kia không đồng ý', 'heading for the refused one');
        await lan.waitFor(waitsWithCode);
        same(await lan.text('#share-digits') === code, false, 'the same code');
      });

      await step('a link pairs too, straight to the disk, and closing the page is told', async () => {
        const hoa = await open('hoa', {before: diskPicker});
        await withCode(lan);
        await openLink(hoa, await linkOf(lan));
        same(await hoa.evaluate('location.href'), `${base}/share`, 'the secret is gone from the address');
        await compareAndAgree(lan, hoa);
        await bothReady(lan, hoa, 'direct');
        const {result: seconds, peak} = await watchMemory(call, sleep, () => sendFile(lan, hoa, path.join(folder, '200.bin'), 200 * MiB, {ms: 90000}));
        same(await lan.evaluate(`${newest('files')}.textContent.includes('Đã đến và lưu trên máy kia')`), true, 'what is said about a file on the disk');
        const saved = await hoa.evaluate(`(async () => { const file = await (await (await navigator.storage.getDirectory()).getFileHandle('200.bin')).getFile();
          return file.size + ' ' + [...new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()))].map(byte => byte.toString(16).padStart(2, '0')).join(''); })()`);
        same(saved, `${200 * MiB} ${hash(readFileSync(path.join(folder, '200.bin')))}`, 'the content');
        console.log(`    200 MB directly, straight to the disk: ${seconds.toFixed(1)} s, ${(200 / seconds).toFixed(0)} MB/s, most memory of one page ${peak} MB`);
        await call('Target.closeTarget', {targetId: hoa.target});
        await lan.waitFor(shows('ended'), 'the end', 20000);
        same(await lan.text('#end-heading'), 'Máy kia đã rời đi', 'heading after the page was closed');
      });

      await step('a picture and 50 MB are saved by a real press, in a chosen place and as a download, and the page says when no place was chosen', async () => {
        const nam = await open('nam', {before: `const realPicker = window.showSaveFilePicker; ${diskPicker} const standIn = window.showSaveFilePicker;
          window.usePicker = which => { window.showSaveFilePicker = {real: realPicker, standIn, open: () => new Promise(() => {})}[which]; }`});
        await pairWithDigits(lan, nam);
        const picture = path.join(folder, 'ảnh.png');
        const {data} = await lan.call('Page.captureScreenshot', {});
        writeFileSync(picture, Buffer.from(data, 'base64'));
        const accept = '#share-log [data-action=accept]';
        const download = '#share-log [data-action=download]';
        for (const file of [picture, makeFile('50 MB.bin', 50 * MiB)]) {
          const [name, content] = [path.basename(file), readFileSync(file)];
          const offer = async () => {
            await lan.waitFor(`!document.getElementById('share-pick').disabled`);
            await choose(lan, file);
            await nam.waitFor(status('offered'), 'the question');
          };
          await nam.evaluate(`window.usePicker('standIn')`);
          await offer();
          await press(nam, accept);
          await nam.waitFor(status('done'), `${name} in the chosen place`, 60000);
          same(await nam.evaluate(`(async () => { const file = await (await (await navigator.storage.getDirectory()).getFileHandle(${JSON.stringify(name)})).getFile();
            return [...new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()))].map(byte => byte.toString(16).padStart(2, '0')).join(''); })()`), hash(content), `${name} in the chosen place`);
          // Chrome's own window. Without a screen nobody can answer it, so Chrome closes it or leaves it open: both have to be said.
          await nam.evaluate(`window.usePicker('real')`);
          await offer();
          await press(nam, accept);
          await nam.waitFor(`document.querySelector('${download}')`, 'the other way');
          const said = await nam.evaluate(`${newest('files')}.querySelector('.share-files').textContent`);
          console.log(`    Chrome without a screen, after a press: ${said}`);
          same(said.includes('chưa có gì được lưu'), true, said);
          await press(nam, download);
          await nam.waitFor(status('done'), `${name} as a download`, 60000);
          same(hash(await downloaded(nam, name, content.length)), hash(content), `${name} as a download`);
        }
        await nam.evaluate(`window.usePicker('open')`);
        await lan.waitFor(`!document.getElementById('share-pick').disabled`);
        await choose(lan, picture);
        await nam.waitFor(status('offered'), 'the question');
        await press(nam, accept);
        await nam.waitFor(`${newest('files')}.textContent.includes('cửa sổ hỏi chỗ lưu')`, 'what the page waits for');
        await look(nam, 'asks-where');
        await call('Target.closeTarget', {targetId: nam.target});
        await lan.waitFor(shows('ended'), 'the end', 20000);
      });

      await step('a folder goes straight to the disk where the browser can do that', async () => {
        const mai = await open('mai', {before: folderPicker});
        await pairWithDigits(lan, mai);
        await chooseFolder(lan, top);
        await mai.waitFor(status('offered'), 'the question');
        same(await mai.evaluate(`${newest('files')}.textContent.includes('Bạn chọn chỗ lưu')`), true, 'what is said about the place');
        const began = Date.now();
        await mai.click('#share-log [data-action=accept]');
        for (const page of [lan, mai]) await page.waitFor(status('done'), 'the end', 60000);
        console.log(`    500 files straight to the disk: ${((Date.now() - began) / 1000).toFixed(1)} s`);
        same(await lan.evaluate(`${newest('files')}.textContent.includes('Đã đến và lưu trên máy kia')`), true, 'what is said about it');
        const saved = JSON.parse(await mai.evaluate(hoaFiles));
        same(Object.keys(saved).length, 500, 'files');
        for (const [name, digest] of inside) same(saved[name], digest, name);
        // The same again goes beside it.
        await chooseFolder(lan, top);
        await mai.waitFor(status('offered'), 'the question');
        await mai.click('#share-log [data-action=accept]');
        await mai.waitFor(status('done'), 'the end', 60000);
        const both = Object.keys(JSON.parse(await mai.evaluate(hoaFiles)));
        same([both.length, both.filter(name => name.startsWith('Ảnh Đà Lạt (1)/')).length].join(), '1000,500', 'files, and those in the second folder');
        await call('Target.closeTarget', {targetId: mai.target});
        await lan.waitFor(shows('ended'), 'the end', 20000);
      });

      await step('a code outlives a broken line, and whoever opens the link meanwhile waits', async () => {
        const digits = await withCode(lan);
        const link = await linkOf(lan);
        await lan.evaluate(`window.noNetwork = true; window.sockets.at(-1).close()`);
        await lan.waitFor(`document.getElementById('share-until').textContent.includes('Đang nối lại')`, 'the hint');
        same(await lan.text('#share-digits'), digits, 'the digits');
        await openLink(minh, link);
        await minh.waitFor(`${shows('wait')} && document.getElementById('wait-heading').textContent.includes('đang không mở')`, 'the sentence for the guest');
        await look(minh, 'away');
        await lan.evaluate(`window.noNetwork = false; window.dispatchEvent(new Event('online'))`);
        await compareAndAgree(lan, minh);
        await bothReady(lan, minh, 'direct');
        await lan.click('#share-leave');
        await minh.waitFor(shows('ended'));
      });

      await step('a line that breaks while the number is compared changes nothing', async () => {
        const code = await withCode(lan);
        await withCode(minh);
        await typeCode(minh, code);
        for (const page of [lan, minh]) await page.waitFor(shows('number'));
        const number = await lan.text('#share-number');
        const line = `!document.getElementById('number-line').hidden && document.getElementById('number-line').textContent`;
        await lan.evaluate(`window.noNetwork = true; window.sockets.at(-1).close()`);
        await lan.waitFor(`(${line} || '').includes('Đang nối lại')`, 'the sentence for the one without a line');
        await minh.waitFor(`(${line} || '').includes('Máy kia tạm mất kết nối')`, 'the sentence for the other one');
        await look(lan, 'number-offline');
        await look(minh, 'number-away');
        await minh.click('#guest-yes'); // It waits for the host to come back.
        await sleep(500);
        await lan.evaluate(`window.noNetwork = false; window.dispatchEvent(new Event('online'))`);
        for (const page of [lan, minh]) await page.waitFor(`document.getElementById('number-line').hidden`, 'both to go on');
        for (const page of [lan, minh]) same(await page.text('#share-number'), number, 'the number');
        await lan.click('#number-yes');
        await bothReady(lan, minh, 'direct');
        await lan.click('#share-leave');
        await minh.waitFor(shows('ended'));
      });

      await step('what was counted is still there after the page was loaded again', async () => {
        const code = await withCode(lan);
        await withCode(minh);
        await typeCode(minh, code);
        await lan.waitFor(shows('number'));
        await minh.click('#guest-no');
        await lan.waitFor(waitsWithCode);
        await lan.goto('/share');
        await lan.waitFor(waitsWithCode);
        same(await lan.evaluate(`sessionStorage.getItem('clipcascade.share.tries')`), '1', 'tries');
        await lan.evaluate(`sessionStorage.clear()`);
      });

      await step('after three visitors who stop halfway only a press brings a new code', async () => {
        await withCode(lan);
        for (const said of ['Vừa có máy kết nối rồi dừng', 'Đã 2 lần kết nối', null]) {
          await lan.waitFor(waitsWithCode);
          const code = await lan.text('#share-digits');
          await withCode(minh);
          await typeCode(minh, code);
          for (const page of [lan, minh]) await page.waitFor(shows('number'));
          await minh.click('#guest-no');
          await minh.waitFor(shows('ended'));
          same(await minh.text('#end-heading'), 'Kết nối này không an toàn', 'heading after "No"');
          if (said) await lan.waitFor(`${shows('start')} && document.getElementById('share-notice').textContent.includes('${said}')`, said);
        }
        await lan.waitFor(shows('ended'));
        same(await lan.text('#end-heading'), 'Có máy thử kết nối nhiều lần rồi dừng', 'heading');
        await look(lan, 'tries');
        await lan.click('#end-again');
        await lan.waitFor(waitsWithCode);
      });

      await step('without WebRTC two guests are told that it does not work', async () => {
        const nam = await open('nam', {before: noWebRtc});
        const code = await withCode(nam);
        await withCode(minh);
        await typeCode(minh, code);
        await compareAndAgree(nam, minh, {isTyped: true});
        for (const page of [nam, minh]) {
          await page.waitFor(shows('ended'), 'the end', 40000);
          same(await page.text('#end-heading'), 'Hai mạng này không cho hai máy nối với nhau', 'heading');
        }
        await call('Target.closeTarget', {targetId: nam.target});
      });

      const an = await open('an', {account, before: `${catchShare}${noPickers}${rememberPeers}${rememberSockets}${slowDisk}`});
      await step('with an account everything goes through the server when there is no direct way', async () => {
        await an.waitFor(`document.getElementById('share-card').offsetParent !== null`, 'the way to the Share page on the home page');
        await look(an, 'home');
        const quy = await open('quy', {before: `${noWebRtc}${noPickers}`});
        await pairWithDigits(an, quy, 'relay');
        await write(an, 'qua máy chủ');
        same(await readText(quy), 'qua máy chủ', 'the text');
        const file = makeFile('60.bin', 60 * MiB);
        const seconds = await sendFile(an, quy, file, 60 * MiB, {ms: 90000});
        same(hash(await downloaded(quy, '60.bin', 60 * MiB)), hash(readFileSync(file)), 'the content');
        console.log(`    60 MB through the server: ${seconds.toFixed(1)} s, ${(60 / seconds).toFixed(0)} MB/s`);
        await look(quy, 'relay');
        await choose(quy, file);
        await quy.waitFor(`!document.getElementById('ready-notice').hidden`, 'the sentence about the limit');
        same((await quy.text('#ready-notice')).includes('quá lớn để đi qua máy chủ'), true, 'what is said about the limit');
        await write(quy, 'chữ vẫn gửi được');
        await call('Target.closeTarget', {targetId: quy.target});
        await an.waitFor(shows('ended'), 'the end', 20000);
      });

      await step('one file goes directly, then through the server, and directly again', async () => {
        await pairWithDigits(an, minh);
        const large = path.join(folder, '200.bin');
        await an.evaluate('window.slowly = 25');
        await choose(an, large);
        await minh.waitFor(status('offered'));
        await minh.click('#share-log [data-action=accept]');
        // What is left has to fit through the server.
        await minh.waitFor(`${newest('files')}?.querySelector('progress')?.value > 115 * 1024 * 1024`, 'more than half', 60000);
        await an.evaluate('window.slowly = 150; window.noDirect = true; window.peers.at(-1).close();');
        const goesThrough = way => page => page.waitFor(`document.getElementById('other-way').textContent.includes('${way}')`, way, 30000);
        for (const page of [an, minh]) await goesThrough('qua máy chủ')(page);
        const before = await moved(minh);
        await minh.waitFor(`${newest('files')}?.querySelector('progress')?.value > ${before + 3 * MiB}`, 'some of it through the server');
        await an.evaluate('window.noDirect = false');
        for (const page of [an, minh]) await goesThrough('nối thẳng')(page);
        same(await an.evaluate(`${newest('files')}.dataset.status`), 'moving', 'the file while the way changes');
        console.log(`    through the server: ${((await moved(minh) - before) / MiB).toFixed(0)} MB of it`);
        await an.evaluate('window.slowly = 0');
        for (const page of [an, minh]) await page.waitFor(status('done'), 'the end', 60000);
        same(await newestDownload(minh, /^200.*\.bin$/, 200 * MiB), hash(readFileSync(large)), 'the content');
        await an.click('#share-leave');
        await minh.waitFor(shows('ended'));
      });

      await step('through the server a file goes on after the line of either side broke', async () => {
        const code = await withCode(an);
        await an.evaluate('window.noDirect = true');
        await withCode(minh);
        await typeCode(minh, code);
        await compareAndAgree(an, minh, {isTyped: true});
        await bothReady(an, minh, 'relay');
        await an.evaluate('window.slowly = 60');
        await choose(an, path.join(folder, '60.bin'));
        await minh.waitFor(status('offered'));
        await minh.click('#share-log [data-action=accept]');
        for (const [page, part] of [[an, 10], [minh, 25]]) {
          await minh.waitFor(`${newest('files')}?.querySelector('progress')?.value > ${part} * 1024 * 1024`, 'a part', 30000);
          await page.evaluate(`window.noNetwork = true; window.sockets.at(-1).close()`);
          for (const one of [an, minh]) await one.waitFor(`document.getElementById('other-way').textContent.includes('sẽ tự gửi tiếp')`, 'the sentence', 20000);
          await sleep(1000);
          await page.evaluate(backAgain);
          for (const one of [an, minh]) await one.waitFor(`document.getElementById('other-way').textContent.includes('qua máy chủ')`, 'the server', 20000);
        }
        for (const page of [an, minh]) await page.waitFor(status('done'), 'the end', 60000);
        await an.evaluate('window.slowly = 0');
        same(await newestDownload(minh, /^60.*\.bin$/, 60 * MiB), hash(readFileSync(path.join(folder, '60.bin'))), 'the content');
        await an.click('#share-leave');
        await minh.waitFor(shows('ended'));
      });

      await step('a direct way that breaks is replaced by the server', async () => {
        await pairWithDigits(an, minh);
        await minh.evaluate('window.noDirect = true; window.peers.at(-1).close()');
        await an.waitFor(`document.getElementById('other-way').textContent.includes('qua máy chủ')`, 'the server', 20000);
        await minh.waitFor(`document.getElementById('other-way').textContent.includes('qua máy chủ')`, 'the server', 20000);
        await write(an, 'vẫn còn đây');
        same(await readText(minh), 'vẫn còn đây', 'the text');
        await write(minh, 'mình cũng vậy');
      });

      await step('the camera reads a code, and is off afterwards', async () => {
        const ha = await open('ha', {before: camera});
        await withCode(ha);
        await ha.click('#tab-scan');
        await ha.waitFor(`document.getElementById('share-video').videoWidth > 0`, 'the picture');
        await look(ha, 'scan');
        await ha.evaluate(`window.seenCode = 'https://elsewhere.example/share#1,${'i'.repeat(22)},${'S'.repeat(43)}'`);
        await ha.waitFor(`document.getElementById('scan-text').textContent.includes('https://elsewhere.example')`, 'the sentence for another server');
        await ha.click('#tab-mine');
        same(await ha.evaluate(`window.tracks.every(track => track.readyState === 'ended')`), true, 'the camera is off on another tab');
        await ha.evaluate(`window.seenCode = null; window.noCamera = true`);
        ha.expected.push(/camera/);
        await ha.click('#tab-scan');
        await ha.waitFor(`document.getElementById('scan-text').textContent.includes('Không mở được camera')`);
        await withCode(lan);
        await ha.evaluate(`window.noCamera = false; window.sharedLink = null; window.seenCode = ${JSON.stringify(await linkOf(lan))}`);
        await ha.click('#tab-mine');
        await ha.click('#tab-scan');
        await compareAndAgree(lan, ha);
        await bothReady(lan, ha, 'direct');
        same(await ha.evaluate(`window.tracks.every(track => track.readyState === 'ended')`), true, 'the camera is off when connected');
        await call('Target.closeTarget', {targetId: ha.target});
      });

      await step('an iPhone gets its own words, an icon that opens Share, and several files with one press', async () => {
        const visible = (page, selector) => page.evaluate(`[...document.querySelectorAll(${JSON.stringify(selector)})].filter(node => node.offsetParent).map(node => node.dataset.i18n).join()`);
        const linh = await open('linh', {account, iPhone: true});
        same(await visible(linh, '[data-i18n^="apple."]'), 'apple.noApp', 'what the main page says about the app');
        await linh.save('home-iphone');
        await linh.checkIPhoneSizes('home-iphone');
        await linh.goto('/link');
        same(await linh.evaluate(`[...document.querySelectorAll('main a')].filter(link => link.offsetParent).map(link => link.pathname).join()`), '/share,/', 'ways on from the page behind a code');
        await linh.save('link-iphone-share');

        const digits = await withCode(lan);
        await withCode(linh);
        const {data, errors} = await linh.call('Page.getAppManifest');
        same([JSON.parse(data).start_url, errors.length].join(), '/share,0', 'what the icon opens');
        same(await visible(linh, '[data-i18n^="apple."]'), 'apple.heading,apple.scan,apple.addToHome', 'the words on the first part');
        same(await linh.evaluate(`document.querySelector('meta[name=apple-mobile-web-app-title]').content + document.getElementById('tab-scan').hidden`), 'Chia sẻtrue', 'the name of the icon, and no scan tab');
        same(await visible(lan, '[data-i18n^="apple."]'), '', 'nothing of it elsewhere');
        await look(linh, 'iphone-code');
        await linh.click('#tab-enter');
        await linh.checkIPhoneSizes('share-iphone-enter');
        await typeCode(linh, digits);
        await compareAndAgree(lan, linh, {isTyped: true});
        await bothReady(lan, linh, 'direct');
        same((await lan.text('#other-name')).includes('iPhone'), true, 'the name on the other side');
        same(await visible(linh, '#share-drop .hint'), 'apple.keepOpen', 'the words on the part with files');

        await choose(lan, makeFile('ảnh 1.jpg', 2 * MiB), makeFile('ảnh 2.jpg', 3 * MiB));
        await linh.waitFor(status('offered'));
        await linh.click('#share-log [data-action=accept]');
        await linh.waitFor(status('done'));
        same(await linh.evaluate(`${newest('files')}.textContent.includes('chưa lưu vào máy')`), true, 'what is said');
        await linh.waitFor(`window.locks.length > 0 && window.locks.every(lock => lock.released)`, 'the screen to be let go');
        await sleep(1000);
        same(readdirSync(linh.folder).length, 0, 'downloads that began by themselves');
        await look(linh, 'iphone-files');
        await linh.checkIPhoneSizes('share-iphone-files');
        await linh.click('#share-log .share-buttons .btn');
        same(await linh.evaluate('window.handedOver.join()'), `ảnh 1.jpg ${2 * MiB},ảnh 2.jpg ${3 * MiB}`, 'what the window of the system gets');
        const one = makeFile('một mình.jpg', MiB);
        await sendFile(lan, linh, one, MiB);
        same(hash(await downloaded(linh, 'một mình.jpg', MiB)), hash(readFileSync(one)), 'a single file, which is downloaded by itself');
        await call('Target.closeTarget', {targetId: linh.target});
        await lan.waitFor(shows('ended'), 'the end', 20000);
      });

      await step('without HTTPS the page says what is missing', async () => {
        const address = Object.values(networkInterfaces()).flat().find(({family, internal}) => family === 'IPv4' && !internal)?.address;
        if (!address) throw new Error('This machine has no other address');
        await minh.goto('/share', base.replace('localhost', address));
        await minh.waitFor(shows('insecure'));
        await look(minh, 'insecure');
      });

      await step('guessing codes is stopped with a clear sentence', async () => {
        await withCode(lan);
        for (let i = 0; i < 25; i++) {
          await typeCode(lan, String(100000 + i));
          await lan.waitFor(`${shows('start')} && !document.getElementById('share-notice').hidden`);
          if ((await lan.text('#share-notice')).includes('đã thử sai quá nhiều lần')) break;
          await lan.evaluate(`document.getElementById('share-notice').hidden = true`);
        }
        same(/thử lại sau \d+ phút/.test(await lan.text('#share-notice')), true, 'how long to wait');
      });
      console.log(`    Layout at 360 px:\n      ${facts.join('\n      ')}`);
    },
  };
}
