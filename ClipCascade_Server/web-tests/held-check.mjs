/*
 * The two pages of a link in Chrome, part of browser-check.mjs: downloads what the owner of a link has sealed, and sends
 * folders and files that the owner then opens. The owner is a small program in here, see held-world.mjs.
 */
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, statSync, writeFileSync} from 'node:fs';
import {networkInterfaces, tmpdir} from 'node:os';
import path from 'node:path';
import {b64u, linkOf, newInbox, openInboxNote, openRecords, random} from './held-world.mjs';
import {layoutFacts, watchMemory} from './share-check.mjs';

const MiB = 1024 * 1024;
const shown = `[...document.querySelectorAll('[data-held-state]')].filter(part => part.offsetParent).map(part => part.dataset.heldState).join()`;
const shows = (part, words = '') => `${shown} === '${part}' && document.querySelector('main').innerText.includes(${JSON.stringify(words)})`;
const hash = data => createHash('sha256').update(data).digest('hex');

// Each of these is run in a page before its own scripts.
const noPickers = `delete window.showSaveFilePicker; delete window.showDirectoryPicker;`;
const folderPicker = `window.showDirectoryPicker = async () => navigator.storage.getDirectory();`;
/** A line that can be cut, and that can be slow: milliseconds for each request with records. */
const line = `{ const real = window.fetch;
  window.fetch = async (url, options) => {
    if (window.noNetwork) throw new TypeError('no network');
    if (window.slowly && String(url).includes('/records/')) await new Promise(resolve => setTimeout(resolve, window.slowly));
    if (window.noNetwork) throw new TypeError('no network');
    return real(url, options); }; }`;
const backAgain = `window.noNetwork = false; window.dispatchEvent(new Event('online'));`;
/** A disk that only looks whether each block of 4 KiB is the one that comes next, as largeFile() writes them. */
const countingDisk = `window.showSaveFilePicker = async () => ({createWritable: async () => { window.disk = {bytes: 0, wrong: 0, isClosed: false};
  return {
    async write(blob) {
      const view = new DataView(await blob.arrayBuffer());
      for (let at = (4096 - disk.bytes % 4096) % 4096; at + 4 <= view.byteLength; at += 4096) if (view.getUint32(at) !== (disk.bytes + at) / 4096) disk.wrong++;
      disk.bytes += view.byteLength;
    },
    async close() { disk.isClosed = true; }, async abort() {} }; }});`;
const largeFile = size => ({path: 'phim rất dài.mkv', size, read: async (offset, length) => {
  const piece = Buffer.alloc(length);
  for (let at = (4096 - offset % 4096) % 4096; at + 4 <= length; at += 4096) piece.writeUInt32BE((offset + at) / 4096, at);
  return piece;
}});

export function createHeldCheck({Page, call, step, same, shoot, sleep, base, problems}) {
  const folder = mkdtempSync(path.join(tmpdir(), 'links-'));
  const phone = {language: 'vi', theme: 'light', width: 390};
  const facts = [];

  /** One device of the account that makes the links. */
  class Owner {
    cookie = '';
    async ask(method, address, body, type = 'application/json') {
      const answer = await fetch(base + address, {
        method, redirect: 'manual', headers: {cookie: this.cookie, ...(this.token ? {'X-CSRF-TOKEN': this.token} : {}), ...(body ? {'Content-Type': type} : {})},
        body: body === undefined || typeof body === 'string' || body instanceof Uint8Array ? body : JSON.stringify(body),
      });
      for (const set of answer.headers.getSetCookie()) this.cookie = set.split(';')[0];
      if (answer.status >= 400) throw new Error(`${method} ${address}: ${answer.status} ${await answer.text()}`);
      return answer;
    }
    async signIn(username, password) {
      const token = /name="_csrf"[^>]*value="([^"]+)"/.exec(await (await this.ask('GET', '/login')).text())[1];
      const form = new URLSearchParams({username, password: createHash('sha3-512').update(password).digest('hex'), _csrf: token});
      await this.ask('POST', '/login', String(form), 'application/x-www-form-urlencoded');
      this.token = (await (await this.ask('GET', '/csrf-token')).json()).token;
      return this;
    }
    /** The part of the address of /get that others are told. */
    async link(files, {downloads = 0, ...note} = {}) {
      const link = linkOf(files, note);
      await this.ask('POST', '/held', {id: link.id, kind: 'link', note: link.note, plainBytes: link.plainBytes, seconds: 86400, downloads});
      for (let number = 0; number < link.count; number += 8) {
        const some = await Promise.all(Array.from({length: Math.min(8, link.count - number)}, (_, index) => link.record(number + index)));
        await this.ask('PUT', `/held/${link.id}/records/${number}`, Buffer.concat(some), 'application/octet-stream');
      }
      await this.ask('POST', `/held/${link.id}/ready`);
      return {...link, address: `/get${link.hash}`};
    }
    async inbox(mostBytes) {
      const inbox = newInbox();
      await this.ask('POST', '/inboxes', {id: inbox.id, seconds: 86400, mostBytes});
      return {...inbox, address: `/give${inbox.hash}`};
    }
    held() { return this.ask('GET', '/held').then(answer => answer.json()); }
    /** Takes what waits in an inbox: {note, files: Map of path and hash}. */
    async take(inbox) {
      const parcel = (await this.held()).forMe.find(one => one.inbox === inbox.id);
      if (!parcel) throw new Error('Nothing waits in the inbox');
      const note = openInboxNote(inbox, parcel.id, parcel.note);
      const records = [];
      for (let number = 0; number < Math.ceil(parcel.plainBytes / MiB); number += 8) {
        const some = Buffer.from(await (await this.ask('GET', `/held/${parcel.id}/records/${number}?count=8`)).arrayBuffer());
        for (let at = 0; at < some.length; at += MiB + 28) records.push(some.subarray(at, at + MiB + 28));
      }
      const files = new Map(openRecords(note, records).map(([name, content]) => [name, hash(content)]));
      await this.ask('POST', `/held/${parcel.id}/taken`, {result: 'saved'});
      return {note, files};
    }
  }

  async function open(name, before = noPickers, iPhone = null) {
    const page = await Page.open(name);
    if (iPhone) await page.beIPhone(iPhone);
    page.folder = mkdtempSync(path.join(folder, `${name}-`));
    await call('Browser.setDownloadBehavior', {behavior: 'allow', downloadPath: page.folder, browserContextId: page.context});
    await page.call('Page.addScriptToEvaluateOnNewDocument', {source: line + before});
    await page.goto('/get');
    await page.look(phone);
    return page;
  }
  async function downloaded(page, name, size) {
    const file = path.join(page.folder, name);
    for (let i = 0; i < 300; i++) {
      if (existsSync(file) && (size === undefined || statSync(file).size === size)) {
        await sleep(300);
        return file;
      }
      await sleep(100);
    }
    throw new Error(`${name} was not downloaded: ${readdirSync(page.folder)}`);
  }
  async function look(page, label) {
    for (const theme of ['light', 'dark']) {
      await page.call('Emulation.setDeviceMetricsOverride', {width: 360, height: 740, deviceScaleFactor: 1, mobile: true});
      await page.evaluate(`document.documentElement.dataset.theme = '${theme}'`);
      await sleep(250);
      const {overflow, contrast, target} = await page.evaluate(layoutFacts);
      facts.push(`${label}, ${theme}: overflow ${overflow}px, weakest contrast ${contrast.value} (${contrast.what}), smallest target ${target.value}px (${target.what})`);
      if (overflow > 0 || contrast.value < 4.5 || target.value < 44) problems.push(`Page of a link at 360 px, ${facts.at(-1)}`);
      await page.checkLayout(`link-${label}-360-${theme}`);
      await page.save(`link-${label}-360-${theme}`);
    }
  }

  const content = (name, bytes) => ({path: name, size: bytes.length, read: async (offset, length) => Buffer.from(bytes.subarray(offset, offset + length)), hash: hash(bytes)});
  const pictures = Array.from({length: 120}, (_, index) => content(`Ảnh Đà Lạt/Ngày ${index % 7}/${index % 30 === 0 ? 'Đèo Prenn/' : ''}${index} Phở bò và cà phê.jpg`, random(index % 20 === 0 ? 0 : index * 200)))
    .concat(content('Ảnh Đà Lạt/.git/.gitignore', random(50)));
  const report = content('Báo cáo tháng 12 của chị Hoa.pdf', random(5 * MiB + 77));
  const single = {name: 'Báo cáo tháng 12 của chị Hoa.pdf', folders: 0};
  async function choose(page, id, files) {
    const {result} = await page.call('Runtime.evaluate', {expression: `document.getElementById('${id}')`});
    await page.call('DOM.setFileInputFiles', {objectId: result.objectId, files});
  }

  return {
    async whenSwitchedOff() {
      await step('without the setting the pages of links say so', async () => {
        const page = await Page.open('links-off');
        for (const address of ['/get', '/give']) {
          await page.goto(address);
          same(await page.evaluate(`document.querySelector('h1').dataset.i18n + document.scripts.length`), 'held.offHeading3', 'what the page says, and its scripts');
        }
      });
    },

    async run(account) {
      const owner = await new Owner().signIn(...account);
      const hoa = await open('hoa');
      hoa.expected.push(/status of 404/); // Links that have ended.

      await step('the page of a link in both languages and themes', async () => {
        const {address} = await owner.link(pictures);
        await shoot(hoa, 'get', address, {ready: shows('offer', 'Ảnh Đà Lạt')});
        same(await hoa.evaluate(`document.cookie + performance.getEntriesByType('resource').filter(({name}) => !name.startsWith(location.origin)).length`), '0', 'cookies and files from elsewhere');
        same((await hoa.evaluate('location.href')).endsWith(address), true, 'the address stays, so the page can be loaded again');
        await look(hoa, 'offer');
        await shoot(hoa, 'get-gone', `/get#1,${b64u(random(16))},${b64u(random(32))}`, {ready: shows('message')});
        await look(hoa, 'gone');
        await shoot(hoa, 'get-incomplete', '/get', {ready: shows('message')});
      });

      await step('a file with a Vietnamese name goes to the downloads, whole', async () => {
        const {address} = await owner.link([report], single);
        await hoa.goto(address);
        await hoa.waitFor(shows('offer', 'Báo cáo tháng 12'));
        await hoa.click('#offer-download');
        await hoa.waitFor(shows('done', 'Đã tải xong'), 'the end', 60000);
        same(hash(readFileSync(await downloaded(hoa, report.path, report.size))), report.hash, 'the content');
        await look(hoa, 'got');
      });

      await step('a folder becomes a zip file that other programs can read, also when the network drops', async () => {
        const large = content('Ảnh Đà Lạt/to.bin', random(30 * MiB));
        const all = [...pictures, large];
        const {address} = await owner.link(all);
        await hoa.goto(address);
        await hoa.waitFor(shows('offer', 'Ảnh Đà Lạt.zip'));
        await hoa.evaluate('window.slowly = 400');
        await hoa.click('#offer-download');
        await hoa.waitFor(`${shows('moving')} && document.getElementById('moving-bar').value > 3e6`, 'a part');
        await look(hoa, 'getting');
        await hoa.evaluate('window.noNetwork = true');
        await hoa.waitFor(shows('moving', 'Đang chờ mạng, sẽ tự tải tiếp'), 'the sentence', 20000);
        await look(hoa, 'getting-waiting');
        const before = await hoa.evaluate(`document.getElementById('moving-bar').value`);
        await sleep(2000);
        same(await hoa.evaluate(`document.getElementById('moving-bar').value`), before, 'what has arrived while there is no network');
        await hoa.evaluate(`window.slowly = 0; ${backAgain}`);
        await hoa.waitFor(shows('done'), 'the end', 60000);
        const zip = await downloaded(hoa, 'Ảnh Đà Lạt.zip');
        const listed = JSON.parse(execFileSync('python3', ['-I', '-c', `
import hashlib, json, sys, zipfile
archive = zipfile.ZipFile(sys.argv[1])
print(json.dumps({one.filename: hashlib.sha256(archive.read(one)).hexdigest() for one in archive.infolist()}))`, zip], {maxBuffer: 10 * MiB}).toString());
        same(Object.keys(listed).length, all.length, 'files');
        for (const one of all) same(listed[one.path], one.hash, one.path);
      });

      await step('a folder goes straight to the disk where the browser can do that', async () => {
        const mai = await open('mai', folderPicker);
        const {address} = await owner.link(pictures);
        await mai.goto(address);
        await mai.waitFor(shows('offer', 'Bạn chọn chỗ lưu'));
        await mai.click('#offer-download');
        await mai.waitFor(shows('done', 'Đã lưu vào chỗ bạn chọn'), 'the end', 60000);
        const saved = JSON.parse(await mai.evaluate(`(async () => {
          const all = {};
          const walk = async (folder, before) => { for await (const [name, handle] of folder.entries()) {
            if (handle.kind === 'directory') await walk(handle, before + name + '/');
            else all[before + name] = [...new Uint8Array(await crypto.subtle.digest('SHA-256', await (await handle.getFile()).arrayBuffer()))].map(byte => byte.toString(16).padStart(2, '0')).join('');
          } };
          await walk(await navigator.storage.getDirectory(), '');
          return JSON.stringify(all); })()`));
        same(Object.keys(saved).length, pictures.length, 'files');
        for (const one of pictures) same(saved[one.path], one.hash, one.path);
        await call('Target.closeTarget', {targetId: mai.target});
      });

      await step('many GB go to the disk without staying in memory, and elsewhere the page says before that it cannot', async () => {
        const size = 2600 * MiB + 1234;
        const {address, id} = await owner.link([largeFile(size)], {name: 'phim rất dài.mkv', folders: 0});
        await hoa.goto(address);
        await hoa.waitFor(shows('offer', 'chỉ nhận được tối đa'));
        same(await hoa.evaluate(`document.getElementById('offer-download').offsetParent`), null, 'the button');
        await look(hoa, 'too-large');
        const tam = await open('tam', countingDisk);
        await tam.goto(address);
        await tam.waitFor(shows('offer', 'phim rất dài.mkv'));
        const began = Date.now();
        const {peak} = await watchMemory(call, sleep, async () => {
          await tam.click('#offer-download');
          await tam.waitFor(shows('done'), 'the end', 300000);
        });
        const seconds = (Date.now() - began) / 1000;
        same(JSON.stringify(await tam.evaluate('window.disk')), JSON.stringify({bytes: size, wrong: 0, isClosed: true}), 'what the disk got');
        console.log(`    2.6 GB to the disk: ${seconds.toFixed(1)} s, ${(size / MiB / seconds).toFixed(0)} MB/s, most memory of one page ${peak} MB`);
        same(peak < 900, true, `a page that takes ${peak} MB`);
        await owner.ask('DELETE', `/held/${id}`);
        await call('Target.closeTarget', {targetId: tam.target});
      });

      await step('a link for one download works once, and says so afterwards', async () => {
        const {address, id} = await owner.link([report], {...single, downloads: 1});
        const nam = await open('nam');
        await nam.goto(address);
        await nam.waitFor(shows('offer'));
        await hoa.goto(address);
        await hoa.waitFor(shows('offer'));
        await hoa.click('#offer-download');
        await hoa.waitFor(shows('done'), 'the end', 60000);
        nam.expected.push(/status of 404/);
        await nam.click('#offer-download');
        await nam.waitFor(shows('message', 'hết lượt tải'), 'the sentence');
        await nam.goto(address);
        await nam.waitFor(shows('message', 'Link này không còn dùng được'));
        for (let i = 0; i < 50 && (await owner.held()).mine.find(one => one.id === id).state !== 'usedUp'; i++) await sleep(100);
        same((await owner.held()).mine.find(one => one.id === id).state, 'usedUp', 'what the owner sees');
      });

      await step('an iPhone saves with a press inside another app, and by itself in Safari', async () => {
        const {address} = await owner.link([report], single);
        for (const inside of [true, false]) {
          const linh = await open(`linh-${inside}`, '', {inside});
          await linh.goto(address);
          await linh.waitFor(shows('offer', report.path));
          same(await linh.evaluate(`document.querySelector('main').innerText.includes('Hãy chọn mở bằng Safari')`), inside, 'what is said before');
          if (inside) await look(linh, 'iphone-offer');
          await linh.click('#offer-download');
          await linh.waitFor(shows('done', inside ? 'chưa lưu vào máy' : 'mục Tải về'), 'the end', 60000);
          await look(linh, inside ? 'iphone-to-save' : 'iphone-done');
          if (!inside) same(hash(readFileSync(await downloaded(linh, report.path, report.size))), report.hash, 'the content');
          await linh.click('#done-files .btn');
          same(await linh.evaluate('window.handedOver.join()'), `${report.path} ${report.size}`, 'what the window of the system gets');
          if (inside) same(readdirSync(linh.folder).length, 0, 'downloads');
          await linh.checkIPhoneSizes('get-iphone');
          await call('Target.closeTarget', {targetId: linh.target});
        }
      });

      const inbox = await owner.inbox(400 * MiB);
      await step('the page to send with in both languages and themes', async () => {
        await shoot(hoa, 'give', inbox.address, {ready: shows('form')});
        await hoa.waitFor(shows('form', 'Chỉ gửi khi bạn biết ai đã đưa link này cho bạn.'), 'the warning'); // The last look is Vietnamese.
        same(await hoa.spokenName('#give-name'), 'Tên của bạn', 'name of the box for the name');
        await look(hoa, 'form');
        await shoot(hoa, 'give-gone', `/give${newInbox().hash}`, {ready: shows('message')});
      });

      await step('a folder with Vietnamese names arrives at the owner, whole', async () => {
        const top = path.join(folder, 'Ảnh gửi mẹ');
        const files = new Map();
        for (let index = 0; index < 60; index++) {
          const parts = ['Ảnh gửi mẹ', `Ngày ${index % 5}`, `${index} Bún chả, cà phê sữa đá.jpg`];
          const own = index % 2 ? parts : [parts[0], ...parts.slice(1).map(part => part.normalize('NFD'))]; // As some computers write them.
          mkdirSync(path.join(folder, ...own.slice(0, -1)), {recursive: true});
          const bytes = random(index % 10 === 0 ? 0 : index * 1000);
          writeFileSync(path.join(folder, ...own), bytes);
          files.set(parts.join('/').normalize('NFC'), hash(bytes));
        }
        writeFileSync(path.join(top, '.DS_Store'), 'x');
        await hoa.goto(inbox.address);
        await hoa.waitFor(shows('form'));
        await hoa.fill('give-name', '<b>Mẹ</b> 👋🏽');
        await choose(hoa, 'give-folder', [top]);
        await hoa.waitFor(shows('form', '60 tệp'));
        await look(hoa, 'chosen');
        await hoa.click('#give-send');
        await hoa.waitFor(shows('done', 'Đã gửi xong'), 'the end', 60000);
        await look(hoa, 'given');
        const got = await owner.take(inbox);
        same([got.note.name, got.note.count, got.note.folders, got.note.from].join(), 'Ảnh gửi mẹ,60,1,<b>Mẹ</b> 👋🏽', 'the note');
        same([...got.files.keys()].sort().join(), [...files.keys()].sort().join(), 'the files');
        for (const [name, digest] of files) same(got.files.get(name), digest, name);
      });

      await step('120 MB go on by themselves after the network was gone', async () => {
        const bytes = Buffer.from(random(120 * MiB));
        const file = path.join(folder, 'video của bé.mp4');
        writeFileSync(file, bytes);
        await hoa.click('#done-again');
        await hoa.waitFor(shows('form'));
        await choose(hoa, 'give-files', [file]);
        await hoa.waitFor(shows('form', 'video của bé.mp4'));
        await hoa.evaluate('window.slowly = 200');
        await hoa.click('#give-send');
        await hoa.waitFor(`document.getElementById('moving-bar').value > 20e6`, 'a part', 30000);
        await look(hoa, 'giving');
        await hoa.evaluate('window.noNetwork = true');
        await hoa.waitFor(shows('moving', 'Đang chờ mạng, sẽ tự gửi tiếp'), 'the sentence', 20000);
        await hoa.evaluate(`window.slowly = 0; ${backAgain}`);
        const began = Date.now();
        await hoa.waitFor(shows('done'), 'the end', 120000);
        console.log(`    the rest of 120 MB: ${((Date.now() - began) / 1000).toFixed(1)} s`);
        const {files} = await owner.take(inbox);
        same(files.get('video của bé.mp4'), hash(bytes), 'the content');
      });

      await step('stopping and closing leave nothing on the server, and too much is said before', async () => {
        const large = path.join(folder, 'quá to.bin');
        writeFileSync(large, Buffer.alloc(300 * MiB));
        await hoa.goto(inbox.address);
        await hoa.waitFor(shows('form'));
        await choose(hoa, 'give-files', [large]);
        await hoa.waitFor(shows('form', 'mà link chỉ còn gửi được'), 'the sentence');
        same(await hoa.evaluate(`document.getElementById('give-send').disabled`), true, 'the button');
        await look(hoa, 'too-much');
        const kept = (await owner.held()).usedBytes;
        const nothing = async () => {
          for (let i = 0; i < 50 && (await owner.held()).usedBytes !== kept; i++) await sleep(100);
          same((await owner.held()).usedBytes, kept, 'what the server keeps');
        };
        for (const end of ['stop', 'close']) {
          await hoa.goto(inbox.address);
          await hoa.waitFor(shows('form'));
          await choose(hoa, 'give-files', [path.join(folder, 'video của bé.mp4')]);
          await hoa.waitFor(shows('form', 'video của bé.mp4'));
          await hoa.evaluate('window.slowly = 300');
          await hoa.click('#give-send');
          await hoa.waitFor(`document.getElementById('moving-bar').value > 3e6`, 'a part', 30000);
          if (end === 'stop') {
            await hoa.click('#moving-stop');
            await hoa.waitFor(shows('form', 'Máy chủ không giữ lại gì'));
          } else {
            hoa.expected.push(/a beforeunload dialog/);
            await hoa.goto('/get');
          }
          await nothing();
        }
      });

      await step('an inbox that is deleted in the middle', async () => {
        const closing = await owner.inbox(200 * MiB);
        await hoa.goto(closing.address);
        await hoa.waitFor(shows('form'));
        await choose(hoa, 'give-files', [path.join(folder, 'video của bé.mp4')]);
        await hoa.waitFor(shows('form', 'video của bé.mp4'));
        await hoa.evaluate('window.slowly = 300');
        await hoa.click('#give-send');
        await hoa.waitFor(`document.getElementById('moving-bar').value > 3e6`, 'a part', 30000);
        hoa.expected.push(/Failed to load resource/);
        await owner.ask('DELETE', `/inboxes/${closing.id}`);
        await hoa.waitFor(shows('message', 'Link này không nhận tệp nữa'), 'the sentence', 30000);
      });

      await step('without HTTPS both pages say what is missing', async () => {
        const address = Object.values(networkInterfaces()).flat().find(({family, internal}) => family === 'IPv4' && !internal)?.address;
        if (!address) throw new Error('This machine has no other address');
        const server = base.replace('localhost', address);
        await hoa.goto('/get', server);
        await hoa.look(phone); // Kept for each address.
        for (const [name, at] of [['get', '/get'], ['give', inbox.address]]) {
          await hoa.goto(at, server);
          await hoa.waitFor(shows('message', 'Địa chỉ này là http://'));
          await look(hoa, `${name}-insecure`);
        }
      });
      console.log(`    Layout at 360 px:\n      ${facts.join('\n      ')}`);
    },
  };
}
