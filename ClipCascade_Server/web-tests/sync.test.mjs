// Run with: node --test ClipCascade_Server/web-tests/sync.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import {loadScripts, pass, settle} from './load-scripts.mjs';

/** The page's connection to a server that only exists here. mode is P2S or P2P. */
function open(t, {mode = 'P2S', others = 1, refuse = false, limits = [], silentPeers = 0, clipSize = 1} = {}) {
  t.mock.timers.enable({apis: ['setTimeout', 'setInterval', 'Date']});
  t.mock.method(console, 'warn', () => {});
  const world = {sent: [], sockets: 0, attempts: [], received: [], states: [], peers: {}, clients: []};
  const answers = {
    '/whoami': {username: 'an'}, '/server-mode': {mode}, '/stun-url': {url: ''}, '/max-message-size': {maxmessagesize: clipSize},
  };
  const recipients = () => ({
    _cc_control: 'relay-recipients', version: 1, epoch: 'e', revision: Date.now(), format: 'ccb1',
    recipients: Array.from({length: others + 1}, (_, index) => ({id: `s${index}`, binary: true})),
  });
  world.message = body => ({headers: {}, body: JSON.stringify(body)});

  class Client {
    constructor(options) { Object.assign(this, options); world.clients.push(this); }
    activate() {
      world.attempts.push(Date.now());
      this.connected = true;
      queueMicrotask(() => {
        this.onConnect();
        if (refuse) { this.connected = false; this.onWebSocketClose(); }
      });
    }
    deactivate() { this.connected = false; }
    subscribe(_, handler) { this.receive = handler; if (!world.quiet) handler(world.message(recipients())); }
    publish(frame) { world.sent.push(frame); }
  }
  class WebSocket {
    static OPEN = 1;
    constructor() {
      world.attempts.push(Date.now());
      this.readyState = 1;
      world.socket = this;
      queueMicrotask(() => {
        this.onopen?.();
        if (refuse) return this.onclose({code: 1008});
        this.say({type: 'ASSIGNED_ID', peerId: 'a-me'});
        this.say({type: 'PEER_LIST', peers: ['a-me', ...Array.from({length: others}, (_, index) => `peer${index}`)]});
      });
    }
    say(message) { this.onmessage({data: JSON.stringify(message)}); }
    send() {}
    close() {}
  }
  class RTCPeerConnection {
    constructor() { this.index = Object.keys(world.peers).length; this.signalingState = 'stable'; this.connectionState = 'new'; }
    createDataChannel() {
      const channel = {readyState: 'connecting', bufferedAmount: 0, frames: [], close() {}, send(data) { if (this.broken) throw new Error('broken'); this.frames.push(data); }};
      const index = this.index;
      world.peers[index] = channel;
      if (index >= others - silentPeers) return channel;
      setTimeout(() => {
        channel.readyState = 'open';
        channel.onopen?.();
        channel.onmessage?.({data: JSON.stringify({_cc_keepalive: true, capabilities: {version: 1, transferFormats: ['ccb1'], receiveLimitBytes: limits[index] ?? null}})});
      }, 700);
      return channel;
    }
    async createOffer() { return {}; }
    async setLocalDescription() {}
    close() {}
  }
  const window = loadScripts(['sync.js'], {
    window: {ClipCascadeApi: {getJson: async url => answers[url]}},
    StompJs: {Client}, WebSocket, RTCPeerConnection, fetch: async () => { throw new Error('no network'); },
  });
  world.sync = window.ClipCascadeSync;
  world.sync.listen({
    onState: state => world.states.push(state.phase), onMessage: message => world.received.push(message), onSessionEnded() {},
  });
  world.pass = ms => pass(t.mock.timers, ms);
  /** The clipboard texts a peer got, without the keep-alives. */
  world.texts = index => world.peers[index].frames.filter(data => typeof data !== 'string');
  /** Sends and waits. Gives the result or the error's code. */
  world.send = async (text, wait = 20000) => {
    let outcome;
    world.sync.sendText(text).then(value => { outcome = value; }, error => { outcome = error.code || error.message; });
    await world.pass(wait);
    return outcome;
  };
  return world;
}

for (const mode of ['P2S', 'P2P']) {
  test(`${mode}: nothing connects until there is something to do`, async t => {
    const world = open(t, {mode});
    await world.pass(5000);
    assert.equal(world.attempts.length, 0);
    assert.equal(world.sync.state.phase, 'stopped');
  });

  test(`${mode}: sending connects, sends once and disconnects`, async t => {
    const world = open(t, {mode, others: 2});
    assert.deepEqual(await world.send('xin chào', 4000), {delivered: 2, skipped: 0, failed: 0});
    if (mode === 'P2S') assert.equal(world.sent.length, 1);
    else for (const index of [0, 1]) assert.equal(world.texts(index).length, 1);
    await world.pass(6000);
    assert.equal(world.sync.state.phase, 'stopped');
    assert.equal(world.attempts.length, 1);
  });

  test(`${mode}: with no other device nothing counts as sent`, async t => {
    const world = open(t, {mode, others: 0});
    assert.deepEqual(await world.send('một mình'), {delivered: 0, skipped: 0, failed: 0});
    assert.equal(world.sent.length, 0);
  });

  test(`${mode}: a send that is cut off fails instead of looking sent`, async t => {
    const world = open(t, {mode});
    world.sync.watch?.(true);
    let outcome;
    world.sync.sendText('dở dang').then(value => { outcome = value; }, error => { outcome = error; });
    for (let i = 0; i < 40 && world.sync.state.others === null; i++) await Promise.resolve();
    world.sync.stop();
    await world.pass(20000);
    assert.ok(outcome instanceof Error, `got ${JSON.stringify(outcome)}`);
    assert.equal(outcome.code, 'cancelled');
    assert.equal(world.sent.length, 0);
  });

  test(`${mode}: a refused page slows down`, async t => {
    const world = open(t, {mode, refuse: true});
    world.sync.watch(true);
    await world.pass(60000);
    const pauses = world.attempts.slice(1).map((time, index) => Math.round((time - world.attempts[index]) / 1000));
    assert.deepEqual(pauses.slice(0, 5), [1, 2, 4, 8, 16]);
  });

  test(`${mode}: only an open log receives, and it keeps the connection`, async t => {
    const world = open(t, {mode});
    const receive = payload => mode === 'P2S' ? world.clients.at(-1).receive(world.message({payload, type: 'text'}))
      : world.peers[Object.keys(world.peers).length - 1].onmessage({data: JSON.stringify({payload, type: 'text'})});
    await world.send('chỉ gửi', 3000);
    receive('không ai xem');
    assert.deepEqual(world.received, []);
    world.sync.watch(true);
    await world.pass(30000);
    assert.equal(world.sync.state.phase, 'connected');
    receive('có người xem');
    assert.deepEqual(world.received.map(message => message.payload), ['có người xem']);
    world.sync.watch(false);
    await world.pass(6000);
    assert.equal(world.sync.state.phase, 'stopped');
  });
}

test('P2P: a send at the connection limit says so', async t => {
  assert.equal(await open(t, {mode: 'P2P', refuse: true}).send('hết chỗ'), 'refused');
});

test('P2P: devices that cannot be reached are counted, not ignored', async t => {
  const world = open(t, {mode: 'P2P', others: 2, silentPeers: 1});
  assert.deepEqual(await world.send('một máy tắt'), {delivered: 1, skipped: 0, failed: 1});
});

test('P2P: no device can be reached', async t => {
  const world = open(t, {mode: 'P2P', others: 1, silentPeers: 1});
  assert.deepEqual(await world.send('không tới đâu'), {delivered: 0, skipped: 0, failed: 1});
});

test('P2P: a channel that breaks while sending is a failure', async t => {
  const world = open(t, {mode: 'P2P'});
  world.sync.watch?.(true);
  await world.pass(1000);
  world.peers[0].broken = true;
  assert.deepEqual(await world.send('gãy'), {delivered: 0, skipped: 0, failed: 1});
});

test('P2P: a device with a smaller limit is skipped', async t => {
  const world = open(t, {mode: 'P2P', others: 2, limits: [3, null]});
  assert.deepEqual(await world.send('dài hơn ba byte'), {delivered: 1, skipped: 1, failed: 0});
  assert.equal(world.texts(0).length, 0);
});

test('P2S: text over the server limit is not sent', async t => {
  const world = open(t, {clipSize: 0.00001});
  assert.equal(await world.send('dài hơn mười byte nhiều'), 'tooLarge');
  assert.equal(world.sent.length, 0);
});

test('large items are reported part by part without their content', async t => {
  const world = open(t, {mode: 'P2P'});
  world.sync.watch(true);
  await world.pass(1000);
  const binary = loadScripts([]).ClipCascadeBinary;
  for (let index = 0; index < 3; index++) {
    world.peers[0].onmessage({data: binary.encodeFrame(new Uint8Array(15360), 'image',
      {id: 'x', contentSizeBytes: 46080, isFragmented: true, index, totalFragments: 3, combinedRawPayloadSizeInBytes: 46080}).buffer});
  }
  await settle();
  assert.deepEqual(world.received.map(({payload, metadata}) => [payload, metadata.index]), [['', 0], ['', 1], ['', 2]]);
});
