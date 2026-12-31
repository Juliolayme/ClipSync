// What this phone remembers about accounts after signing out, docs/v1/KEYS.md,
// section 6. Nothing in it is secret. Pure and CommonJS so the plain
// `node --test` suite can load it.
//
// {"<username>": {"v": 1 or 2, "replaced": ["<keyId>", …], "keys": {"<address>": "<keyId>"}}}
//   v         the highest one that a sign-in with this name ever had here
//   replaced  names of keys that this phone had and that were replaced since
//   keys      the last one at each address, to notice that it was replaced
const MOST_NAMES = 100;
const MOST_REPLACED = 20;
const MOST_ADDRESSES = 8;

const isKeyId = value => typeof value === 'string' && /^[\w-]{11}$/.test(value);
const isObject = value => !!value && typeof value === 'object' && !Array.isArray(value);

function read(text) {
  let saved;
  try {
    saved = JSON.parse(text);
  } catch {
    saved = null;
  }
  const notes = new Map();
  for (const [name, note] of Object.entries(isObject(saved) ? saved : {})) {
    if (!isObject(note) || ![1, 2].includes(note.v)) continue;
    notes.set(name, {
      v: note.v,
      replaced: Array.isArray(note.replaced) ? note.replaced.filter(isKeyId) : [],
      keys: new Map(Object.entries(isObject(note.keys) ? note.keys : {}).filter(([, keyId]) => isKeyId(keyId))),
    });
  }
  return notes;
}

const write = notes => JSON.stringify(Object.fromEntries([...notes].map(([name, {v, replaced, keys}]) =>
  [name, {v, ...(v === 2 ? {replaced, keys: Object.fromEntries(keys)} : {})}])));

// null for a name that never signed in here.
const noteOf = (text, username) => read(text).get(username) ?? null;

// After a sign-in, and when the server was found at another address.
function noted(text, {username, v, address, keyId}) {
  const notes = read(text);
  const before = notes.get(username) ?? {v: 1, replaced: [], keys: new Map()};
  const note = {v: Math.max(before.v, v), replaced: before.replaced, keys: before.keys};
  if (keyId) {
    const had = note.keys.get(address);
    if (had && had !== keyId) note.replaced = [...note.replaced.filter(one => one !== had), had].slice(-MOST_REPLACED);
    note.keys.delete(address);
    note.keys = new Map([...note.keys, [address, keyId]].slice(-MOST_ADDRESSES));
  }
  notes.delete(username);
  notes.set(username, note);
  while (notes.size > MOST_NAMES) {
    const [older] = [...notes].find(([name, {v: way}]) => way === 1 && name !== username) ?? [...notes][0];
    notes.delete(older);
  }
  return write(notes);
}

module.exports = {noteOf, noted};
