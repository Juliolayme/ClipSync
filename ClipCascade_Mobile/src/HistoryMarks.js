// Two marks that an item of the history can have, and the filter above the
// list. Apart from HistoryRules.js, which uses them, and described in
// docs/v1/GROUP5.md.
// Pure and CommonJS so the plain `node --test` suite can load it.
//
// entry.sensitive      'otp' | 'card' | 'key': may be such a thing. It is shown
//                      by this name only, and leaves the history soon.
// entry.notSensitive   the person said that it is none. It stays so.
// entry.deleted        deleted by the person, who may still take it back. Kept
//                      with the list: if the app ends meanwhile, it is deleted
//                      on the next start. Older versions know none of these.
const {isLink} = require('./LinkCleaner');

const SENSITIVE_MS = 10 * 60 * 1000;
const UNDO_MS = 8000;

const hides = entry => !!entry.sensitive;

// Since when an unpinned item counts as kept.
const fresh = entry => Math.max(entry.at, entry.keepFrom ?? 0);

// 10 minutes after it was last used. A clock that was put back must not keep it for
// hours, so a time that is as far ahead counts as well: it stays for 20 minutes at most.
const isOver = (entry, now) => hides(entry) && !entry.pinned && Math.abs(now - fresh(entry)) >= SENSITIVE_MS;

// In the file, what may be sensitive has a time at which 10 minutes are left of the `keep` that every
// item has. So a version from before this one, which knows nothing of it, deletes it as well.
// `real` is [at, keepFrom, the time that was written instead].
function toFile(entry, keep) {
  if (!hides(entry) || entry.pinned) return entry;
  const at = fresh(entry) - keep + SENSITIVE_MS;
  return {...entry, at, keepFrom: undefined, real: [entry.at, entry.keepFrom ?? null, at]};
}
function fromFile({real, ...entry}) {
  const [at, keepFrom, written] = Array.isArray(real) ? real : [];
  if (!Number.isFinite(at) || entry.at !== written) return entry; // That version has used it since.
  const kept = entry.keepFrom ?? keepFrom;
  return {...entry, at, ...(Number.isFinite(kept) && {keepFrom: kept})};
}

// How long until the next one has to go, or null.
function nextOver(entries, now) {
  const left = entries.filter(entry => hides(entry) && !entry.pinned)
    .map(entry => Math.max(0, fresh(entry) + SENSITIVE_MS - now));
  return left.length ? Math.min(SENSITIVE_MS, ...left) : null;
}

const minutesLeft = (entry, now) =>
  Math.min(SENSITIVE_MS / 60000, Math.max(1, Math.ceil((fresh(entry) + SENSITIVE_MS - now) / 60000)));

const change = (entries, id, values) => entries.map(entry => (entry.id === id ? {...entry, ...values} : entry));

const markDeleted = (entries, id) => change(entries, id, {deleted: true});
const markKept = (entries, id) => change(entries, id, {deleted: undefined});
const markNotSensitive = (entries, id) => change(entries, id, {sensitive: undefined, notSensitive: true});
const showAll = entries => entries.map(entry => (hides(entry) ? {...entry, sensitive: undefined} : entry));

// Whether the person has said of this very text that it is not sensitive. Only the first part
// of a longer one is in the list; with the same length that is enough to know it again.
const isReleased = (entries, text) => entries.some(entry => entry.notSensitive && !entry.deleted && entry.type === 'text'
  && entry.length === text.length && text.startsWith(entry.text));

/* The filter */

const FILTERS = ['all', 'text', 'link', 'image', 'pinned'];

const links = new WeakMap(); // Kept as long as the entry, because the whole list is asked again and again.
const isLinkEntry = entry => {
  if (!links.has(entry)) links.set(entry, entry.type === 'text' && isLink(entry.text));
  return links.get(entry);
};

// What is hidden counts as a text, whatever it is: the filter must not tell more than the list.
const PASSES = {
  all: () => true,
  text: entry => entry.type === 'text' && (hides(entry) || !isLinkEntry(entry)),
  link: entry => !hides(entry) && isLinkEntry(entry),
  image: entry => entry.type === 'image',
  pinned: entry => entry.pinned,
};
const filterEntries = (entries, filter) => (filter === 'all' ? entries : entries.filter(PASSES[filter]));

module.exports = {
  SENSITIVE_MS, UNDO_MS, FILTERS, hides, fresh, isOver, toFile, fromFile, nextOver, minutesLeft,
  markDeleted, markKept, markNotSensitive, showAll, isReleased, filterEntries,
};
