// What devices know about each other's pinned items, and which of two opinions
// counts: docs/v1/PINS.md, section 2. The same as pins/rules.py of the desktop
// app; docs/v1/pins_vectors.json holds both to it.
// Pure and CommonJS so the plain `node --test` suite can load it.
//
// A table is {id: entry}, entry = {n, p, row, gone, size}: `n` goes up with each
// change by a person, `p` is 1 for pinned, `row` is the id of the item in the
// history here or null, `gone` means pinned elsewhere but cleared here. `new` is
// only there for a pin made here that no other device has been told about yet.

const MAX_TEXT = 1000000; // bytes
const MAX_IMAGE = 10 * 1024 * 1024;
const MAX_IMAGES = 100 * 1024 * 1024; // of all pinned images together that this phone takes in
const MAX_PINNED = 1000;
const MAX_UNPINNED = 1000; // remembered for devices that were away
const MAX_NUMBER = 2 ** 31;
const PAGE = 500;
const PART = 30000; // can be divided by 3, so that parts are also parts of one Base64 text
const PARTS = 8; // for one question
const MAX_AGE = 10 * 365 * 24 * 60 * 60;
const PINNED = 1;
const HAVE = 2;

const isText = id => id[0] === 't';
const typeOf = id => (isText(id) ? 'text' : 'image');
const fits = (id, size) => size > 0 && size <= (isText(id) ? MAX_TEXT : MAX_IMAGE);

// The hash as the phone's own code writes it, in the letters of the messages.
const letters = hex => {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
  let bits = '';
  for (const digit of hex) bits += parseInt(digit, 16).toString(2).padStart(4, '0');
  let text = '';
  for (let at = 0; at < bits.length; at += 6) text += alphabet[parseInt(bits.slice(at, at + 6).padEnd(6, '0'), 2)];
  return text;
};

// The id of an item, or null for what is too large to be sent.
const nameOf = (type, hex, size) => (fits(type[0], size) ? type[0] + letters(hex) : null);

/* Changes by a person on this phone */

// The latest change goes to the end, so that the oldest ones can be forgotten first.
const put = (table, id, entry) => {
  delete table[id];
  table[id] = entry;
};

const pinnedCount = table => Object.values(table).reduce((sum, entry) => sum + entry.p, 0);

const forgetOldest = table => {
  const unpinned = Object.keys(table).filter(id => !table[id].p);
  for (const id of unpinned.slice(0, Math.max(0, unpinned.length - MAX_UNPINNED))) delete table[id];
};

// False when there are too many.
function pin(table, id, row, size) {
  const entry = table[id];
  if (entry?.p && !entry.gone) {
    entry.row = row;
    return true;
  }
  if ((!entry?.p && pinnedCount(table) >= MAX_PINNED) || entry?.n >= MAX_NUMBER) return false;
  put(table, id, {n: entry ? entry.n + 1 : 1, p: 1, row, gone: false, size, new: true});
  return true;
}

function unpin(table, id, keepRow = true) {
  const entry = table[id];
  if (entry.p) {
    put(table, id, {n: Math.min(entry.n + 1, MAX_NUMBER), p: 0, row: entry.row, gone: false, size: entry.size});
    forgetOldest(table);
  }
  if (!keepRow) table[id].row = null;
}

// Everything is deleted here, and only here.
function clear(table) {
  for (const entry of Object.values(table)) {
    entry.row = null;
    entry.gone = entry.p === 1;
  }
}

/* What another device says */

// With the same number the pin counts, but at the very last one the unpin:
// otherwise nobody could undo that pin.
const isNewer = (n, p, entry) => !entry || n > entry.n
  || (n === entry.n && (n < MAX_NUMBER ? p > entry.p : p < entry.p));

// Believes the other device if its entry is the newer one. Answers whether it was believed.
// `apart`: the two have not compared their tables yet. Then the other one cannot have known
// of a new pin here when it unpinned, so the pin stays and gets the larger number.
function take(table, id, n, p, size, apart = false) {
  const entry = table[id];
  if (apart && entry?.p && entry.new && !p && n >= entry.n && n < MAX_NUMBER) {
    entry.n = n + 1;
    return false;
  }
  if (!isNewer(n, p, entry) || (p && !entry?.p && pinnedCount(table) >= MAX_PINNED)) return false;
  put(table, id, {n, p, row: entry?.row ?? null, gone: false, size});
  if (!p) forgetOldest(table);
  return true;
}

// All that are connected know everything from here now.
const compared = table => Object.values(table).forEach(entry => { delete entry.new; });

// Pinned, and the content is not here yet.
const isWanted = entry => entry.p === 1 && entry.row === null && !entry.gone;

const imagesSize = table => Object.entries(table).reduce(
  (sum, [id, entry]) => sum + (!isText(id) && entry.p && entry.row !== null ? entry.size : 0), 0);

const hasRoom = (table, id) => isText(id) || imagesSize(table) + table[id].size <= MAX_IMAGES;

/* Messages */

// The table as it is sent. `give` says whether a content may be had from here.
const asState = (table, give = () => true) => Object.entries(table).map(([id, entry]) =>
  [id, entry.n, (entry.p ? PINNED : 0) | (entry.p && entry.row !== null && give(id) ? HAVE : 0), entry.size]);

// The messages for these entries, at least one. For a whole table the last one says so by
// having `ask`: true to get the other one's, false if this is the answer.
function pages(state, ask) {
  const result = [];
  let at = 0;
  do {
    result.push({op: 'pins', state: state.slice(at, at + PAGE)});
    at += PAGE;
  } while (at < state.length);
  if (ask !== undefined) result[result.length - 1].ask = ask;
  return result;
}

const whole = (value, least, most) => Number.isInteger(value) && value >= least && value <= most;
const isId = value => typeof value === 'string' && /^[ti][A-Za-z0-9_-]{43}$/.test(value);

const isEntry = value => Array.isArray(value) && value.length === 4 && isId(value[0]) && whole(value[1], 1, MAX_NUMBER)
  && whole(value[2], 0, 3) && value[2] !== HAVE && whole(value[3], 0, MAX_IMAGE) && fits(value[0], value[3]);

const base64Size = text => (text.length / 4) * 3 - (text.endsWith('==') ? 2 : text.endsWith('=') ? 1 : 0);

const isPart = ({part, at, size, sum, age, data}) => isId(part) && whole(size, 1, MAX_IMAGE) && fits(part, size)
  && whole(at, 0, size - 1) && at % PART === 0 && whole(age, 0, MAX_AGE)
  && typeof sum === 'string' && /^[A-Za-z0-9_-]{43}$/.test(sum)
  && typeof data === 'string' && data.length % 4 === 0 && /^[A-Za-z0-9+/]+={0,2}$/.test(data)
  && base64Size(data) === Math.min(PART, size - at);

// A message as it can be relied on, with its `kind`, or null for one that makes no sense.
// Entries of a table that make none are left out.
function read(body) {
  if (Array.isArray(body.state)) {
    const ask = typeof body.ask === 'boolean' ? body.ask : null;
    return {kind: 'state', entries: body.state.slice(0, 2 * PAGE).filter(isEntry), ask};
  }
  if ('get' in body) {
    const {get, at} = body;
    return isId(get) && whole(at, 0, MAX_IMAGE) && at % PART === 0 ? {kind: 'get', id: get, at} : null;
  }
  if ('none' in body) return isId(body.none) ? {kind: 'none', id: body.none} : null;
  if ('part' in body) return isPart(body) ? {...body, kind: 'part', id: body.part} : null;
  return null;
}

// The answer to one question: `data` is what follows `at`, up to PARTS parts of it.
function parts(id, {data, size, sum, age}, at) {
  const step = (PART / 3) * 4;
  const result = [];
  for (let from = 0; from < data.length; from += step) {
    result.push({
      op: 'pins', part: id, at: at + (from / 4) * 3, size, sum,
      age: Math.min(MAX_AGE, Math.max(0, Math.floor(age))), data: data.slice(from, from + step),
    });
  }
  return result;
}

// The tables of all accounts of this phone, from the encrypted list.
const parseTables = json => {
  const pins = json ? JSON.parse(json).pins : null;
  return pins && typeof pins === 'object' && !Array.isArray(pins) ? pins : {};
};

module.exports = {
  MAX_TEXT, MAX_IMAGE, MAX_IMAGES, MAX_PINNED, MAX_UNPINNED, PAGE, PART, PARTS, PINNED, HAVE,
  typeOf, letters, nameOf, pinnedCount, pin, unpin, clear, take, compared, isWanted, hasRoom, asState, pages, read, parts, parseTables,
};
