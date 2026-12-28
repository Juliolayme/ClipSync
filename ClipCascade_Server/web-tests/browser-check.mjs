/*
 * Opens every web page of a running server in Chrome, uses the main features, and saves screenshots
 * in both languages and themes at phone and desktop width. Fails on any script error, sideways
 * scrolling or cut-off button text. Needs only Node and an installed Chrome:
 *
 *   BASE_URL=http://localhost:8080 ADMIN_PASSWORD=... node browser-check.mjs <output folder>
 *
 * The server must have an empty database and CC_SIGNUP_ENABLED=true. With P2P=true it only checks
 * that text travels directly between two pages, for a server started with CC_P2P_ENABLED=true.
 */
import {spawn} from 'node:child_process';
import {mkdirSync, mkdtempSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';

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
    waiting.set(++nextId, {resolve, reject, method});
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
    pages.set(page.session, page);
    for (const domain of ['Page', 'Runtime', 'Log']) await page.call(`${domain}.enable`);
    return page;
  }
  call(method, params) { return call(method, params, this.session); }
  onEvent({method, params}) {
    let text = null;
    if (method === 'Page.loadEventFired') this.loads = (this.loads || 0) + 1;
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
  async waitFor(expression, what = expression) {
    for (const end = Date.now() + 15000; Date.now() < end; await sleep(100)) {
      try { if (await this.evaluate(`document.readyState === 'complete' && Boolean(${expression})`)) return; } catch (error) { /* The page may be changing. */ }
    }
    const text = await this.evaluate('location.href + "\\n" + document.body.innerText.slice(0, 1500)').catch(String);
    await this.save('failed').catch(() => {});
    throw new Error(`${this.name} waited too long for: ${what}\n${text}`);
  }
  async goto(address) {
    this.step = address;
    await this.call('Page.navigate', {url: 'about:blank'});
    const before = this.loads || 0;
    await this.call('Page.navigate', {url: base + address});
    for (const end = Date.now() + 20000; (this.loads || 0) <= before; await sleep(50)) {
      if (Date.now() > end) throw new Error(`${address} did not load`);
    }
    await this.waitFor(`location.href !== 'about:blank' && document.readyState === 'complete'`);
  }
  async look({language, theme, width}) {
    await this.call('Emulation.setDeviceMetricsOverride', {width, height: width < 700 ? 844 : 860, deviceScaleFactor: 1, mobile: width < 700});
    await this.evaluate(`localStorage.setItem('clipcascade-language', '${language}'); localStorage.setItem('clipcascade-theme', '${theme}')`);
  }
  fill(id, value) {
    return this.evaluate(`(() => { const input = document.getElementById(${JSON.stringify(id)}); input.value = ${JSON.stringify(value)};
      input.dispatchEvent(new Event('input', {bubbles: true})); })()`);
  }
  click(selector) { return this.evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`); }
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
    await page.checkLayout(label);
    await page.save(label, wholePage);
  }
  // Another size, checked without a picture.
  await page.look({language: 'vi', theme: 'light', width: 360});
  await page.goto(address);
  if (ready) await page.waitFor(ready);
  await page.checkLayout(`${name}-360`);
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
const connected = `document.getElementById('status-card').dataset.tone && window.ClipCascadeSync.state.phase === 'connected' && window.ClipCascadeSync.state.others !== null`;
const others = count => `window.ClipCascadeSync.state.others === ${count}`;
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
    await shoot(guest, 'logout', '/logout');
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
  });
  await step('wrong password is explained', async () => {
    await signIn(guest, 'admin', 'wrong');
    await guest.waitFor(`location.search === '?error'`);
    same(await guest.text('[role=alert]').then(text => text.includes('Sai tên đăng nhập hoặc mật khẩu')), true, 'Vietnamese message');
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
    await admin.waitFor(connected);
    await admin.evaluate(`location.hash = '#users'`);
    await admin.waitFor(`!document.querySelector('#users-table .empty').hidden`);
    for (const user of [name, trap, 'bich.tran']) {
      await admin.click('#add-user');
      await admin.fill('add-username-input', user);
      await admin.fill('add-password-input', password);
      await admin.click('#add-user-dialog [type=submit]');
      await admin.waitFor(`[...document.querySelectorAll('#users-body td:first-child')].some(td => td.textContent === ${JSON.stringify(user)})`, `row of ${user}`);
    }
    admin.expected.push(/status of 400/);
    await admin.click('#add-user');
    await admin.fill('add-username-input', name);
    await admin.fill('add-password-input', password);
    await admin.click('#add-user-dialog [type=submit]');
    await admin.waitFor(`!document.querySelector('#add-user-dialog [data-form-error]').hidden`, 'message about the taken name');
    await admin.click('#add-user-dialog [data-close]');
    await admin.waitFor(`document.getElementById('add-password-input').value === ''`, 'the password to be cleared with the dialog');
  });
  await step('administrator pages', async () => {
    await shoot(admin, 'users', '/#users', {ready: `document.querySelectorAll('#users-body tr').length === 3`});
    await shoot(admin, 'user-edit', '/#users', {wholePage: false, ready: `document.querySelector('#users-body .btn')`, act: page => page.click('#users-body .btn')});
    await shoot(admin, 'user-delete', '/#users', {wholePage: false, ready: `document.querySelector('#users-body .btn-danger')`, act: page => page.click('#users-body .btn-danger')});
    await shoot(admin, 'server', '/#advanced', {ready: `document.querySelectorAll('#user-details-body tr').length >= 3 && document.getElementById('websocket-stats-output')?.textContent && document.getElementById('server-time-output').textContent`});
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
    await admin.evaluate(`${row('bich.moi')}.querySelector('.btn-danger').click()`);
    await admin.click('dialog[role=alertdialog] .btn-danger-fill');
    await admin.waitFor(`document.querySelectorAll('#users-body tr').length === 2`, 'two users left');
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
    await first.waitFor(`${connected} && ${others(0)}`);
    same(await first.text('#status-title'), 'Chưa có thiết bị nào kết nối', 'status');
    same(await first.evaluate(`document.getElementById('main-tabs').hidden`), true, 'administrator tabs hidden');
    await shoot(first, 'home-empty', '/', {ready: connected});
  });
  await step('text travels between two connections of the same user', async () => {
    await signIn(second, name, password);
    await second.waitFor(`${connected} && ${others(1)}`);
    await first.goto('/');
    await first.waitFor(`${connected} && ${others(1)}`);
    const text = `Xin chào ${trap}`;
    await first.fill('ws_text', text);
    await first.click('#send');
    await second.waitFor(`document.querySelector('#message-log pre')?.textContent === ${JSON.stringify(text)}`, 'the sent text');
    await first.waitFor(`document.getElementById('send-result').classList.contains('notice-ok')`);
    same(await second.evaluate(`document.querySelectorAll('#message-log img').length`), 0, 'images made from text');
    same(await admin.evaluate(`document.querySelectorAll('main img').length`), 0, 'images made from user names');
    await first.fill('ws_text', 'x'.repeat(1100000));
    await first.click('#send');
    await first.waitFor(`document.getElementById('send-result').classList.contains('notice-danger')`, 'message about the size');
  });
  await step('dashboard with devices', async () => {
    const third = await Page.open('third');
    await signIn(third, name, password);
    await third.waitFor(`${connected} && ${others(2)}`);
    await shoot(first, 'home', '/', {ready: `${connected} && ${others(2)}`});
    await shoot(first, 'home-advanced', '/', {ready: connected, act: async page => {
      await page.click('#advanced-details summary');
      const before = await page.evaluate(`document.querySelectorAll('#message-log li').length`);
      await third.fill('ws_text', 'Địa chỉ giao hàng: 12 Nguyễn Trãi, Hà Nội');
      await third.click('#send');
      await page.waitFor(`document.querySelectorAll('#message-log li').length > ${before}`);
    }});
    await shoot(first, 'account-menu', '/', {wholePage: false, ready: connected, act: page => page.click('#account-menu summary')});
    await shoot(first, 'password-dialog', '/', {wholePage: false, ready: connected, act: page => page.click('#change-password-link')});
  });
  await step('disconnecting and connecting again', async () => {
    await first.goto('/');
    await first.waitFor(connected);
    await first.evaluate(`document.getElementById('disconnect').click()`);
    same(await first.evaluate(`document.getElementById('status-card').dataset.tone`), 'off', 'status after disconnecting');
    await first.click('#status-action');
    await first.waitFor(connected);
  });
  await step('changing the password', async () => {
    first.expected.push(/status of 400/);
    const change = async current => {
      await first.fill('change-password-current', current);
      await first.fill('change-password-new', newPassword);
      await first.fill('change-password-confirm', newPassword);
      await first.click('#change-password-dialog [type=submit]');
    };
    await first.click('#change-password-link');
    await change('wrong');
    await first.waitFor(`document.querySelector('#change-password-dialog [data-form-error]').textContent.includes('Mật khẩu hiện tại chưa đúng')`);
    await change(password);
    await first.waitFor(`location.pathname + location.search === '/login?changed'`);
    same((await first.text('[role=status]')).includes('Đã đổi mật khẩu'), true, 'message after the change');
    // The other signed-in pages notice by themselves that their session ended.
    await second.waitFor(`location.pathname === '/login'`, 'the second page to be signed out');
    await signIn(first, name, newPassword);
    await first.waitFor(connected);
    await first.click('#logout-all-devices-link');
    await first.click('dialog[role=alertdialog] .btn-danger-fill');
    await first.waitFor(`location.pathname + location.search === '/login?everywhere'`);
    await signIn(first, name, newPassword);
    await first.waitFor(connected);
  });
  await step('signing out', async () => {
    await first.click('#logout-link');
    await first.waitFor(`location.pathname === '/logout'`);
    await first.click('form [type=submit]');
    await first.waitFor(`location.pathname + location.search === '/login?logout'`);
  });
}

async function mainP2P() {
  const [first, second] = [await Page.open('first'), await Page.open('second')];
  await step('text travels directly between two connections (P2P)', async () => {
    for (const page of [first, second]) {
      await signIn(page, 'admin', adminPassword);
      await page.waitFor(connected);
    }
    for (const page of [first, second]) await page.waitFor(others(1));
    same(await first.text('#max-message-size'), 'No server limit', 'size limit');
    // The page does not say when the direct channel opens, so keep sending until one arrives.
    await first.evaluate(`window.trySend = setInterval(() => window.ClipCascadeSync.sendText('Trực tiếp'), 500); 1`);
    await second.waitFor(`document.querySelector('#message-log pre')?.textContent === 'Trực tiếp'`, 'the sent text');
    await first.evaluate(`clearInterval(window.trySend)`);
  });
}

try {
  await (process.env.P2P === 'true' ? mainP2P() : main());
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
