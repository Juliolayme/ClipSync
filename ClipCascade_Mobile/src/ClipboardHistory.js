// The copy history shared by the sync service and the screens. Both run in one
// JavaScript runtime, so a single list and a single queue keep them in step,
// also while no screen is open. Everything on disk goes through the native
// ClipboardHistory module, which encrypts it with a key from AndroidKeyStore.
import {NativeModules} from 'react-native';
import {useEffect, useMemo, useState, useSyncExternalStore} from 'react';
import {legacyContent} from './BinaryProtocol';
import {base64ContentSize} from './TransferLimits';
import {isClipboardSyncEnabled} from './DevicePreferences';
import {
  INLINE_TEXT, addEntry, canRecord, longTextsToSearch, normalizeSearch, parseEntries, pruneEntries, removeEntry,
  searchEntries, searchText, serializeEntries, togglePin, touchEntry,
} from './HistoryRules';

const store = NativeModules.ClipboardHistory;

let state = {status: 'loading', entries: []};
const listeners = new Set();
let queue = Promise.resolve();

const publish = next => {
  state = next;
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
    const {entries: saved, removed} = pruneEntries(parseEntries(await store.readIndex()), Date.now());
    let entries = saved;
    try {
      const tidy = await moveLongTexts(saved);
      if (removed.length || tidy.some((entry, index) => entry !== saved[index])) {
        await store.writeIndex(serializeEntries(tidy));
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
    return entries;
  } catch (error) {
    // Never start over here: the items may only be locked for a moment.
    publish({status: 'unavailable', entries: []});
    throw error;
  }
};

const save = async (entries, removed = []) => {
  await store.writeIndex(serializeEntries(entries));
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
}).catch(() => {});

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
  const entries = await load();
  let entry = {id: newId(), type, source, at: 0, pinned: false, text: '', length: 0, bytes: 0, hash: '', whilePaused};
  if (isText) {
    entry = await addText({...entry, length: content.length}, content);
  } else {
    entry = {...entry, ...(await store.putImage(entry.id, legacyContent(content, type)))};
  }
  const next = addEntry(entries, entry, Date.now());
  await save(next.entries, next.removed);
  measured('add an item', since, next.entries.length);
  return true;
}).catch(() => {
  console.warn('Could not add an item to the copy history');
  return false;
});

// The whole text of an entry. The list may hold only its beginning.
export const readEntry = async entry => (entry.hash ? store.readText(entry.id) : entry.text);

// Puts an entry back on the clipboard and to the top of the list.
export const copyFromHistory = async entry => {
  const bridge = NativeModules.NativeBridgeModule;
  if (entry.type === 'image') {
    await bridge.copyHistoryImageToClipboard(entry.id);
  } else {
    await bridge.copyTextToClipboard(await readEntry(entry));
  }
  enqueue(async () => save(touchEntry(await load(), entry.id, Date.now()))).catch(() => {});
};

// Copies a text that is not in the history yet, such as a snippet. It becomes
// an item like anything else that was copied on this phone.
export const copyNewText = async text => {
  await NativeModules.NativeBridgeModule.copyTextToClipboard(text);
  recordHistory({type: 'text', content: text, source: 'local'});
};

export const togglePinned = id =>
  enqueue(async () => save(togglePin(await load(), id)));

export const deleteFromHistory = id =>
  enqueue(async () => save(removeEntry(await load(), id), [id]));

// Also the way out when the saved items can no longer be unlocked.
export const clearHistory = () => enqueue(async () => {
  await store.clear();
  thumbnails.clear();
  publish({status: 'ready', entries: []});
  // A picture copied from the list lies unencrypted in the cache, where other
  // apps read it when pasting.
  await NativeModules.NativeBridgeModule.forgetClipboardImage();
});

const subscribe = listener => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

// Gets everything ready for a search while the person still looks at the list,
// a little at a time so that nothing else has to wait for it.
const prepareSearch = async isWanted => {
  const texts = state.entries.filter(entry => entry.type === 'text');
  for (let at = 0; at < texts.length && isWanted(); at += 20) {
    await new Promise(resolve => setTimeout(resolve, 20));
    const some = texts.slice(at, at + 20);
    some.forEach(searchText);
    const long = some.filter(entry => entry.hash).map(entry => entry.id);
    if (long.length) await store.prepareSearch(long);
  }
};

export function useHistory() {
  const value = useSyncExternalStore(subscribe, () => state);
  useEffect(() => {
    let open = true;
    refreshHistory().then(() => new Promise(resolve => setTimeout(resolve, 300)))
      .then(() => prepareSearch(() => open)).catch(() => {});
    return () => { open = false; };
  }, []);
  return {status: value.status, entries: value.entries};
}

// The list holds only the beginning of a long text. The rest is looked through
// on the native side, a moment after the person stops typing.
export function useHistorySearch(entries, query) {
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
    () => searchEntries(entries, query, found.query === query ? found.ids : undefined), [entries, query, found]);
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
