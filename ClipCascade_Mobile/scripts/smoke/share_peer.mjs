/*
 * The other device on the Share page for the emulator check: share-core.js as the web page runs it,
 * under Node. There is no WebRTC in Node, so everything goes through the server.
 *
 *   node share_peer.mjs <server>
 *
 * Reads one JSON command a line and writes one JSON event a line, see share_partner.py.
 */
import {createHash, webcrypto} from 'node:crypto';
import {open, readdir, stat} from 'node:fs/promises';
import {createRequire} from 'node:module';
import path from 'node:path';
import readline from 'node:readline';

const share = createRequire(import.meta.url)(
  '../../../ClipCascade_Server/ClipCascade_Backend/src/main/resources/static/assets/js/share-core.js');
const server = process.argv[2];
const say = event => process.stdout.write(`${JSON.stringify(event)}\n`);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

let session = null;
let accepts = true;
let pause = 0; // Milliseconds after each piece, so that the screen of the phone can be read meanwhile.
const statuses = new Map();
const tenths = new Map(); // number of a transfer → how many tenths of it have moved

function sink() {
  let hash;
  let size;
  let place;
  return {
    start: (index, {path: inFolder, name}) => { hash = createHash('sha256'); size = 0; place = inFolder ?? name; },
    write: async bytes => {
      hash.update(bytes);
      size += bytes.length;
      if (pause) await sleep(pause);
    },
    end: () => { say({type: 'saved', path: place, size, sha256: hash.digest('hex')}); },
    finish: () => {},
    abort: () => say({type: 'aborted'}),
  };
}

function listen(event) {
  if (event.type === 'state') {
    const {phase, number, asks, isAway: away, isBroken: broken, way, room, other, ending} = event.state;
    say({type: 'state', phase, number, asks, away, broken, way, other, code: room?.code, reason: ending?.reason, problem: ending?.error?.message,
      link: room && share.makeLink(server, room.id, room.secret)});
  } else if (event.type === 'transfer') {
    const {t, direction, status, by, reason, files, list, moved, total, finished, isPaused: paused} = event.transfer;
    const tenth = Math.floor((moved / Math.max(1, total)) * 10);
    if (status === 'moving' && !paused && tenth !== tenths.get(t)) {
      tenths.set(t, tenth);
      say({type: 'progress', t, tenth});
    }
    const now = `${status} ${paused}`;
    if (statuses.get(t) === now) return;
    const isNew = !statuses.has(t);
    statuses.set(t, now);
    say({type: 'transfer', t, direction, status, by, reason, files: files.length > 5 ? files.length : files, list, moved, total, finished, paused});
    if (!isNew) return;
    if (direction === 'in' && status === 'offered' && accepts) queueMicrotask(() => session.accept(t, sink()));
  } else say(event);
}

function begin(role, join) {
  session?.leave();
  statuses.clear();
  tenths.clear();
  const own = new share.Session({
    role, join, device: {name: 'Máy thử', kind: 'browser'}, crypto: share.webCrypto(webcrypto), createPeer: () => null,
    openSocket: () => new WebSocket(`${server.replace(/^http/, 'ws')}/sharing`),
    listener: event => { if (session === own) listen(event); },
  });
  session = own;
  own.start();
}

async function source(file) {
  const {size} = await stat(file);
  return {
    name: path.basename(file), size, type: '',
    async read(offset, length) {
      if (pause) await sleep(pause);
      const bytes = new Uint8Array(length);
      const handle = await open(file);
      try {
        return bytes.subarray(0, (await handle.read(bytes, 0, length, offset)).bytesRead);
      } finally {
        await handle.close();
      }
    },
  };
}

// Every file in a folder, with its path from there.
async function sources(folder) {
  const names = (await readdir(folder, {recursive: true, withFileTypes: true})).filter(entry => entry.isFile())
    .map(entry => path.join(entry.parentPath ?? entry.path, entry.name)).sort();
  return Promise.all(names.map(async file => ({...await source(file), path: path.relative(path.dirname(folder), file)})));
}

const commands = {
  host: () => begin('host'),
  join: ({link, code}) => begin('guest', link ? share.readLink(link) : {code}),
  approve: () => session.approve(),
  reject: () => session.reject(),
  text: ({text}) => session.sendText(text),
  send: async ({files}) => session.offer(await Promise.all(files.map(source))),
  sendFolder: async ({folder}) => session.offer(await sources(folder), {name: path.basename(folder), folders: 1}),
  cancel: ({t}) => session.cancel(t),
  accept: ({t}) => session.accept(t, sink()),
  accepts: ({on}) => { accepts = on; },
  pause: ({ms}) => { pause = ms; },
  leave: () => session.leave(),
};
let line = Promise.resolve();
readline.createInterface({input: process.stdin}).on('line', text => {
  const command = JSON.parse(text);
  line = line.then(() => commands[command.do](command)).catch(error => say({type: 'problem', message: String(error?.stack || error)}));
}).on('close', () => process.exit(0));
