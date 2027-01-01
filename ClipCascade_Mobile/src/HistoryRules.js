// Rules of the copy history, kept apart from storage and screens. The same
// rules are described for all platforms in docs/v1/DESIGN.md.
// Pure and CommonJS so the plain `node --test` suite can load it.
//
// entry: {id, type: 'text'|'image', at, pinned, source: 'local'|'remote',
//         text, length, hash, bytes, width, height, whilePaused, keepFrom,
//         found, foundMore, sensitive, notSensitive, deleted (the last three: HistoryMarks.js)}
// `text` is the whole text up to INLINE_TEXT characters; a longer text keeps
// its beginning here and is whole in its own encrypted file. The list is written
// anew for each item and read when the app opens, so it has to stay small.
// `whilePaused` marks what came during a pause and has not been used since.
// `found` is the text on a picture, once somebody had it read. `foundMore` says
// that it only begins here and is whole in a file, like that of a long text.
const {fresh, fromFile, hides, isOver, toFile} = require('./HistoryMarks');

const MAX_UNPINNED = 500;
const MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000;
const INLINE_TEXT = 1000;
const MAX_TEXT = 1000000;
const MAX_IMAGE_BYTES = 20 * 1024 * 1024;
// 500 large pictures would fill a phone, so files share one budget.
const MAX_STORED_BYTES = 200 * 1024 * 1024;

const normalizeSearch = value =>
  String(value ?? '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[đĐ]/g, 'd')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim();

// Pinned entries stay on top; inside each group the newest comes first.
const sortEntries = entries =>
  [...entries].sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.at - a.at);

// What is compared with the words somebody looks for. Kept for as long as the
// entry itself, because making it takes longer than the whole search.
const searchable = new WeakMap();
const searchText = entry => {
  if (!searchable.has(entry)) searchable.set(entry, normalizeSearch(entry.type === 'text' ? entry.text : entry.found));
  return searchable.get(entry);
};

// Whether the list holds only the beginning of the text, and a file the rest.
const hasMoreText = entry => (entry.type === 'text' ? !!entry.hash : !!entry.foundMore);

// `more` holds ids found in the part of long texts that is not in the list.
// What is hidden is found by what its row says, `names`, and not by what it holds.
function searchEntries(entries, query, more = new Set(), names = {}) {
  const needle = normalizeSearch(query);
  if (!needle) return entries;
  return entries.filter(entry =>
    hides(entry) ? normalizeSearch(names[entry.sensitive]).includes(needle)
      : more.has(entry.id) || searchText(entry).includes(needle));
}

// Long texts whose beginning does not match: only their file can tell.
const longTextsToSearch = (entries, query) => {
  const needle = normalizeSearch(query);
  if (!needle) return [];
  return entries
    .filter(entry => hasMoreText(entry) && !hides(entry) && !searchText(entry).includes(needle))
    .map(entry => entry.id);
};

const sameContent = (a, b) =>
  a.type === b.type &&
  (a.hash || b.hash ? a.hash === b.hash : a.length === b.length && a.text === b.text);

// Drops what is too old, too much or too large, and what may be sensitive after
// its few minutes. Pinned entries always stay.
function pruneEntries(entries, now) {
  let kept = 0;
  let bytes = entries.reduce((sum, entry) => sum + (entry.pinned ? entry.bytes || 0 : 0), 0);
  const result = [];
  const removed = [];
  for (const entry of [...entries].sort((a, b) => fresh(b) - fresh(a))) {
    if (entry.pinned) {
      result.push(entry);
      continue;
    }
    const size = entry.bytes || 0;
    const fits = kept < MAX_UNPINNED && now - fresh(entry) <= MAX_AGE_MS && !isOver(entry, now)
      && (!size || bytes + size <= MAX_STORED_BYTES);
    if (fits) {
      kept += 1;
      bytes += size;
      result.push(entry);
    } else {
      removed.push(entry.id);
    }
  }
  return {entries: sortEntries(result), removed};
}

// Copying something already in the list moves it to the top instead of adding
// it twice. `removed` lists entries whose files can be deleted. Whether it may be
// sensitive is looked at anew each time, unless the person has answered that.
function addEntry(entries, entry, now) {
  const existing = entries.find(item => sameContent(item, entry));
  const added = existing
    ? {...existing, at: now, source: entry.source, whilePaused: entry.whilePaused,
      sensitive: existing.notSensitive ? undefined : entry.sensitive}
    : {...entry, at: now, pinned: false};
  const others = entries.filter(item => item !== existing);
  const pruned = pruneEntries([added, ...others], now);
  return {
    entries: pruned.entries,
    removed: existing ? [entry.id, ...pruned.removed] : pruned.removed,
    id: added.id,
  };
}

// Copied again from the list: same entry, now the newest.
const touchEntry = (entries, id, now) =>
  sortEntries(entries.map(entry => (entry.id === id ? {...entry, at: now, whilePaused: undefined} : entry)));

// An item that is unpinned starts new 30 days, instead of disappearing under the person's hand.
// One that is pinned on another device just after it was deleted here is not deleted any more.
const setPinned = (entries, id, pinned, now) =>
  sortEntries(entries.map(entry => (entry.id === id && entry.pinned !== pinned
    ? {...entry, pinned, keepFrom: pinned ? undefined : now, deleted: pinned ? undefined : entry.deleted} : entry)));

const togglePin = (entries, id, now) => setPinned(entries, id, !entries.find(entry => entry.id === id)?.pinned, now);

// Pinned on another device. An item that is here already stays where it was. `id` is the one it has here.
function addPinned(entries, entry) {
  const existing = entries.find(item => sameContent(item, entry));
  return existing
    ? {entries: setPinned(entries, existing.id, true), id: existing.id}
    : {entries: sortEntries([{...entry, pinned: true}, ...entries]), id: entry.id};
}

// What was read on a picture. `bytes` is the size of the file with the whole text, 0 if the list holds all of it.
const addFound = (entries, id, text, bytes) =>
  entries.map(entry => (entry.id === id
    ? {...entry, found: text.slice(0, INLINE_TEXT), foundMore: bytes > 0 || undefined, bytes: entry.bytes + bytes} : entry));

// As if nobody had read it. `bytes` is the size of its text file.
const removeFound = (entries, id, bytes) =>
  entries.map(entry => (entry.id === id ? {...entry, found: undefined, foundMore: undefined, bytes: entry.bytes - bytes} : entry));

const removeEntry = (entries, id) => entries.filter(entry => entry.id !== id);

// Nothing the phone marked as sensitive is ever kept.
function canRecord({type, sensitive, length = 0, bytes = 0}) {
  if (sensitive) return false;
  if (type === 'text') return length > 0 && length <= MAX_TEXT;
  if (type === 'image') return bytes <= MAX_IMAGE_BYTES;
  return false;
}

// A damaged entry must not hide the others.
function parseEntries(json) {
  if (!json) return [];
  const saved = JSON.parse(json);
  if (!Array.isArray(saved.entries)) throw new Error('Unreadable history');
  return saved.entries.filter(entry =>
    entry && typeof entry.id === 'string' && /^[a-z0-9-]+$/.test(entry.id)
    && (entry.type === 'image' || (entry.type === 'text' && typeof entry.text === 'string'))
    && Number.isFinite(entry.at)).map(fromFile);
}

// `pins`: what is known about pinned items on other devices, see PinRules.js. Older versions leave it out.
const serializeEntries = (entries, pins = {}) =>
  JSON.stringify({version: 1, entries: entries.map(entry => toFile(entry, MAX_AGE_MS)), ...(Object.keys(pins).length ? {pins} : {})});

function timeAgo(at, now) {
  const minutes = Math.max(0, Math.floor((now - at) / 60000));
  if (minutes < 1) return {unit: 'now', count: 0};
  if (minutes < 60) return {unit: 'minutes', count: minutes};
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return {unit: 'hours', count: hours};
  return {unit: 'days', count: Math.floor(hours / 24)};
}

module.exports = {
  MAX_UNPINNED, MAX_AGE_MS, INLINE_TEXT, MAX_TEXT, MAX_IMAGE_BYTES, MAX_STORED_BYTES,
  normalizeSearch, sortEntries, sameContent, searchEntries, searchText, hasMoreText, longTextsToSearch, pruneEntries, addEntry, touchEntry,
  togglePin, setPinned, addPinned, addFound, removeFound, removeEntry, canRecord, parseEntries, serializeEntries, timeAgo,
};
