// Rules of the snippets ("Mẫu câu"), kept apart from storage and screens.
// Described in docs/v1/GROUP1.md.
// Pure and CommonJS so the plain `node --test` suite can load it.
//
// snippet: {id, title, text}. The order of the list is the person's own.
const {normalizeSearch} = require('./HistoryRules');

const MAX_SNIPPETS = 500;
const MAX_TITLE = 80;
const MAX_TEXT = 10000;

// As people count: an emoji or a Vietnamese letter is one character.
const lengthOf = text => Array.from(text).length;

// Why this cannot be saved, or ''.
function snippetProblem({title, text}) {
  if (!text.trim()) return 'empty';
  if (lengthOf(text) > MAX_TEXT) return 'long';
  return lengthOf(title.trim()) > MAX_TITLE ? 'longTitle' : '';
}

// A new one comes first, where it is seen. A changed one stays where it is.
function putSnippet(snippets, {id, title, text}) {
  const snippet = {id, title: title.trim(), text};
  if (snippets.some(item => item.id === id)) return snippets.map(item => (item.id === id ? snippet : item));
  if (snippets.length >= MAX_SNIPPETS) throw Object.assign(new Error('Too many snippets'), {code: 'SNIPPETS_FULL'});
  return [snippet, ...snippets];
}

const removeSnippet = (snippets, id) => snippets.filter(item => item.id !== id);

// by: -1 is up, 1 is down.
function moveSnippet(snippets, id, by) {
  const from = snippets.findIndex(item => item.id === id);
  const to = from + by;
  if (from < 0 || to < 0 || to >= snippets.length) return snippets;
  const moved = [...snippets];
  [moved[from], moved[to]] = [moved[to], moved[from]];
  return moved;
}

// Written once for each snippet: a change makes a new object.
const searchable = new WeakMap();
const searchText = snippet => {
  if (!searchable.has(snippet)) searchable.set(snippet, normalizeSearch(`${snippet.title} ${snippet.text}`));
  return searchable.get(snippet);
};
function searchSnippets(snippets, query) {
  const needle = normalizeSearch(query);
  return needle ? snippets.filter(snippet => searchText(snippet).includes(needle)) : snippets;
}

// `{word}`, also of several words such as {tên khách}. It starts with a letter
// and has no signs in it, so that braces of a program stay what they are.
// `{{` is a brace that means nothing.
const SIGNS = '\\s{}()\\[\\]<>"\'`:;,.!?=&|$#@%^*+/\\\\~';
const PLACE = new RegExp(`\\{\\{|\\{([^\\d_\\-${SIGNS}](?:[^${SIGNS}]|[ ](?=[^${SIGNS}])){0,39})\\}`, 'g');

const pad = number => String(number).padStart(2, '0');
const AUTOMATIC = {
  'ngày': now => `${pad(now.getDate())}/${pad(now.getMonth() + 1)}/${now.getFullYear()}`,
  'giờ': now => `${pad(now.getHours())}:${pad(now.getMinutes())}`,
  date: now => `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`,
  time: now => `${pad(now.getHours())}:${pad(now.getMinutes())}`,
};
const nameOf = word => word.normalize('NFC').toLowerCase();
const automatic = word => AUTOMATIC[nameOf(word)];

// The words to ask for, each once, in the order of the text.
function wordsToFill(text) {
  const words = new Map();
  for (const [, word] of text.matchAll(PLACE)) {
    if (word && !automatic(word) && !words.has(nameOf(word))) words.set(nameOf(word), word);
  }
  return [...words.values()];
}

// The finished text. Values go in as they are, also when they hold braces.
// A word without a value stays as it is written, so that nobody overlooks it.
function fillSnippet(text, values, now) {
  const given = new Map(Object.entries(values).map(([word, value]) => [nameOf(word), value]));
  return text.replace(PLACE, (whole, word) => (!word ? '{' : automatic(word)?.(now) ?? (given.get(nameOf(word)) || whole)));
}

// A damaged list is an error: starting over here would lose the good ones.
function parseSnippets(json) {
  if (!json) return [];
  const {snippets} = JSON.parse(json);
  if (!Array.isArray(snippets) || snippets.some(item => typeof item?.id !== 'string' || typeof item.text !== 'string')) {
    throw new Error('Unreadable snippets');
  }
  return snippets.map(item => ({...item, title: item.title ?? ''}));
}

const serializeSnippets = snippets => JSON.stringify({version: 1, snippets});

module.exports = {
  MAX_SNIPPETS, MAX_TITLE, MAX_TEXT, lengthOf, snippetProblem, putSnippet, removeSnippet, moveSnippet, searchSnippets,
  wordsToFill, fillSnippet, parseSnippets, serializeSnippets,
};
