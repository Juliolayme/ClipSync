// The snippets ("Mẫu câu") of this phone. The list is read and written as a
// whole through the native module Snippets, which encrypts it with a key of
// its own. Nothing is shown as saved before it is on the disk.
import {NativeModules} from 'react-native';
import {useEffect, useSyncExternalStore} from 'react';
import {moveSnippet, parseSnippets, putSnippet, removeSnippet, serializeSnippets} from './SnippetRules';

const store = NativeModules.Snippets;

let state = {status: 'loading', snippets: []};
const listeners = new Set();
let queue = Promise.resolve();

const publish = next => {
  state = next;
  listeners.forEach(listener => listener());
};

const enqueue = task => {
  const result = queue.then(task);
  queue = result.catch(() => {});
  return result;
};

const load = async () => {
  if (state.status === 'ready') return state.snippets;
  try {
    const snippets = parseSnippets(await store.read());
    publish({status: 'ready', snippets});
    return snippets;
  } catch (error) {
    // The list may only be locked for a moment, so nothing may replace it.
    publish({status: 'unavailable', snippets: []});
    throw error;
  }
};

const change = action => enqueue(async () => {
  const before = await load();
  const snippets = action(before);
  if (snippets === before) return;
  await store.write(serializeSnippets(snippets));
  publish({status: 'ready', snippets});
});

export const refreshSnippets = () => enqueue(load).catch(() => {});

export const newSnippetId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
export const saveSnippet = snippet => change(snippets => putSnippet(snippets, snippet));
export const deleteSnippet = id => change(snippets => removeSnippet(snippets, id));
export const moveSnippetBy = (id, by) => change(snippets => moveSnippet(snippets, id, by));

// The way out when the saved ones can never be unlocked again.
export const clearSnippets = () => enqueue(async () => {
  await store.clear();
  publish({status: 'ready', snippets: []});
});

// What somebody is writing right now. It stays while they look at another tab.
let draft = null;
export const readDraft = () => draft;
export const keepDraft = next => { draft = next; };

const subscribe = listener => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export function useSnippets() {
  const value = useSyncExternalStore(subscribe, () => state);
  useEffect(() => { refreshSnippets(); }, []);
  return value;
}
