// Keeps the pinned items the same on all devices of an account, docs/v1/PINS.md.
// The messages go over the connection for sending files, sealed by files/FileEngine.kt.
// Everything here happens one after the other; the outside only says that
// something may have changed.
import * as history from './ClipboardHistory';
import * as rules from './PinRules';
import {isClipboardSyncEnabled, isTypeSharingEnabled, onPreferenceSaved} from './DevicePreferences';
import {connectedDevices, onDevicesChanged, onPinMessage, sendPinMessage} from './FileSharing';
import {isPaused, onPauseChanged} from './Pause';

export const ANSWER_MS = 20000; // Without a part for so long, the next content is asked for.

let started = false;
let queue = Promise.resolve();
let isLookWaiting = false;

let greeted = null; // the connection, and the switches, with which the others were told and asked
const heard = new Set(); // devices whose whole table was heard since then
let told = new Map(); // id → what the others know, as [n, flags], with HAVE only if they know it from here
const have = new Map(); // device → the ids whose content it can give
const failed = new Set(); // 'device id' that did not work on this connection
let fetching = null; // {id, device, data: [Base64], length, askedTo, size, sum, timer}

// Never the words of an error that could quote an item.
const enqueue = task => {
  queue = queue.then(task).catch(error => {
    console.warn(`Pinned items could not be compared (${error?.code ?? error?.name})`);
    giveUp();
  });
  return queue;
};

const look = () => {
  if (isLookWaiting) return;
  isLookWaiting = true;
  enqueue(async () => {
    isLookWaiting = false;
    await compare();
  });
};

export const startPinSync = () => {
  if (!started) {
    started = true;
    onDevicesChanged(look);
    onPauseChanged(look);
    onPreferenceSaved(look);
    history.onHistoryChanged(look);
    onPinMessage((from, body) => { enqueue(() => hear(from, body)); });
  }
  look();
};

/* What may happen now */

// Null when nothing may. When it changes, everything is compared again.
const terms = async () => {
  if (isPaused() || !(await isClipboardSyncEnabled('sync_pins')) || !(await history.isHistoryEnabled())) return null;
  const [give, take] = [await mayGive(), await mayTake()];
  const {self} = connectedDevices();
  return self ? `${self} ${give} ${take}` : null;
};
const mayGive = () => isClipboardSyncEnabled('send_clipboard');
const mayTake = () => isClipboardSyncEnabled('receive_clipboard');
const mayShare = id => isTypeSharingEnabled(rules.typeOf(id));

const readState = async () => {
  const images = await isTypeSharingEnabled('image');
  return rules.asState(await history.readPins(), id => images || rules.typeOf(id) === 'text');
};

/* Saying what is here */

async function compare() {
  const now = await terms();
  if (!now) {
    greeted = null;
    stopFetching();
    return;
  }
  if (now !== greeted) await begin(now);
  else await tellChanges();
  await fetchNext();
}

// Connected, or taking part again: tells the others everything and asks them for the same.
async function begin(now) {
  stopFetching();
  greeted = null; // If this fails, the next look begins again.
  told = new Map();
  heard.clear();
  have.clear();
  failed.clear();
  await history.beginPins();
  const state = await readState();
  const ask = await mayTake();
  for (const device of connectedDevices().devices) await sendTable(device, state, ask);
  noteTold(state);
  greeted = now;
}

const sendTable = async (device, state, ask) => {
  for (const body of rules.pages((await mayGive()) ? state : [], ask)) await sendPinMessage(device, body);
};

const noteTold = state => { told = new Map(state.map(([id, n, flags]) => [id, [n, flags]])); };

const isNews = ([id, n, flags]) => {
  const [known, before] = told.get(id) ?? [0, 0];
  return n !== known || (flags & ~before) !== 0;
};

async function tellChanges() {
  const state = await readState();
  const changes = state.filter(isNews);
  if (changes.length && (await mayGive())) {
    for (const device of connectedDevices().devices) await sendTable(device, changes);
  }
  noteTold(state);
  await noteCompared();
}

// From now on an unpin from one of the others means that somebody saw the pin.
async function noteCompared() {
  const {devices} = connectedDevices();
  if (devices.length && devices.every(device => heard.has(device)) && (await mayGive())) await history.pinsCompared();
}

/* What the others say */

async function hear(device, body) {
  const now = await terms();
  if (!now || now !== greeted) return; // They are asked again when this phone takes part.
  const message = rules.read(body);
  if (message?.kind === 'state') {
    await hearState(device, message);
  } else if (message?.kind === 'get') {
    await answer(device, message);
  } else if (message?.kind === 'part') {
    await addPart(device, message);
  } else if (message?.kind === 'none' && isFetching(device, message.id)) {
    giveUp();
    await fetchNext();
  }
}

async function hearState(device, {entries, ask}) {
  if (await mayTake()) {
    const ids = have.get(device) ?? new Set();
    have.set(device, ids);
    for (const [id, , flags] of entries) {
      if (flags & rules.HAVE) {
        ids.add(id);
        failed.delete(`${device} ${id}`);
      } else {
        ids.delete(id);
      }
    }
    // The others have heard of these from the same device, or are asked by it.
    const news = await history.takePins(entries, !heard.has(device));
    for (const [id, n, flags] of news) told.set(id, [n, flags & rules.PINNED]);
    if (ask !== null) heard.add(device);
  }
  if (ask) await sendTable(device, await readState(), false);
  await tellChanges();
  await fetchNext();
}

async function answer(device, {id, at}) {
  const found = (await mayGive()) && (await mayShare(id)) ? await history.readPin(id, at) : null;
  if (!found?.data) {
    await sendPinMessage(device, {op: 'pins', none: id});
    return;
  }
  for (const body of rules.parts(id, found, at)) await sendPinMessage(device, body);
}

/* Getting what is missing */

const isFetching = (device, id) => fetching?.device === device && fetching.id === id;

const stopFetching = () => {
  clearTimeout(fetching?.timer);
  fetching = null;
};

const giveUp = () => {
  if (fetching) failed.add(`${fetching.device} ${fetching.id}`);
  stopFetching();
};

const wait = () => {
  clearTimeout(fetching.timer);
  const mine = fetching;
  mine.timer = setTimeout(() => enqueue(async () => {
    if (fetching !== mine) return;
    giveUp();
    await fetchNext();
  }), ANSWER_MS);
};

async function fetchNext() {
  const {devices} = connectedDevices();
  const table = await history.readPins();
  const wanted = [];
  for (const id of Object.keys(table)) {
    if (rules.isWanted(table[id]) && rules.hasRoom(table, id) && (await mayShare(id))) wanted.push(id);
  }
  if (fetching) {
    if (devices.includes(fetching.device) && wanted.includes(fetching.id)) return;
    stopFetching();
  }
  if (!wanted.length || !(await mayTake())) return;
  for (const id of wanted) {
    const device = devices.find(one => have.get(one)?.has(id) && !failed.has(`${one} ${id}`));
    if (device) {
      fetching = {id, device, data: [], length: 0};
      await askOn();
      return;
    }
  }
}

const askOn = async () => {
  fetching.askedTo = fetching.length + rules.PARTS * rules.PART;
  wait();
  await sendPinMessage(fetching.device, {op: 'pins', get: fetching.id, at: fetching.length});
};

async function addPart(device, {id, at, size, sum, age, data}) {
  if (!isFetching(device, id) || at !== fetching.length) return; // late, or twice
  fetching.size ??= size;
  fetching.sum ??= sum;
  if (fetching.size !== size || fetching.sum !== sum) {
    giveUp(); // another content than before
    await fetchNext();
    return;
  }
  fetching.data.push(data);
  fetching.length = Math.min(size, at + rules.PART);
  wait();
  if (fetching.length < size) {
    if (fetching.length >= fetching.askedTo) await askOn();
    return;
  }
  if (await history.pinArrived(id, fetching.data.join(''), sum, age)) {
    stopFetching();
    await tellChanges(); // Another device may be waiting for it as well.
  } else {
    console.warn('A pinned item was damaged on its way');
    giveUp();
  }
  await fetchNext();
}
