// Run with: node --test ClipCascade_Server/web-tests/updates.test.mjs
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {settle} from './load-scripts.mjs';
import {readPage, Target} from './small-dom.mjs';

const resources = path.join(path.dirname(fileURLToPath(import.meta.url)), '../ClipCascade_Backend/src/main/resources');
const DAY = 24 * 60 * 60 * 1000;
const NEW = {enabled: true, current: '3.12.0', result: 'new', newer: true, server: '3.13.0', notes: {vi: 'Gửi cả thư mục.', en: 'Send whole folders.'}};
const LATEST = {enabled: true, current: '3.12.0', result: 'latest', newer: false, server: '3.12.0', notes: {}};

/** The administrator's page, with its Server page open. answers are given one after another. */
async function open(answers, {kept = new Map(), now = Date.now(), card = true} = {}) {
  const document = readPage(path.join(resources, 'static/index.html'));
  if (card) document.getElementById('advanced-tools').append(...readPage(path.join(resources, 'templates/advance.html')).documentElement.childNodes);
  document.getElementById('advanced-view').hidden = false;
  const page = {document, asked: [], now, kept};
  const answer = async (...question) => {
    page.asked.push(question.slice(0, 2).join(' '));
    const next = answers.length > 1 ? answers.shift() : answers[0];
    if (next instanceof Error) throw next;
    return typeof next === 'function' ? next() : next;
  };
  const window = Object.assign(new Target(), {navigator: {language: 'vi'}, ClipCascadeApi: {getJson: url => answer('GET', url), send: answer}});
  const globals = {
    window, document, navigator: window.navigator, console: {warn() {}}, module: undefined, globalThis: window, setTimeout: run => setImmediate(run),
    CustomEvent: class { constructor(type) { this.type = type; } },
    localStorage: {getItem: key => page.kept.get(key) ?? null, setItem: (key, value) => { if (page.full) throw new Error('full'); page.kept.set(key, value); }},
    Date: class extends Date { static now() { return page.now; } },
  };
  for (const name of ['strings.js', 'i18n.js', 'updates.js']) {
    new Function(...Object.keys(globals), readFileSync(path.join(resources, 'static/assets/js', name), 'utf8'))(...Object.values(globals));
  }
  document.fire('DOMContentLoaded');
  page.byId = id => document.getElementById(id);
  page.parts = id => Object.fromEntries(['title', 'current', 'note'].map(part => [part, page.byId(id).querySelector(`[data-update=${part}]`).textContent]));
  page.i18n = window.ClipCascadeI18n;
  window.ClipCascadeUpdates.start();
  await settle();
  if (card) window.ClipCascadeUpdates.showCard();
  return page;
}

test('a newer version is shown on top of the page and on the Server page', async () => {
  const page = await open([NEW]);
  assert.deepEqual(page.asked, ['GET /admin/latest-server-version']);
  for (const place of ['update-notice', 'update-card']) {
    assert.equal(page.byId(place).hidden, false);
    const {title, current, note} = page.parts(place);
    assert.equal(title, 'Đã có ClipCascade 3.13.0');
    assert.match(current, /3\.12\.0/);
    assert.equal(note, 'Gửi cả thư mục.');
    const link = page.byId(place).querySelector('a');
    assert.equal(link.href, 'https://github.com/Juliolayme/ClipSync/releases/latest');
    assert.equal(link.hidden, false);
  }
  page.i18n.setLanguage('en');
  assert.equal(page.parts('update-notice').note, 'Send whole folders.');
});

test('the note is text, whatever is in it', async () => {
  const page = await open([{...NEW, notes: {en: '<img src=x onerror=alert(1)>'}}]);
  assert.equal(page.parts('update-notice').note, '<img src=x onerror=alert(1)>');
  assert.equal(page.byId('update-notice').querySelectorAll('img').length, 0);
});

test('no notice without a newer version, and the card says why', async () => {
  for (const [answer, title] of [
    [LATEST, 'Máy chủ đang dùng bản mới nhất'], [{enabled: true, current: '3.12.0', result: 'failed', newer: false}, 'Không kiểm tra được'],
    [new Error('down'), 'Không kiểm tra được'], [{enabled: false, current: '3.12.0'}, 'Máy chủ này không tìm bản mới'],
  ]) {
    const page = await open([answer]);
    assert.equal(page.byId('update-notice').hidden, true, title);
    assert.equal(page.parts('update-card').title, title);
    assert.equal(page.byId('update-card').querySelector('a').hidden, true);
    assert.equal(page.byId('update-check').hidden, answer.enabled === false);
  }
});

test('"later" and "skip" are remembered after the page is opened again', async () => {
  const first = await open([NEW]);
  first.byId('update-later').click();
  assert.equal(first.byId('update-notice').hidden, true);
  assert.equal(first.parts('update-card').title, 'Đã có ClipCascade 3.13.0', 'the Server page goes on saying it');
  const {kept, now} = first;
  assert.equal((await open([NEW], {kept, now: now + DAY - 1000})).byId('update-notice').hidden, true);
  assert.equal((await open([NEW], {kept, now: now - 3 * DAY})).byId('update-notice').hidden, false, 'a clock that was wrong');
  const again = await open([NEW], {kept, now: now + DAY + 1000});
  assert.equal(again.byId('update-notice').hidden, false);
  again.byId('update-skip').click();
  assert.equal((await open([NEW], {kept, now: now + 90 * DAY})).byId('update-notice').hidden, true);
  assert.equal((await open([{...NEW, server: '3.14.0'}], {kept})).byId('update-notice').hidden, false);
});

test('a storage with anything in it, or none', async () => {
  for (const saved of ['', '{', 'null', '5', '[]', '{"version":"3.13.0","kind":7}', '{"version":"3.13.0","kind":"later","until":"x"}']) {
    assert.equal((await open([NEW], {kept: new Map([['clipcascade-update', saved]])})).byId('update-notice').hidden, false, saved);
  }
  const page = await open([NEW]);
  page.full = true;
  page.byId('update-skip').click();
  assert.equal(page.byId('update-notice').hidden, true);
});

test('checking now', async () => {
  let reply;
  const page = await open([LATEST, () => new Promise(resolve => { reply = resolve; })]);
  page.byId('update-check').click();
  await settle();
  assert.deepEqual(page.asked[1], 'POST /admin/latest-server-version');
  assert.equal(page.parts('update-card').title, 'Đang kiểm tra…');
  assert.equal(page.byId('update-check').disabled, true);
  reply({...NEW, result: 'failed'});
  await settle();
  assert.equal(page.parts('update-card').title, 'Đã có ClipCascade 3.13.0', 'found before, and the network is gone now');
  assert.equal(page.byId('update-check').disabled, false);
});

test('while somebody else asks, the page asks this server a few more times', async () => {
  const busy = {enabled: true, current: '3.12.0', result: 'checking', newer: false};
  const page = await open([busy, busy, NEW]);
  for (let i = 0; i < 10; i++) await settle();
  assert.equal(page.asked.length, 3);
  assert.equal(page.byId('update-notice').hidden, false);
  const stuck = await open([busy]);
  for (let i = 0; i < 20; i++) await settle();
  assert.equal(stuck.asked.length, 7);
  assert.equal(stuck.parts('update-card').title, 'Không kiểm tra được');
});

test('the notice works before the Server page was opened', async () => {
  const page = await open([NEW], {card: false});
  assert.equal(page.byId('update-notice').hidden, false);
  page.byId('update-skip').click();
  assert.equal(page.byId('update-notice').hidden, true);
});
