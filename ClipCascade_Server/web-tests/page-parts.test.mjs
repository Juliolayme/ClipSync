// Run with: node --test ClipCascade_Server/web-tests/page-parts.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import {loadScripts, pass, settle} from './load-scripts.mjs';

/* ---- api.js ---- */

function api(respond) {
  return loadScripts(['api.js'], {fetch: async (url, options) => {
    const {status = 200, body = '{}', redirectedTo} = respond(url, options);
    return {ok: status < 400, status, redirected: Boolean(redirectedTo), url: `http://server.test${redirectedTo || url}`,
      text: async () => body, json: async () => JSON.parse(body)};
  }}).ClipCascadeApi;
}
const outcome = async promise => {
  let result = 'pending';
  promise.then(value => { result = ['ok', value]; }, error => { result = ['error', error]; });
  await settle();
  return result;
};

test('an ended session is told to the page, and no caller can call it a connection problem', async () => {
  const endings = {
    'sent to the sign-in page': {redirectedTo: '/login'}, 'told so': {redirectedTo: '/login?expired'},
    'refused': {status: 401}, 'sign-in page of a proxy': {body: '<!DOCTYPE html>'},
  };
  for (const [name, answer] of Object.entries(endings)) {
    const {getPage, getJson, whenSessionEnds} = api(() => answer);
    let ended = 0;
    whenSessionEnds(() => ended++);
    assert.equal(await outcome(getPage('/admin/users/page', {page: 0})), 'pending', name);
    assert.equal(ended, 1, name);
    assert.equal(await outcome(getJson('/whoami')), 'pending', name);
  }
});

test("the server's own word for a refusal reaches the caller", async () => {
  for (const [body, reason, minutes] of [['{"reason":"wait","minutes":3}', 'wait', 3], ['{"reason":"moved"}', 'moved', undefined],
    ['Current password is incorrect', null, undefined], ['', null, undefined], ['null', null, undefined]]) {
    const [, error] = await outcome(api(url => (url === '/csrf-token' ? {} : {status: 400, body})).send('PUT', '/update-password', {}));
    assert.deepEqual([error.reason, error.minutes, error.text], [reason, minutes, body]);
  }
});

test('a changed session is noticed while asking for the token too', async () => {
  const {send, whenSessionEnds} = api(() => ({redirectedTo: '/login'}));
  let ended = 0;
  whenSessionEnds(() => ended++);
  assert.equal(await outcome(send('DELETE', '/admin/delete-user', {username: 'x'})), 'pending');
  assert.equal(ended, 1);
});

test('a caller can ask to handle the end itself, and other failures still reach everyone', async () => {
  const {send, getJson, whenSessionEnds} = api(url => url === '/csrf-token' ? {body: '{"token":"t"}'} : url === '/gone' ? {redirectedTo: '/login'} : {status: 400, body: 'no'});
  whenSessionEnds(() => assert.fail('not asked'));
  const [kind, error] = await outcome(send('PUT', '/gone', {}, {throwWhenEnded: true}));
  assert.deepEqual([kind, error.sessionEnded], ['error', true]);
  const [, refused] = await outcome(getJson('/bad'));
  assert.deepEqual([refused.status, refused.text, refused.sessionEnded], [400, 'no', false]);
});

/* ---- devices.js ---- */

function devices(t, answer) {
  t.mock.timers.enable({apis: ['setTimeout', 'Date']});
  t.mock.method(console, 'warn', () => {});
  const world = {asked: [], shown: [], hidden: false};
  const document = {get hidden() { return world.hidden; }, addEventListener(name, run) { world[name] = run; }};
  world.devices = loadScripts(['devices.js'], {document, window: {ClipCascadeApi: {getJson: async url => {
    world.asked.push([url, Date.now()]);
    return answer(world.asked.length);
  }}}}).ClipCascadeDevices;
  world.devices.listen(state => world.shown.push([state.phase, state.count]));
  world.pass = ms => pass(t.mock.timers, ms);
  return world;
}

test('the number of devices is asked every 10 seconds, and only while the page is visible', async t => {
  const world = devices(t, number => ({count: number}));
  world.devices.start();
  await world.pass(25000);
  assert.deepEqual(world.asked.map(([url]) => url), Array(3).fill('/connected-devices'));
  assert.deepEqual(world.shown.at(-1), ['ready', 3]);
  world.hidden = true;
  await world.pass(60000);
  assert.equal(world.asked.length, 3);
  world.hidden = false;
  world.visibilitychange();
  await world.pass(0);
  assert.deepEqual(world.shown.at(-1), ['ready', 4]);
});

test('without an answer the page asks less and less often, then goes on as before', async t => {
  let down = true;
  const world = devices(t, () => { if (down) throw new Error('down'); return {count: 2}; });
  world.devices.start();
  await world.pass(32000);
  const pauses = world.asked.slice(1).map(([, time], index) => Math.round((time - world.asked[index][1]) / 1000));
  assert.deepEqual(pauses, [1, 2, 4, 8, 16]);
  assert.equal(world.devices.state.phase, 'retrying');
  down = false;
  await world.pass(31000);
  assert.deepEqual(world.shown.at(-1), ['ready', 2]);
});

test('an answer that arrives after stopping is ignored', async t => {
  let reply;
  const world = devices(t, () => new Promise(resolve => { reply = resolve; }));
  world.devices.start();
  await settle();
  world.devices.stop();
  reply({count: 5});
  await world.pass(60000);
  assert.equal(world.asked.length, 1);
  assert.deepEqual(world.shown.at(-1), ['stopped', null]);
});

/* ---- message-log.js ---- */

class Node {
  constructor(tag, attributes = {}, children = []) { Object.assign(this, {tag, attributes, children: children.filter(Boolean), parent: null}); this.own(); }
  own() { for (const child of this.children) if (child instanceof Node) child.parent = this; }
  prepend(node) { this.children.unshift(node); this.own(); }
  remove() { this.parent.children.splice(this.parent.children.indexOf(this), 1); }
  replaceWith(node) { this.parent.children[this.parent.children.indexOf(this)] = node; node.parent = this.parent; }
  replaceChildren(...nodes) { this.children = nodes; this.own(); }
  addEventListener(name, run) { this[name] = run; }
  set textContent(text) { this.children = [text]; }
  get textContent() { return this.children.map(child => child instanceof Node ? child.textContent : child).join(' '); }
  find(tag) { return this.tag === tag ? [this] : this.children.flatMap(child => child instanceof Node ? child.find(tag) : []); }
}
function messageLog() {
  const world = {rows: 0, parsed: 0, copied: []};
  const [list, empty, clear] = ['ul', 'p', 'button'].map(tag => new Node(tag));
  const el = (tag, attributes, ...children) => { if (tag === 'li') world.rows++; return new Node(tag, attributes, children); };
  const JSONSpy = {stringify: JSON.stringify, parse: text => { world.parsed++; return JSON.parse(text); }};
  const window = loadScripts(['message-log.js'], {JSON: JSONSpy, window: {
    ClipCascadeI18n: {t: (key, vars) => key + (vars ? JSON.stringify(vars) : ''), locale: 'vi-VN'},
    ClipCascadeUI: {el, icon: name => new Node('svg', {name}), toast() {}, copyText: text => world.copied.push(text), downloadBlob() {}},
  }});
  return Object.assign(world, {list, empty, clear, log: window.ClipCascadeLog.createMessageLog({list, empty, clear})});
}

test('each item is examined and built once, and only the last 50 are kept', () => {
  const world = messageLog();
  const secret = JSON.stringify({nonce: 'n', ciphertext: 'c', tag: 't'});
  for (let i = 0; i < 60; i++) world.log.add({payload: i === 59 ? secret : `mục ${i}`, type: 'text'}, false);
  assert.equal(world.rows, 60);
  assert.equal(world.parsed, 1);
  assert.equal(world.list.children.length, 50);
  assert.match(world.list.children[0].textContent, /adv\.encrypted/);
  assert.match(world.list.children[1].textContent, /mục 58/);
  assert.equal(world.empty.hidden, true);
  world.clear.click();
  assert.equal(world.list.children.length, 0);
  assert.equal(world.empty.hidden, false);
});

test('old large items lose their content but keep their beginning', () => {
  const world = messageLog();
  const large = letter => letter.repeat(3 * 1024 * 1024);
  world.log.add({payload: large('a'), type: 'image'}, false);
  world.log.add({payload: large('b'), type: 'image'}, false);
  const [newer, older] = world.list.children;
  assert.equal(newer.find('button').length, 2);
  newer.find('button')[0].attributes.onclick();
  assert.equal(world.copied[0].length, 3 * 1024 * 1024);
  assert.equal(older.find('button').length, 0);
  assert.match(older.textContent, /adv\.notKept/);
  assert.equal(older.find('pre')[0].textContent, `${'a'.repeat(2000)}…`);
  world.log.add({payload: large('c') + large('c'), type: 'image'}, false);
  assert.equal(world.list.find('button').length, 0);
});

test('the parts of a large item share one row', () => {
  const world = messageLog();
  for (let index = 0; index < 300; index++) {
    world.log.add({payload: '', type: 'image', metadata: {isFragmented: true, id: 'x', index, totalFragments: 300}}, false);
    if (index === 100) world.log.add({payload: 'xen giữa', type: 'text'}, false);
  }
  world.log.add({payload: '', type: 'image', metadata: {isFragmented: true, id: 'y', index: 0, totalFragments: 2}}, false);
  assert.equal(world.rows, 3);
  assert.match(world.list.children[2].textContent, /adv\.parts\{"count":300,"total":300\}/);
  assert.equal(world.list.children[2].find('button').length, 0);
});
