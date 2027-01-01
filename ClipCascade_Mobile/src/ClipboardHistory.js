// The copy history shared by the sync service and the screens. Both run in one
// JavaScript runtime, so a single list and a single queue keep them in step,
// also while no screen is open. Everything on disk goes through the native
// ClipboardHistory module, which encrypts it with a key from AndroidKeyStore.
import {AppState, NativeModules} from 'react-native';
import {useEffect, useMemo, useState, useSyncExternalStore} from 'react';
import {legacyContent} from './BinaryProtocol';
import {base64ContentSize} from './TransferLimits';
import {isClipboardSyncEnabled, readSensitiveMode} from './DevicePreferences';
import {getDataFromAsyncStorage} from './AsyncStorageManagement';
import {findSensitive, findSensitiveOnPicture} from './SensitiveRules';
import {UNDO_MS, hides, isReleased, markDeleted, markKept, markNotSensitive, nextOver, showAll} from './HistoryMarks';
import * as rules from './PinRules';
import {
  INLINE_TEXT, addEntry, addFound, addPinned, canRecord, hasMoreText, longTextsToSearch, normalizeSearch, parseEntries,
  pruneEntries, removeFound, sameContent, searchEntries, searchText, serializeEntries, setPinned, togglePin, touchEntry,
} from './HistoryRules';

const store = NativeModules.ClipboardHistory;
const reading = NativeModules.PictureReading;

// `visible` leaves out what was deleted, `undo` is the id of the item that can still be brought back.
let state = {status: 'loading', entries: [], visible: [], undo: ''};
const listeners = new Set();
let queue = Promise.resolve();

// What is known about pinned items on the person's other devices, for each
// account of this phone (docs/v1/PINS.md). Kept in the same file as the list.
let tables = {};
let account = null; // whose pins are shared

let undoable = []; // [{id, timer}], the last deleted one at the end
const publish = ({status, entries}) => {
  const deleted = new Set(entries.filter(entry => entry.deleted).map(({id}) => id));
  state = {
    status, entries,
    visible: deleted.size ? entries.filter(entry => !entry.deleted) : entries,
    undo: undoable.filter(({id}) => deleted.has(id)).at(-1)?.id ?? '',
  };
  watchOver();
  listeners.forEach(listener => listener());
};

// One change at a time: each reads the list the previous one left behind.
const enqueue = task => {
  const result = queue.then(task);
  queue = result.catch(() => {});
  return result;
};

// Up to 3.11 the list held texts of up to 10,000 characters itself.
const moveLongTexts = entries => Promise.all(entries.map(async entry =>
  (entry.type === 'text' && !entry.hash && entry.text.length > INLINE_TEXT ? addText(entry, entry.text) : entry)));

const load = async () => {
  if (state.status === 'ready') return state.entries;
  try {
    const index = await store.readIndex();
    const {entries: saved, removed} = pruneEntries(parseEntries(index), Date.now());
    tables = rules.parseTables(index);
    let entries = saved;
    try {
      const tidy = await moveLongTexts(saved);
      if (removed.length || tidy.some((entry, index) => entry !== saved[index])) {
        await store.writeIndex(serializeEntries(tidy, tables));
        await store.deleteItems(removed);
      }
      entries = tidy;
    } catch {
      // For example without room on the disk. What was read is still good.
      console.warn('Could not shorten the copy history');
    }
    // Android can end the app between writing the list and a file. Such a file
    // belongs to no item, so nobody could ever see or delete it.
    await store.deleteItemsExcept(entries.map(entry => entry.id))
      .catch(() => { console.warn('Could not tidy up the copy history'); });
    publish({status: 'ready', entries});
    // Deleted by the person just before the app ended.
    if (entries.some(entry => entry.deleted)) finishDeleted();
    return entries;
  } catch (error) {
    // Never start over here: the items may only be locked for a moment.
    publish({status: 'unavailable', entries: []});
    throw error;
  }
};

const save = async (entries, removed = [], pins = tables) => {
  await store.writeIndex(serializeEntries(entries, pins));
  tables = pins;
  publish({status: 'ready', entries});
  if (removed.length) await store.deleteItems(removed);
};

// How long something took, for measuring on a phone. See HistoryModule.kt.
export const measured = (what, since, items) => store.measured(what, performance.now() - since, items);

const newId = () =>
  `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

// Loads the list again after a failure, and drops items that became too old.
export const refreshHistory = () => enqueue(async () => {
  const entries = await load();
  const pruned = pruneEntries(entries, Date.now());
  if (pruned.removed.length) await save(pruned.entries, pruned.removed);
}).catch(() => { watchOver(60000); });

// What may be sensitive leaves the list a few minutes after it was last used, also while nobody
// looks. The time is compared with the clock then: a sleeping phone is late, never early.
let overTimer;
const watchOver = (least = 0) => {
  clearTimeout(overTimer);
  const left = nextOver(state.entries, Date.now());
  if (left !== null) overTimer = setTimeout(refreshHistory, Math.max(least, left) + 50);
};
AppState.addEventListener('change', now => {
  if (now === 'background' && undoable.length) finishDeleted();
  if (now === 'active' && state.status === 'ready') refreshHistory();
});

export const isHistoryEnabled = () => isClipboardSyncEnabled('history_enabled');

const addText = async (entry, text) => {
  if (text.length <= INLINE_TEXT) return {...entry, text};
  const {hash, bytes} = await store.putText(entry.id, text);
  return {...entry, text: text.slice(0, INLINE_TEXT), hash, bytes};
};

// Called for each item received and each item the user sent. It never throws:
// a history problem must not disturb sync. Nothing about the item is logged.
// Answers whether the item is in the history now.
export const recordHistory = ({type, content, source, sensitive = false, whilePaused}) => enqueue(async () => {
  const since = performance.now();
  const isText = type === 'text';
  const bytes = isText ? 0 : typeof content === 'string' ? base64ContentSize(content) : content?.length ?? 0;
  if (!canRecord({type, sensitive, length: isText ? content.length : 0, bytes})) return false;
  if (!(await isHistoryEnabled())) return false;
  let entries = await load();
  const kind = isText && !isReleased(entries, content) ? await sensitiveKind(content) : null;
  if (kind && (await readSensitiveMode()) === 'skip') return false;
  let entry = {id: newId(), type, source, at: 0, pinned: false, text: '', length: 0, bytes: 0, hash: '', whilePaused, sensitive: kind ?? undefined};
  if (isText) {
    entry = await addText({...entry, length: content.length}, content);
  } else {
    entry = {...entry, ...(await store.putImage(entry.id, legacyContent(content, type)))};
  }
  // Deleted a moment ago, and now copied again: that is a new item, and the old one cannot come back beside it.
  const isOld = item => item.deleted && sameContent(item, entry);
  let old = {removed: []};
  if (entries.some(isOld)) {
    old = withoutDeleted(await loadPins(), isOld);
    entries = old.entries;
  }
  const next = addEntry(entries, entry, Date.now());
  await save(next.entries, [...old.removed, ...next.removed], old.pins);
  measured('add an item', since, next.entries.length);
  return true;
}).catch(() => {
  console.warn('Could not add an item to the copy history');
  return false;
});

// The whole text of an entry. The list may hold only its beginning.
export const readEntry = async entry => (entry.hash ? store.readText(entry.id) : entry.text);

/* What may be sensitive, docs/v1/GROUP5.md */

const sensitiveKind = async (text, find = findSensitive) => {
  const kind = find(text);
  return kind && (await readSensitiveMode()) !== 'normal' ? kind : null;
};

// What a text may be: 'otp', 'card', 'key', or null, also when the person has said that this one is none.
export const kindOf = async (text, find) => {
  const kind = await sensitiveKind(text, find);
  if (!kind) return null;
  return await enqueue(async () => isReleased(await load(), text)).catch(() => false) ? null : kind;
};

// Android hides the content in its own preview then.
const putText = (text, kind) => {
  const bridge = NativeModules.NativeBridgeModule;
  return kind ? bridge.copySensitiveTextToClipboard(text) : bridge.copyTextToClipboard(text);
};
export const copyText = async text => putText(text, await kindOf(text));

export const setNotSensitive = id => enqueue(async () => save(markNotSensitive(await load(), id)));
// The person wants no difference any more.
export const showSensitive = () => enqueue(async () => {
  const entries = await load();
  if (entries.some(hides)) await save(showAll(entries));
});

let asked = 0; // Goes up with each picture to read and each stop.

// The text on a picture, as {state, text, kind}. Read on this phone and only when
// somebody asks; then it is kept with the picture, so that a search finds it.
// With a `kind` it may hold a code or the like: shown to who asked, and not kept (D266).
// state: 'done', 'stopped', 'slow', 'failed', or 'gone' without a picture.
export const readPicture = async id => {
  const mine = ++asked;
  const stopped = {state: 'stopped', text: ''};
  const entry = (await enqueue(load)).find(item => item.id === id);
  if (mine !== asked) return stopped; // The history was busy for a while.
  if (!entry) return {state: 'gone', text: ''};
  if (entry.found) {
    // Without the rest of it the picture is read once more.
    const text = entry.foundMore ? await store.readText(id).catch(() => '') : entry.found;
    if (text) {
      const kind = await kindOf(text, findSensitiveOnPicture);
      if (kind) await forgetFound(id, text); // Kept while the setting was another one.
      return {state: 'done', text, kind};
    }
  }
  const answer = await reading.read(id);
  if (mine !== asked) return stopped;
  // "Nothing found" is not kept, so that a later version can find more.
  if (answer.state !== 'done' || !answer.text) return answer;
  const kind = await kindOf(answer.text, findSensitiveOnPicture);
  if (kind) {
    if (entry.found) await forgetFound(id, '');
    return {...answer, kind};
  }
  const isThere = await keepFound(id, answer.text).catch(() => {
    console.warn('Could not keep the text of a picture');
    return true;
  });
  return isThere ? answer : {state: 'gone', text: ''};
};

export const stopReading = () => {
  asked += 1;
  reading.stop();
};

const keepFound = (id, text) => enqueue(async () => {
  const entries = await load();
  const entry = entries.find(item => item.id === id);
  if (!entry) return false; // Deleted while it was read.
  const bytes = text.length > INLINE_TEXT ? (await store.putText(id, text)).bytes : 0;
  if (entry.found) return true; // Only its file was lost, or it was read twice.
  await save(addFound(entries, id, text, bytes));
  return true;
});

const forgetFound = (id, text) => enqueue(async () => {
  const entries = await load();
  const entry = entries.find(item => item.id === id);
  if (!entry?.found) return;
  if (entry.foundMore) await store.putText(id, ''); // The file goes with the picture.
  await save(removeFound(entries, id, entry.foundMore ? new TextEncoder().encode(text).length : 0));
}).catch(() => { console.warn('Could not forget the text of a picture'); });

// Puts an entry back on the clipboard and to the top of the list.
export const copyFromHistory = async entry => {
  const bridge = NativeModules.NativeBridgeModule;
  if (entry.type === 'image') {
    await bridge.copyHistoryImageToClipboard(entry.id);
  } else {
    await putText(await readEntry(entry), entry.sensitive);
  }
  enqueue(async () => save(touchEntry(await load(), entry.id, Date.now()))).catch(() => {});
};

// Copies a text that is not in the history yet, such as a snippet. It becomes
// an item like anything else that was copied on this phone.
export const copyNewText = async text => {
  await copyText(text);
  recordHistory({type: 'text', content: text, source: 'local'});
};

// Answers why an item is pinned on this phone only: 'tooLarge', 'tooMany' or null.
export const togglePinned = id => enqueue(async () => {
  const entries = togglePin(await loadPins(), id, Date.now());
  const pins = copyOf(tables);
  const table = pins[account];
  const entry = entries.find(item => item.id === id);
  const known = table && pinOf(table, id);
  if (known) {
    if (entry.pinned) rules.pin(table, known, id, table[known].size);
    else rules.unpin(table, known);
  } else if (table && entry?.pinned) {
    await takeIn(table, entry);
  }
  await save(entries, [], pins);
  if (!table || !entry?.pinned || pinOf(table, id)) return null;
  return tooLarge.has(id) ? 'tooLarge' : unread.has(id) ? null : 'tooMany';
});

/* Deleting one item, which can be taken back for a few seconds */

// Without those, as if they had been deleted for good: now the other devices hear of a pin that goes.
const withoutDeleted = (entries, isGoing = entry => entry.deleted) => {
  const pins = copyOf(tables);
  const removed = entries.filter(isGoing).map(({id}) => id);
  for (const id of removed) {
    const known = pins[account] && pinOf(pins[account], id);
    if (known) rules.unpin(pins[account], known, false);
  }
  return {entries: entries.filter(({id}) => !removed.includes(id)), removed, pins};
};

const isLeftOver = entry => entry.deleted && !undoable.some(({id}) => id === entry.id);

// Gone from the list at once. The mark is saved with it, so it is deleted for good on the next
// start if the app ends before the time is over. Each one has its own time.
export const deleteFromHistory = (id, time = UNDO_MS) => enqueue(async () => {
  const left = withoutDeleted(await loadPins(), isLeftOver);
  const before = undoable;
  undoable = [...before.filter(one => one.id !== id), {id}];
  try {
    await save(markDeleted(left.entries, id), left.removed, left.pins);
  } catch (error) {
    undoable = before;
    throw error;
  }
  undoable.at(-1).timer = setTimeout(() => finishDeleted(id), time);
});

// The last one is back in its place, as it was. False when it is too late.
export const undoDelete = () => enqueue(async () => {
  const entries = await load();
  const id = state.undo;
  if (!id) return false;
  await save(markKept(entries, id));
  clearTimeout(undoable.find(one => one.id === id).timer);
  undoable = undoable.filter(one => one.id !== id);
  return true;
});

// That one, or all of them.
export const finishDeleted = id => enqueue(async () => {
  undoable = undoable.filter(one => {
    if (id && one.id !== id) return true;
    clearTimeout(one.timer);
    return false;
  });
  const entries = await loadPins();
  if (!entries.some(isLeftOver)) return;
  const left = withoutDeleted(entries, isLeftOver);
  await save(left.entries, left.removed, left.pins);
}).catch(() => {
  // It stays out of sight, and is tried again with the next one and on the next start.
  console.warn('Could not finish deleting from the copy history');
  publish(state);
});

// Also the way out when the saved items can no longer be unlocked.
export const clearHistory = () => enqueue(async () => {
  const entries = await loadPins().catch(() => []); // For the table. It is gone when it cannot be opened.
  const {pins} = withoutDeleted(entries);
  await store.clear();
  thumbnails.clear();
  // The other devices keep what is pinned there, and it does not come back here by itself.
  Object.values(pins).forEach(rules.clear);
  if (Object.keys(pins).length) await save([], [], pins);
  else publish({status: 'ready', entries: []});
  // A picture copied from the list lies unencrypted in the cache, where other
  // apps read it when pasting.
  await NativeModules.NativeBridgeModule.forgetClipboardImage();
});

/* Pinned items on several devices, for PinSync.js */

const copyOf = pins => JSON.parse(JSON.stringify(pins));
// The id under which the other devices know an item of this list.
const pinOf = (table, row) => Object.keys(table).find(id => table[id].row === row);
const textInList = entry => (entry.type === 'text' && !entry.hash ? entry.text : null);

// Looked at once, because reading them takes long. Their size does not change.
const tooLarge = new Set();
// Could not be read, until the next connection.
const unread = new Set();

// Shares an item that is pinned here, unless it is too large.
const takeIn = async (table, entry) => {
  try {
    const {hash, size} = await store.readPiece(entry.id, entry.type, textInList(entry), 0, 0);
    const id = rules.nameOf(entry.type, hash, size);
    if (id) rules.pin(table, id, entry.id, size);
    else tooLarge.add(entry.id);
  } catch {
    unread.add(entry.id);
    console.warn('A pinned item could not be read');
  }
};

// What is pinned here and not in the table yet. Not what belongs to another account of this phone.
const compare = async (pins, entries) => {
  const table = pins[account];
  const known = new Set(Object.entries(pins).flatMap(([name, other]) =>
    Object.values(other).filter(entry => name === account || entry.p).map(entry => entry.row)));
  for (const entry of entries) {
    if (rules.pinnedCount(table) >= rules.MAX_PINNED) break;
    if (entry.pinned && !entry.deleted && !known.has(entry.id) && !tooLarge.has(entry.id) && !unread.has(entry.id)) await takeIn(table, entry);
  }
};

const saveChanged = async (entries, pins) => {
  if (entries !== state.entries || JSON.stringify(pins) !== JSON.stringify(tables)) await save(entries, [], pins);
};

// The list, with the table of the account that is signed in, or was the last one. It does not
// need a connection: a pin belongs to the account under which it was made.
const loadPins = async () => {
  const entries = await load();
  const username = await getDataFromAsyncStorage('username');
  if (!username || username === account) return entries;
  account = username;
  try {
    await openTable(entries);
  } catch (error) {
    account = null;
    throw error;
  }
  return entries;
};

// Something else may have changed the items since the table was written, such as an older version of the app.
const openTable = async entries => {
  const pins = copyOf(tables);
  const table = pins[account] ??= {};
  const items = new Map(entries.map(entry => [entry.id, entry]));
  for (const id of Object.keys(table)) {
    const {row, p, size} = table[id];
    if (row === null) continue;
    if (!items.has(row)) Object.assign(table[id], {row: null, gone: p === 1});
    else if (p && !items.get(row).pinned) rules.unpin(table, id);
    else if (!p && items.get(row).pinned && !isPinnedByAnother(row)) rules.pin(table, id, row, size);
  }
  await compare(pins, entries);
  await saveChanged(entries, pins);
};
const isPinnedByAnother = row => Object.entries(tables).some(([name, table]) =>
  name !== account && Object.values(table).some(entry => entry.p && entry.row === row));

// Connected.
export const beginPins = () => enqueue(async () => {
  unread.clear();
  await loadPins();
});

// The other devices know all of the table now.
export const pinsCompared = () => enqueue(async () => {
  const entries = await loadPins();
  const pins = copyOf(tables);
  rules.compared(pins[account]);
  await saveChanged(entries, pins);
});

// The table, with everything that has been pinned since. Not to be changed.
export const readPins = () => enqueue(async () => {
  const entries = await loadPins();
  const pins = copyOf(tables);
  await compare(pins, entries);
  await saveChanged(entries, pins);
  return tables[account];
});

// What another device knows, as in a message. Answers with what was news here.
export const takePins = (told, apart) => enqueue(async () => {
  let entries = await loadPins();
  const pins = copyOf(tables);
  await compare(pins, entries);
  const table = pins[account];
  const news = told.filter(([id, n, flags, size]) => {
    const p = flags & rules.PINNED;
    if (!rules.take(table, id, n, p, size, apart)) return false;
    const {row} = table[id];
    if (row !== null && !entries.some(entry => entry.id === row)) table[id].row = null; // It became too old meanwhile.
    else if (row !== null) entries = setPinned(entries, row, p === 1, Date.now());
    return true;
  });
  await saveChanged(entries, pins);
  return news;
});

// {data, size, sum, age} from `at` on, or null for what cannot be had from here.
export const readPin = (id, at) => enqueue(async () => {
  const entries = await loadPins();
  const {p, row} = tables[account]?.[id] ?? {};
  const entry = p ? entries.find(item => item.id === row) : null;
  if (!entry) return null;
  const {data, size, hash} = await store.readPiece(entry.id, entry.type, textInList(entry), at, rules.PARTS * rules.PART);
  return {data, size, sum: rules.letters(hash), age: (Date.now() - entry.at) / 1000};
}).catch(() => null);

// The content of a wanted pin, as Base64. False when it was damaged on its way.
export const pinArrived = (id, base64, sum, age) => enqueue(async () => {
  const entries = await loadPins();
  if (!tables[account]?.[id] || !rules.isWanted(tables[account][id])) return true; // Unpinned or deleted meanwhile.
  const type = rules.typeOf(id);
  const item = newId();
  const whole = type === 'text' ? await store.readArrived(base64) : null;
  if (whole && (rules.letters(whole.hash) !== sum || id.slice(1) !== sum)) return false;
  const pins = copyOf(tables);
  const table = pins[account];
  let entry = {id: item, type, source: 'remote', at: Date.now() - age * 1000, text: '', length: 0, bytes: 0, hash: ''};
  try {
    if (whole) {
      if (!canRecord({type, length: whole.text?.trim() ? whole.text.length : 0})) throw Object.assign(new Error('No text'), {code: 'NO_TEXT'});
      // Hidden like any other, but kept: the pin rules stay as they are.
      entry = await addText({...entry, length: whole.text.length, sensitive: (await sensitiveKind(whole.text)) ?? undefined}, whole.text);
    } else {
      entry = {...entry, ...(await store.putImage(item, base64))};
      if (rules.letters(entry.hash) !== sum) {
        await store.deleteItems([item]);
        return false;
      }
    }
  } catch (error) {
    if (error?.code !== 'NO_TEXT' && error?.code !== 'NOT_AN_IMAGE') throw error;
    table[id].gone = true; // The same content would come again each time.
    await saveChanged(entries, pins);
    return true;
  }
  const added = addPinned(entries, entry);
  const other = pinOf(table, added.id);
  if (other) table[other].row = null;
  if (other && table[other].p) {
    // Two names for the same content. Every device lets go of the same one.
    const [kept, left] = [id, other].sort();
    rules.unpin(table, left, false);
    table[kept].row = added.id;
  } else {
    table[id].row = added.id;
  }
  await save(added.entries, added.id === item ? [] : [item], pins);
  return true;
});

const subscribe = listener => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

// Gets everything ready for a search while the person still looks at the list,
// a little at a time so that nothing else has to wait for it.
const prepareSearch = async isWanted => {
  const texts = state.visible.filter(entry => (entry.type === 'text' && !hides(entry)) || entry.found);
  for (let at = 0; at < texts.length && isWanted(); at += 20) {
    await new Promise(resolve => setTimeout(resolve, 20));
    const some = texts.slice(at, at + 20);
    some.forEach(searchText);
    const long = some.filter(hasMoreText).map(entry => entry.id);
    if (long.length) await store.prepareSearch(long);
  }
};

export const onHistoryChanged = subscribe;

// Whether there is something to bring back, for what lies over the same place of the screen.
export const useUndo = () => useSyncExternalStore(subscribe, () => state.undo !== '');

export function useHistory() {
  const value = useSyncExternalStore(subscribe, () => state);
  useEffect(() => {
    let open = true;
    refreshHistory().then(() => new Promise(resolve => setTimeout(resolve, 300)))
      .then(() => prepareSearch(() => open)).catch(() => {});
    return () => { open = false; };
  }, []);
  return {status: value.status, entries: value.visible, undo: value.undo};
}

// The list holds only the beginning of a long text. The rest is looked through
// on the native side, a moment after the person stops typing.
export function useHistorySearch(entries, query, names) {
  const [found, setFound] = useState({query: '', ids: new Set()});
  useEffect(() => {
    const ids = longTextsToSearch(entries, query);
    if (!ids.length) return undefined;
    let active = true;
    const timer = setTimeout(async () => {
      const since = performance.now();
      const matches = await store.findInTexts(ids, normalizeSearch(query)).catch(() => []);
      if (!active) return;
      setFound({query, ids: new Set(matches)});
      measured('look through long texts', since, ids.length);
    }, 60);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [entries, query]);
  return useMemo(
    () => searchEntries(entries, query, found.query === query ? found.ids : undefined, names), [entries, query, found, names]);
}

// Small previews, kept in memory only.
const thumbnails = new Map();

export const historyThumbnail = async id => {
  const cached = thumbnails.get(id);
  if (cached) return cached;
  const uri = `data:image/jpeg;base64,${await store.readThumbnail(id)}`;
  thumbnails.set(id, uri);
  if (thumbnails.size > 60) thumbnails.delete(thumbnails.keys().next().value);
  return uri;
};
