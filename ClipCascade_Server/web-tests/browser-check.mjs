/*
 * Opens every web page of a running server in Chrome, uses the main features, and saves screenshots
 * in both languages and themes at phone and desktop width. Fails on any script error, sideways
 * scrolling or cut-off button text. Needs only Node and an installed Chrome:
 *
 *   BASE_URL=http://localhost:8080 ADMIN_PASSWORD=... node browser-check.mjs <output folder>
 *
 * The server must have an empty database and CC_SIGNUP_ENABLED=true. With SHARE=true it only checks the
 * Share page, see share-check.mjs, for a server started with CC_SHARE_ENABLED=true, and with LINKS=true only the pages of
 * links, see held-check.mjs, for one started with CC_LINKS_ENABLED=true. With P2P=true it only checks
 * that text travels directly between two pages, for a server started with CC_P2P_ENABLED=true and
 * CC_MAX_WS_CONNECTIONS_PER_USER=2.
 */
import {spawn} from 'node:child_process';
import {mkdirSync, mkdtempSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {hardToRead} from './contrast.mjs';
import {createHeldCheck} from './held-check.mjs';
import {createShareCheck} from './share-check.mjs';

const base = process.env.BASE_URL || 'http://localhost:8080';
const adminPassword = process.env.ADMIN_PASSWORD;
const output = process.argv[2] || 'screenshots';
const problems = [];
const passed = [];
mkdirSync(output, {recursive: true});

/* ---- Chrome DevTools protocol over a pipe, so no extra library is needed ---- */
const chrome = spawn(process.env.CHROME || 'google-chrome', [
  // Without this first switch, direct connections depend on the machine's mDNS service.
  '--disable-features=WebRtcHideLocalIpsWithMdns', '--headless=new', '--remote-debugging-pipe', '--no-sandbox', '--no-first-run', '--disable-gpu', '--hide-scrollbars',
  `--user-data-dir=${mkdtempSync(path.join(tmpdir(), 'chrome-'))}`, 'about:blank',
], {stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe']});
chrome.on('exit', code => { if (!closing) { console.error(`Chrome stopped with code ${code}`); process.exit(1); } });
let closing = false;
let nextId = 0;
let buffer = '';
const waiting = new Map();
const pages = new Map();
chrome.stdio[4].setEncoding('utf8').on('data', chunk => {
  const parts = (buffer + chunk).split('\0');
  buffer = parts.pop();
  for (const part of parts) {
    const message = JSON.parse(part);
    if (message.id) {
      const {resolve, reject, method} = waiting.get(message.id);
      waiting.delete(message.id);
      if (message.error) reject(new Error(`${method}: ${message.error.message}`));
      else resolve(message.result);
    } else pages.get(message.sessionId)?.onEvent(message);
  }
});
function call(method, params = {}, sessionId) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    // A page that never answers must not hold up everything until the job is stopped without a word.
    const late = setTimeout(() => waiting.get(id)?.reject(new Error(`${method} got no answer: ${JSON.stringify(params).slice(0, 200)}`)), 60000);
    const over = settle => value => { clearTimeout(late); settle(value); };
    waiting.set(id, {resolve: over(resolve), reject: over(reject), method});
    chrome.stdio[3].write(`${JSON.stringify({id: nextId, method, params, sessionId})}\0`);
  });
}
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

/** One tab in its own private window, so each person has their own sign-in. */
class Page {
  static async open(name) {
    const page = new Page();
    page.name = name;
    page.expected = [];
    const {browserContextId} = await call('Target.createBrowserContext');
    const {targetId} = await call('Target.createTarget', {url: 'about:blank', browserContextId});
    ({sessionId: page.session} = await call('Target.attachToTarget', {targetId, flatten: true}));
    Object.assign(page, {context: browserContextId, target: targetId});
    pages.set(page.session, page);
    for (const domain of ['Page', 'Runtime', 'Log']) await page.call(`${domain}.enable`);
    return page;
  }
  call(method, params) { return call(method, params, this.session); }
  onEvent({method, params}) {
    let text = null;
    if (method === 'Page.javascriptDialogOpening') {
      text = `a ${params.type} dialog of the browser: ${params.message}`;
      this.call('Page.handleJavaScriptDialog', {accept: true}).catch(() => {});
    } else if (method === 'Page.loadEventFired') this.loads = (this.loads || 0) + 1;
    else if (method === 'Runtime.exceptionThrown') text = params.exceptionDetails.exception?.description || params.exceptionDetails.text;
    else if (method === 'Runtime.consoleAPICalled' && params.type === 'error') text = params.args.map(arg => arg.value ?? arg.description).join(' ');
    else if (method === 'Log.entryAdded' && params.entry.level === 'error') text = `${params.entry.text} ${params.entry.url || ''}`;
    if (text && !this.expected.some(pattern => pattern.test(text))) problems.push(`${this.name} at ${this.step}: ${text}`);
  }
  async evaluate(expression) {
    const {result, exceptionDetails} = await this.call('Runtime.evaluate', {expression, awaitPromise: true, returnByValue: true, userGesture: true});
    if (exceptionDetails) throw new Error(`${this.name} at ${this.step}: ${exceptionDetails.exception?.description || exceptionDetails.text}`);
    return result.value;
  }
  async waitFor(expression, what = expression, ms = 15000) {
    for (const end = Date.now() + ms; Date.now() < end; await sleep(100)) {
      try { if (await this.evaluate(`document.readyState === 'complete' && Boolean(${expression})`)) return; } catch (error) { /* The page may be changing. */ }
    }
    const text = await this.evaluate('location.href + "\\n" + document.body.innerText.slice(0, 1500)').catch(String);
    await this.save('failed').catch(() => {});
    throw new Error(`${this.name} waited too long for: ${what}\n${text}`);
  }
  async goto(address, server = base) {
    this.step = address;
    await this.call('Page.navigate', {url: 'about:blank'});
    // Chrome never answers a second navigation that comes while a page with an open socket is still being left.
    await this.evaluate(`document.readyState === 'complete' || new Promise(resolve => window.addEventListener('load', resolve))`).catch(() => {});
    const before = this.loads || 0;
    await this.call('Page.navigate', {url: server + address});
    for (const end = Date.now() + 20000; (this.loads || 0) <= before; await sleep(50)) {
      if (Date.now() > end) throw new Error(`${address} did not load`);
    }
    await this.waitFor(`location.href !== 'about:blank' && document.readyState === 'complete'`);
  }
  /** Chrome that says it is Safari on an iPhone, without what Safari does not have. Call it before the first page. inside: in the browser of another app. */
  async beIPhone({inside = false} = {}) {
    const webKit = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)';
    await this.call('Emulation.setUserAgentOverride', {userAgent: inside ? `${webKit} Mobile/15E148` : `${webKit} Version/17.5 Mobile/15E148 Safari/604.1`, platform: 'iPhone'});
    await this.call('Emulation.setTouchEmulationEnabled', {enabled: true, maxTouchPoints: 5});
    await this.call('Page.addScriptToEvaluateOnNewDocument', {source: `delete window.showSaveFilePicker; delete window.showDirectoryPicker; delete window.BarcodeDetector;
      window.handedOver = []; window.locks = [];
      Object.defineProperties(navigator, {
        canShare: {value: ({files}) => files.length > 0},
        share: {value: async ({files}) => { window.handedOver.push(...files.map(({name, size}) => name + ' ' + size)); }},
        wakeLock: {value: {request: async () => { const lock = {released: false, async release() { this.released = true; }}; window.locks.push(lock); return lock; }}},
      });`});
  }
  /** Held sideways and as a tablet: nothing sticks out, and no field is so small that iOS would zoom in. */
  async checkIPhoneSizes(name) {
    for (const [width, height] of [[844, 390], [1024, 768], [390, 844]]) {
      await this.call('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: 1, mobile: true});
      await sleep(100);
      await this.checkLayout(`${name}-${width}`);
      const small = await this.evaluate(`[...document.querySelectorAll('.input')].filter(node => parseFloat(getComputedStyle(node).fontSize) < 16).map(node => node.id).join()`);
      if (small) problems.push(`${name}-${width}: fields with small letters: ${small}`);
    }
  }
  async look({language, theme, width}) {
    await this.call('Emulation.setDeviceMetricsOverride', {width, height: width < 700 ? 844 : 860, deviceScaleFactor: 1, mobile: width < 700});
    await this.evaluate(`localStorage.setItem('clipcascade-language', '${language}'); localStorage.setItem('clipcascade-theme', '${theme}')`);
  }
  /** The page as it stays: with its letters, and with everything that moves in at its place. In a tab behind others nothing moves. */
  still() {
    return this.evaluate(`Promise.race([document.fonts.ready, new Promise(resolve => setTimeout(resolve, 3000))]).then(() => {
      for (const one of document.getAnimations()) if (one.effect.getComputedTiming().iterations !== Infinity) one.finish(); })`);
  }
  fill(id, value) {
    return this.evaluate(`(() => { const input = document.getElementById(${JSON.stringify(id)}); input.value = ${JSON.stringify(value)};
      input.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  }
  click(selector) { return this.evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`); }
  /** What a screen reader calls it. */
  async spokenName(selector) {
    const {result} = await this.call('Runtime.evaluate', {expression: `document.querySelector(${JSON.stringify(selector)})`});
    const {nodes} = await this.call('Accessibility.getPartialAXTree', {objectId: result.objectId, fetchRelatives: false});
    return nodes[0].name.value;
  }
  text(selector) { return this.evaluate(`document.querySelector(${JSON.stringify(selector)}).textContent`); }
  async save(name, wholePage = true) {
    const {cssContentSize} = await this.call('Page.getLayoutMetrics');
    const {data} = await this.call('Page.captureScreenshot', wholePage
      ? {captureBeyondViewport: true, clip: {x: 0, y: 0, width: cssContentSize.width, height: cssContentSize.height, scale: 1}} : {});
    writeFileSync(path.join(output, `${name}.png`), Buffer.from(data, 'base64'));
  }
  async checkLayout(name) {
    const found = await this.evaluate(`(() => {
      const bad = [];
      const extra = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      if (extra > 0) bad.push('scrolls sideways by ' + extra + 'px');
      for (const node of document.querySelectorAll('.btn, .tabs a, .sort, .badge')) {
        if (node.offsetParent && node.scrollWidth > node.clientWidth + 1) bad.push('cut off: ' + node.textContent.trim());
      }
      for (const node of document.querySelectorAll('[data-i18n]')) if (/^[a-z][A-Za-z]*\\.[A-Za-z.]+$/.test(node.textContent)) bad.push('untranslated: ' + node.textContent);
      const [brand, menu] = ['.topbar .brand', '#account-menu'].map(selector => document.querySelector(selector)?.getBoundingClientRect());
      if (menu && menu.top >= brand.bottom) bad.push('the header does not fit on one row');
      return bad;
    })()`);
    for (const problem of found) problems.push(`${name}: ${problem}`);
  }
}

const looks = [390, 1280].flatMap(width => ['light', 'dark'].flatMap(theme => ['vi', 'en'].map(language => ({language, theme, width}))));
/** Shows one page in every language, theme and width. ready is an expression to wait for; act changes the page first. */
async function shoot(page, name, address, {ready, act, wholePage = true} = {}) {
  await page.goto(address);
  for (const look of looks) {
    const label = `${name}-${look.width}-${look.theme}-${look.language}`;
    await page.look(look);
    await page.goto(address);
    page.step = label;
    if (ready) await page.waitFor(ready);
    if (act) await act(page);
    await sleep(250);
    await page.still();
    await page.checkLayout(label);
    await page.save(label, wholePage);
    if (look.language === 'vi') {
      const {bad, lowest} = await hardToRead(page);
      console.log(`contrast of ${label}: ${lowest.toFixed(1)} to 1`);
      for (const words of bad) problems.push(`${label}: hard to read: ${words}`);
    }
  }
  // A tablet and a small phone, checked without a picture.
  for (const width of [768, 360, 320]) {
    await page.look({language: 'vi', theme: 'light', width});
    await page.goto(address);
    if (ready) await page.waitFor(ready);
    await page.still();
    await page.checkLayout(`${name}-${width}`);
  }
}
async function step(name, run) {
  await run();
  passed.push(name);
  console.log(`ok  ${name}`);
}
function same(actual, expected, what) {
  if (actual !== expected) throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
}

async function signIn(page, username, password) {
  await page.goto('/login');
  await page.fill('username', username);
  await page.fill('password', password);
  await page.click('#loginForm [type=submit]');
}
const ready = `document.getElementById('status-card').dataset.tone && window.ClipCascadeDevices.state.phase === 'ready'`;
const others = count => `${ready} && window.ClipCascadeDevices.state.count === ${count}`;
const linked = `window.ClipCascadeSync.state.phase === 'connected' && window.ClipCascadeSync.state.others !== null`;
const apart = `window.ClipCascadeSync.state.phase === 'stopped'`;
/** With its message log open a page is connected like any other device. */
async function openLog(page) {
  await page.evaluate(`document.getElementById('advanced-details').open = true`);
  await page.waitFor(linked);
}
const received = (page, text) => page.waitFor(`document.querySelector('#message-log pre')?.textContent === ${JSON.stringify(text)}`, `the text ${text}`);
async function sendText(page, text) {
  await page.fill('ws_text', text);
  await page.click('#send');
  await page.waitFor(`!document.getElementById('send-result').hidden && !document.getElementById('send').disabled`, 'the result of sending');
  return page.evaluate(`[document.getElementById('send-result').className.replace(/.*notice-/, ''), document.getElementById('ws_text').value].join('|')`);
}
/** Holds back the answer to one kind of request, as on a slow line. The server is done at once. */
const slowAnswer = (page, method) => page.evaluate(`(() => { const real = window.fetch;
  window.fetch = async (url, options) => { const answer = await real(url, options);
    if (options?.method === ${JSON.stringify(method)}) await new Promise(resolve => setTimeout(resolve, 4000));
    return answer; }; })()`);
/** Where the keyboard is. Any other place as its HTML, to say what took it. */
const focused = page => page.evaluate(`document.activeElement.closest('#account-menu') ? 'menu' : document.activeElement.closest('#users-body') ? 'users' : document.activeElement.outerHTML.slice(0, 300)`);
const share = createShareCheck({Page, call, step, same, shoot, sleep, signIn, base, problems});
const links = createHeldCheck({Page, call, step, same, shoot, sleep, base, problems});
const phone = {language: 'vi', theme: 'light', width: 390};

async function main() {
  const name = 'an.nguyen';
  const password = 'Mat-Khau-2026';
  const newPassword = 'Mat-Khau-Moi-2026';
  const trap = '<img src=x onerror=console.error("XSS")>';

  const guest = await Page.open('guest');
  await step('sign-in, sign-up and sign-out pages', async () => {
    await shoot(guest, 'login', '/login');
    await shoot(guest, 'login-error', '/login?error');
    await shoot(guest, 'login-locked', '/login?error&locked=12');
    await shoot(guest, 'signup', '/signup', {
      ready: `document.getElementById('captchaImage').naturalWidth > 0`,
      act: page => page.click('#signupForm [type=submit]'),
    });
    await shoot(guest, 'signup-password-made', '/signup', {act: page => page.click('#signupForm .actions button')});
    await guest.click('#signupForm .actions button');
    const made = await guest.evaluate(`[document.getElementById('password'), document.getElementById('confirmPassword')].map(input => input.type + (input.value.length === 16)).join()`);
    same(made, 'texttrue,texttrue', 'both fields after "Make a password for me"');
    const {identifier} = await guest.call('Page.addScriptToEvaluateOnNewDocument', {source: `{ const real = window.fetch;
      window.fetch = (url, options) => String(url).endsWith('/new-account') ? Promise.resolve(new Response('{"v":2,"rounds":1000000}')) : real(url, options); }`});
    await shoot(guest, 'signup-own-key', '/signup', {ready: `!document.getElementById('new-account-note').hidden`});
    await guest.call('Page.removeScriptToEvaluateOnNewDocument', {identifier});
    await shoot(guest, 'logout', '/logout');
  });
  await step('the page a scanned code opens, on a computer and on a phone', async () => {
    const code = `#1,${'i'.repeat(22)},${'S'.repeat(43)},192.168.1.5`;
    const shown = `[...document.querySelectorAll('[data-link-state]')].filter(part => part.offsetParent).map(part => part.dataset.linkState).join()`;
    await shoot(guest, 'link-computer', `/link${code}`, {ready: `${shown} === 'computer'`});
    await shoot(guest, 'link-incomplete', '/link', {ready: `${shown} === 'incomplete'`});
    const mobile = await Page.open('mobile');
    await mobile.call('Emulation.setUserAgentOverride', {userAgent: 'Mozilla/5.0 (Linux; Android 14; RMX3301) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36'});
    await shoot(mobile, 'link-phone', `/link${code}`, {ready: `${shown} === 'phone'`});
    same(await mobile.evaluate(`document.getElementById('open-app').href`), `clipcascade://link?u=${encodeURIComponent(base)}${code}`, 'link to the app');
    same(await mobile.evaluate(`document.cookie + performance.getEntriesByType('resource').filter(({name}) => !name.startsWith(location.origin + '/assets/')).length`), '0', 'cookies and files from elsewhere');
  });
  await step('the same page on an iPhone offers no app', async () => {
    const iPhone = await Page.open('iphone');
    await iPhone.beIPhone();
    const shown = `[...document.querySelectorAll('[data-link-state]')].filter(part => part.offsetParent).map(part => part.dataset.linkState).join()`;
    for (const address of [`/link#1,${'i'.repeat(22)},${'S'.repeat(43)}`, '/link']) await shoot(iPhone, 'link-iphone', address, {ready: `${shown} === 'apple'`});
    same(await iPhone.evaluate(`[...document.querySelectorAll('main a')].filter(link => link.offsetParent).map(link => link.pathname).join()`), '/', 'ways on, when Share is switched off');
    await iPhone.goto('/login');
    await iPhone.checkIPhoneSizes('login-iphone');
  });
  await step('language and theme switches work and are remembered', async () => {
    await guest.look({language: 'en', theme: 'light', width: 1280});
    await guest.goto('/login');
    same(await guest.text('h1'), 'Sign in', 'English heading');
    await guest.click('[data-language=vi]');
    same(await guest.text('h1'), 'Đăng nhập', 'Vietnamese heading');
    await guest.click('[data-theme-toggle]');
    await guest.goto('/login');
    same(await guest.text('h1'), 'Đăng nhập', 'heading after reload');
    same(await guest.evaluate('document.documentElement.lang + document.documentElement.dataset.theme'), 'vidark', 'saved choices');
    await guest.still();
    same(await guest.evaluate(`[...document.fonts].filter(face => face.status === 'loaded' && face.family.includes('Be Vietnam Pro')).length >= 4`), true, 'our own letters, with those of Vietnamese');
  });
  await step('wrong password is explained', async () => {
    await signIn(guest, 'admin', 'wrong');
    await guest.waitFor(`location.search === '?error'`);
    same(await guest.text('[role=alert]').then(text => text.includes('Sai tên đăng nhập hoặc mật khẩu')), true, 'Vietnamese message');
    same(await guest.evaluate(`document.getElementById('username').value + ' ' + document.activeElement.id`), 'admin password', 'the name stays, and the password is next');
    await guest.goto('/login?error&locked=12');
    same(await guest.text('[role=alert]').then(text => text.includes('Thử lại sau 12 phút')), true, 'Vietnamese message while blocked');
  });
  await step('sign-up refuses a wrong captcha', async () => {
    guest.expected.push(/status of 400/);
    await guest.goto('/signup');
    for (const [id, value] of [['username', 'moi.dang.ky'], ['password', password], ['confirmPassword', password], ['captchaInput', '??']]) await guest.fill(id, value);
    await guest.click('#signupForm [type=submit]');
    await guest.waitFor(`document.getElementById('captchaInput').getAttribute('aria-invalid') === 'true'`);
  });

  const admin = await Page.open('admin');
  await step('administrator signs in and adds users', async () => {
    await admin.goto('/login');
    await admin.look(phone);
    await signIn(admin, 'admin', adminPassword);
    await admin.waitFor(ready);
    same(await admin.spokenName('#account-menu summary'), 'Tài khoản admin', 'name of the account menu');
    await admin.evaluate(`location.hash = '#users'`);
    await admin.waitFor(`!document.querySelector('#users-table .empty').hidden`);
    for (const user of [name, trap, 'bich.tran']) {
      await admin.click('#add-user');
      await admin.fill('add-username-input', user);
      await admin.fill('add-password-input', password);
      await admin.fill('add-password-confirm', password);
      await admin.click('#add-user-dialog [type=submit]');
      await admin.waitFor(`[...document.querySelectorAll('#users-body td:first-child')].some(td => td.textContent === ${JSON.stringify(user)})`, `row of ${user}`);
    }
    admin.expected.push(/status of 400/);
    await admin.click('#add-user');
    await admin.fill('add-username-input', name);
    await admin.fill('add-password-input', '1234567890');
    await admin.fill('add-password-confirm', '1234567890');
    await admin.click('#add-user-dialog [type=submit]');
    same(await admin.text('#add-user-dialog .field-error:not([hidden])'), 'Mật khẩu này hay gặp nên dễ bị đoán. Hãy chọn mật khẩu khác.', 'a password that many people use');
    await admin.fill('add-password-input', password);
    await admin.fill('add-password-confirm', password);
    await admin.click('#add-user-dialog [type=submit]');
    await admin.waitFor(`!document.querySelector('#add-user-dialog [data-form-error]').hidden`, 'message about the taken name');
    await admin.click('#add-user-dialog [data-close]');
    await admin.waitFor(`document.getElementById('add-password-input').value === ''`, 'the password to be cleared with the dialog');
  });
  await step('administrator pages', async () => {
    await shoot(admin, 'users', '/#users', {ready: `document.querySelectorAll('#users-body tr').length === 3`});
    await admin.look(phone);
    await admin.goto('/#users');
    await admin.waitFor(`document.querySelectorAll('#users-body tr').length === 3`);
    await admin.still();
    same(await admin.evaluate(`[...document.querySelectorAll('main :is(button, input, select), footer a')].filter(one => one.offsetParent && !one.disabled).filter(one => {
      one.focus(); return one.getBoundingClientRect().bottom > document.getElementById('main-tabs').getBoundingClientRect().top; }).map(one => one.textContent).join()`), '', 'what the keyboard reaches behind the tabs at the bottom');
    await shoot(admin, 'user-edit', '/#users', {wholePage: false, ready: `document.querySelector('#users-body .btn')`, act: page => page.click('#users-body .btn')});
    await shoot(admin, 'user-delete', '/#users', {wholePage: false, ready: `document.querySelector('#users-body .btn-danger')`, act: page => page.click('#users-body .btn-danger')});
    await shoot(admin, 'server', '/#advanced', {ready: `document.querySelectorAll('#user-details-body tr').length >= 3 && document.getElementById('websocket-stats-output')?.textContent && document.getElementById('relay-usage-output').textContent.includes('GB') && document.getElementById('server-time-output').textContent`});
  });
  await step('a newer version of the server', async () => {
    await admin.goto('/#advanced');
    await admin.waitFor(`document.getElementById('update-check')?.disabled === false`, 'the answer about new versions', 30000);
    // What this server found on the real page. Not checked: the network can be down.
    console.log(`    the real answer: ${await admin.text('#update-card [data-update=title]')} / ${await admin.text('#update-card [data-update=current]')}`);
    const view = {enabled: true, current: '3.12.0', server: '3.13.0', newer: true, result: 'new',
      notes: {vi: 'Gửi cả thư mục. Mạng đứt thì tự gửi tiếp từ chỗ dừng.', en: 'Send whole folders. A transfer that lost the network goes on by itself.'}};
    const answers = {new: view, failed: {...view, newer: false, result: 'failed', notes: {}, server: undefined}, off: {enabled: false, current: '3.12.0'}};
    for (const [name, answer] of Object.entries(answers)) {
      const {identifier} = await admin.call('Page.addScriptToEvaluateOnNewDocument', {source: `{ const real = window.fetch;
        window.fetch = (url, options) => String(url).endsWith('/latest-server-version')
          ? Promise.resolve(new Response(${JSON.stringify(JSON.stringify(answer))})) : real(url, options); }`});
      const shown = `document.getElementById('update-card')?.textContent.includes('3.12.0')`;
      await shoot(admin, `update-${name}-card`, '/#advanced', {wholePage: false, ready: shown, act: page => page.evaluate(`document.getElementById('update-card').scrollIntoView({block: 'center'})`)});
      if (name === 'new') {
        const notice = `!document.getElementById('update-notice').hidden`;
        await shoot(admin, 'update-new-notice', '/', {wholePage: false, ready: notice});
        await admin.click('#update-skip');
        await admin.goto('/#advanced');
        await admin.waitFor(shown);
        same(await admin.evaluate(notice), false, 'the notice after skipping this version');
      }
      await admin.call('Page.removeScriptToEvaluateOnNewDocument', {identifier});
    }
    await admin.look(phone);
  });
  await step('administrator edits, unlocks and deletes', async () => {
    await admin.goto('/#users');
    const row = user => `[...document.querySelectorAll('#users-body tr')].find(tr => tr.cells[0].textContent === ${JSON.stringify(user)})`;
    await admin.waitFor(row('bich.tran'));
    await admin.evaluate(`${row('bich.tran')}.querySelector('.btn').click()`);
    await admin.fill('edit-user-new-username', 'bich.moi');
    await admin.fill('edit-user-enabled', 'false');
    await admin.click('#edit-user-dialog [type=submit]');
    await admin.waitFor(`${row('bich.moi')}?.querySelector('.badge:not(.badge-ok)')`, 'renamed and disabled user');
    // Focused first, as a real press does. The browser gives the focus back to this button.
    await admin.evaluate(`(button => { button.focus(); button.click(); })(${row('bich.moi')}.querySelector('.btn-danger'))`);
    await admin.click('dialog[role=alertdialog] .btn-danger-fill');
    await admin.waitFor(`document.querySelectorAll('#users-body tr').length === 2`, 'two users left');
    same(await focused(admin), 'users', 'focus after deleting');
    await signIn(guest, name, 'wrong');
    await guest.waitFor(`location.search === '?error'`);
    await admin.goto('/#advanced');
    await admin.waitFor(`document.querySelector('#bfa-snapshot-body tr')`, 'the wrong password just typed');
    await admin.fill('unlock-username', name);
    await admin.click('#unlock-user-form [type=submit]');
    await admin.waitFor(`document.querySelector('.toast')`);
    same(await admin.text('.toast'), `Đã mở khóa ${name}.`, 'message');
  });

  const first = await Page.open('first');
  const second = await Page.open('second');
  await step('a user without devices sees what to do', async () => {
    await first.goto('/login');
    await first.look(phone);
    await signIn(first, name, password);
    await first.waitFor(others(0));
    same(await first.text('#status-title'), 'Chưa có thiết bị nào kết nối', 'status');
    same(await first.evaluate(`document.getElementById('main-tabs').hidden`), true, 'administrator tabs hidden');
    same(await first.evaluate(`document.getElementById('add-steps').open`), true, 'how to add a device is open');
    same(await first.evaluate(apart), true, 'the page does not connect by itself');
    await shoot(first, 'home-empty', '/', {ready});
  });
  await step('nobody to send to: the text stays', async () => {
    await signIn(second, name, password);
    await second.waitFor(others(0));
    await first.goto('/');
    await first.waitFor(others(0));
    same(await sendText(first, 'có ai không'), 'warn|có ai không', 'result and text box');
    same(await second.evaluate(apart), true, 'an open page is not a device');
  });
  await step('text travels between two connections of the same user', async () => {
    await openLog(second);
    await first.waitFor(others(1));
    const text = `Xin chào ${trap}`;
    same(await sendText(first, text), 'ok|', 'result and text box');
    await received(second, text);
    same(await second.evaluate(`document.querySelectorAll('#message-log li').length`), 1, 'messages for one text');
    await first.waitFor(apart, 'the page to disconnect after sending');
    same(await second.evaluate(`document.querySelectorAll('#message-log img').length`), 0, 'images made from text');
    same(await admin.evaluate(`document.querySelectorAll('main img').length`), 0, 'images made from user names');
    same((await sendText(first, 'x'.repeat(1100000))).slice(0, 8), 'danger|x', 'result of sending too much');
  });
  await step('dashboard with devices', async () => {
    const third = await Page.open('third');
    await signIn(third, name, password);
    await third.waitFor(others(1));
    await openLog(third);
    await shoot(first, 'home', '/', {ready: others(2)});
    same(await first.evaluate(`document.getElementById('add-steps').open`), false, 'how to add a device is folded once there are some');
    await first.click('#add-steps summary');
    await first.waitFor(`document.querySelector('#add-steps .steps').offsetParent`);
    await first.checkLayout('home-steps-360');
    await shoot(first, 'home-advanced', '/', {ready, act: async page => {
      await openLog(page);
      const text = `Địa chỉ giao hàng: ${page.step}`;
      await sendText(third, text);
      await received(page, text);
    }});
    await shoot(first, 'account-menu', '/', {wholePage: false, ready, act: page => page.click('#account-menu summary')});
    await shoot(first, 'password-dialog', '/', {wholePage: false, ready, act: page => page.click('#change-password-link')});
  });
  await step('disconnecting and connecting again', async () => {
    await first.goto('/');
    await openLog(first);
    same(await first.text('#connection-state'), 'Đã kết nối', 'state of the connection');
    await first.click('#disconnect');
    same(await first.text('#connection-state'), 'Chưa kết nối', 'state after disconnecting');
    await first.click('#connect');
    await first.waitFor(linked);
    await first.click('#advanced-details summary');
    await first.waitFor(apart, 'the page to disconnect after closing the log');
  });
  await step('the devices that are signed in, and signing one out', async () => {
    const lost = await Page.open('lost');
    await lost.call('Emulation.setUserAgentOverride', {userAgent: 'Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36'});
    await signIn(lost, name, password);
    await lost.waitFor(ready);
    await openLog(lost);
    const row = text => `[...document.querySelectorAll('#signed-in-list li')].find(li => li.textContent.includes(${JSON.stringify(text)}))`;
    const show = async (page, rows = `document.querySelectorAll('#signed-in-list li').length >= 4`) => {
      await page.click('#account-menu summary');
      await page.click('#signed-in-link');
      await page.waitFor(rows, 'the list of devices');
    };
    await shoot(first, 'signed-in', '/', {ready, act: page => show(page)});
    await first.look(phone);
    await first.goto('/');
    await first.waitFor(ready);
    await show(first, row('Android'));
    same(await first.evaluate(`document.activeElement.closest('details')?.id`), 'signed-in-details', 'focus after choosing it in the menu');
    same(await first.evaluate(`document.querySelectorAll('#signed-in-list li .badge').length + '|' + document.querySelector('#signed-in-list li').querySelectorAll('button').length`), '1|0', 'this device is marked and has no button');
    same(await first.spokenName(`#signed-in-list li:nth-child(2) button`).then(text => /^Đăng xuất Chrome trên /.test(text)), true, 'name of the button');
    const press = () => first.evaluate(`(button => { button.focus(); button.click(); })(${row('Android')}.querySelector('button'))`);
    await press();
    await sleep(200);
    await first.checkLayout('signed-in-question');
    await first.save('signed-in-question', false);
    await first.click('dialog[role=alertdialog] .btn');
    // A closed question leaves the page a moment later. The next click must not find its button.
    await first.waitFor(`!document.querySelector('dialog[role=alertdialog]')`, 'the question to be gone');
    same(await lost.evaluate(linked), true, 'still there after "no"');
    await press();
    await first.click('dialog[role=alertdialog] .btn-danger-fill');
    await first.waitFor(`!document.getElementById('signed-in-done').hidden && !${row('Android')}`, 'the list without it');
    await first.checkLayout('signed-in-done');
    await first.save('signed-in-done');
    await lost.waitFor(`location.pathname === '/login'`, 'the device to be signed out', 10000);
    same((await lost.text('[role=status]')).length > 0, true, 'a reason on the sign-in page');
    await lost.goto('/');
    await lost.waitFor(`location.pathname === '/login'`);
    await first.click('#signed-in-done button');
    await first.waitFor(`document.getElementById('change-password-dialog').open`);
    await first.click('#change-password-dialog [data-close]');
    same(await second.evaluate(`location.pathname`), '/', 'the others stay signed in');
  });
  await step('changing the password', async () => {
    first.expected.push(/status of 400/);
    const change = async current => {
      await first.fill('change-password-current', current);
      await first.fill('change-password-new', newPassword);
      await first.fill('change-password-confirm', newPassword);
      await first.click('#change-password-dialog [type=submit]');
    };
    await openLog(first);
    await first.click('#account-menu summary');
    await first.click('#change-password-link');
    await first.click('#change-password-dialog [data-close]');
    await sleep(200);
    same(await focused(first), 'menu', 'focus after cancelling');
    await first.click('#change-password-link');
    await change('wrong');
    await first.waitFor(`document.querySelector('#change-password-dialog [data-form-error]').textContent.includes('Mật khẩu hiện tại chưa đúng')`);
    await first.waitFor(linked, 'the log to go on after a refused change');
    // The page's own connection is cut before the answer arrives. It must not call that an ended session.
    await slowAnswer(first, 'PUT');
    await change(password);
    await first.waitFor(`location.pathname === '/login'`);
    same(await first.evaluate('location.search'), '?changed', 'reason shown on the sign-in page');
    same((await first.text('[role=status]')).includes('Đã đổi mật khẩu'), true, 'message after the change');
    // The other signed-in pages notice by themselves that their session ended.
    await second.waitFor(`location.pathname === '/login'`, 'the second page to be signed out');
    await signIn(first, name, newPassword);
    await first.waitFor(ready);
    await openLog(first);
    await slowAnswer(first, 'DELETE');
    await first.click('#logout-all-devices-link');
    await first.click('dialog[role=alertdialog] .btn-danger-fill');
    await first.waitFor(`location.pathname === '/login'`);
    same(await first.evaluate('location.search'), '?everywhere', 'reason shown on the sign-in page');
    await signIn(first, name, newPassword);
    await first.waitFor(ready);
  });
  await step('an account with a key of its own', () => ownKey(first, admin, name, newPassword));
  await step('changing the username', () => renameAdmin(admin));
  await step('signing out', async () => {
    await first.click('#logout-link');
    await first.waitFor(`location.pathname === '/logout'`);
    await first.click('form [type=submit]');
    await first.waitFor(`location.pathname + location.search === '/login?logout'`);
  });
}

/** docs/v1/KEYS.md, section 9. Moving is for the apps. Here the page's own parts do it, with a key that nobody needs. */
async function ownKey(page, admin, name, password) {
  const [second, third] = ['Mat-Khau-Thu-Ba-2026', 'mật khẩu thứ tư'];
  same(await page.evaluate(`(async () => {
    const {newPassword: proof, ...settings} = await ClipCascadeKeys.newPasswordFields(${JSON.stringify(second)}, 2);
    const random = length => ClipCascadeKeys.toB64u(crypto.getRandomValues(new Uint8Array(length)));
    await ClipCascadeApi.send('POST', '/account-key/move', {currentPassword: sha3_512(${JSON.stringify(password)}), proof, ...settings, keyId: random(8), wrapped: random(60)});
    return JSON.stringify(await ClipCascadeApi.getJson('/account-protection')).slice(0, 7);
  })()`), '{"v":2,', 'the account after moving');
  await shoot(page, 'home-own-key', '/', {ready: `${ready} && !document.getElementById('send-unavailable').hidden`,
    act: page => page.evaluate(`document.getElementById('advanced-details').open = true`)});
  same(await page.evaluate(`['send-form', 'log-field', 'status-note', 'send-share'].filter(id => !document.getElementById(id).hidden).join()`), '', 'what this account must not see');
  same(await page.evaluate(apart), true, 'the page does not connect for a log that is hidden');

  page.expected.push(/status of 403/);
  await page.look(phone);
  await page.goto('/');
  await page.waitFor(ready);
  await page.click('#change-password-link');
  const change = async (current, next) => {
    for (const [id, value] of [['current', current], ['new', next], ['confirm', next]]) await page.fill(`change-password-${id}`, value);
    await page.click('#change-password-dialog [type=submit]');
  };
  await change(second, second);
  same(await page.text('#change-password-dialog .field-error:not([hidden])'), 'Hãy chọn mật khẩu khác với mật khẩu hiện tại.', 'the same password again');
  await change('wrong', third);
  await page.waitFor(`document.querySelector('#change-password-dialog [data-form-error]').textContent.includes('Mật khẩu hiện tại chưa đúng')`);
  await change(second, third);
  await page.waitFor(`location.pathname + location.search === '/login?changed'`);
  await signIn(page, name, second);
  await page.waitFor(`location.search === '?error'`);
  await signIn(page, name, third);
  await page.waitFor(ready);

  // On http:// addresses other than localhost browsers offer no crypto.subtle.
  const {identifier} = await page.call('Page.addScriptToEvaluateOnNewDocument', {source: `Object.defineProperty(Crypto.prototype, 'subtle', {get: () => undefined})`});
  await signIn(page, name, third);
  same(await page.evaluate('typeof crypto.subtle'), 'undefined', 'crypto.subtle');
  await page.waitFor(ready, 'signing in without crypto.subtle', 60000);
  await page.call('Page.removeScriptToEvaluateOnNewDocument', {identifier});

  await admin.goto('/#users');
  const row = `[...document.querySelectorAll('#users-body tr')].find(tr => tr.cells[0].textContent === ${JSON.stringify(name)})`;
  await admin.waitFor(row);
  await admin.evaluate(`${row}.querySelector('.btn').click()`);
  for (const id of ['edit-user-new-password', 'edit-user-confirm-password']) await admin.fill(id, second);
  await admin.click('#edit-user-dialog [type=submit]');
  await admin.waitFor(`document.querySelector('.toast')?.textContent === 'Đã lưu.'`);
  await page.waitFor(`location.pathname === '/login'`, 'the user to be signed out');
  await signIn(page, name, second);
  await page.waitFor(`${ready} && !document.getElementById('send-unavailable').hidden`);
}

async function renameAdmin(admin) {
  await admin.goto('/');
  await admin.waitFor(ready);
  await openLog(admin);
  await slowAnswer(admin, 'PUT');
  await admin.click('#change-username-link');
  await admin.fill('change-username-new', 'quan.tri');
  await admin.click('#change-username-dialog [type=submit]');
  await admin.waitFor(`location.pathname === '/login'`);
  same(await admin.evaluate('location.search'), '?renamed', 'reason shown on the sign-in page');
}

async function mainP2P() {
  await share.whenSwitchedOff();
  await links.whenSwitchedOff();
  const [first, second] = [await Page.open('first'), await Page.open('second')];
  await step('text travels directly between two connections (P2P)', async () => {
    for (const page of [first, second]) {
      await signIn(page, 'admin', adminPassword);
      await page.waitFor(others(0));
    }
    same(await sendText(first, 'Một mình'), 'warn|Một mình', 'result with nobody else');
    await openLog(second);
    same(await second.text('#max-message-size'), 'No server limit', 'size limit');
    await first.waitFor(apart);
    await first.waitFor(others(1));
    same(await sendText(first, 'Trực tiếp'), 'ok|', 'result and text box');
    await received(second, 'Trực tiếp');
    const long = 'Dài '.repeat(20000);
    same(await sendText(first, long), 'ok|', 'result of a long text');
    await second.waitFor(`document.querySelector('#message-log li').textContent.includes('7 of 7 parts')`, 'one row for all parts');
    same(await second.evaluate(`document.querySelectorAll('#message-log li').length`), 2, 'messages for two texts');
    await first.waitFor(apart);
  });
  await step('a page over the connection limit says so and keeps the text (P2P)', async () => {
    const third = await Page.open('third');
    await signIn(third, 'admin', adminPassword);
    await third.waitFor(others(1));
    await openLog(third);
    same(await sendText(first, 'Hết chỗ'), 'danger|Hết chỗ', 'result and text box');
    same((await first.text('#send-result')).includes('accepts no more connections'), true, 'the reason');
  });
}

try {
  await (process.env.P2P === 'true' ? mainP2P() : process.env.SHARE === 'true' ? share.run(['admin', adminPassword])
    : process.env.LINKS === 'true' ? links.run(['admin', adminPassword]) : main());
} catch (error) {
  problems.push(error.stack || String(error));
}
closing = true;
chrome.kill();
if (problems.length) {
  console.error(`\n${problems.length} problem(s):\n- ${[...new Set(problems)].join('\n- ')}`);
  process.exit(1);
}
console.log(`\nAll ${passed.length} browser checks passed.`);
process.exit(0);
