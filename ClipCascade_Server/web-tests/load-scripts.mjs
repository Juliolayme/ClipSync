/* Runs the page's own scripts in Node, with stand-ins for the parts of the browser they use. */
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const scripts = path.join(path.dirname(fileURLToPath(import.meta.url)), '../ClipCascade_Backend/src/main/resources/static/assets/js');
const require = createRequire(import.meta.url);

/** globals are what the scripts see besides Node's own names. Returns the window they fill in. */
export function loadScripts(names, globals = {}) {
  const window = {
    location: {protocol: 'http:', host: 'server.test'}, addEventListener() {},
    ClipCascadeBinary: require(path.join(scripts, 'binary-protocol.js')), ...globals.window,
  };
  const all = {document: {hidden: false, addEventListener() {}}, ...globals, window};
  Object.assign(all, {ClipCascadeBinary: window.ClipCascadeBinary, ClipCascadeRelay: relay(window.ClipCascadeBinary)});
  for (const name of names) {
    new Function(...Object.keys(all), readFileSync(path.join(scripts, name), 'utf8'))(...Object.values(all));
  }
  return window;
}
function relay(binary) {
  const root = {ClipCascadeBinary: binary};
  new Function('globalThis', 'module', readFileSync(path.join(scripts, 'relay-recipients.js'), 'utf8'))(root, undefined);
  return root.ClipCascadeRelay;
}

/** Moves mocked timers forward, letting the promises in between finish. */
export async function pass(timers, ms) {
  for (let left = ms; left >= 0; left -= 50) {
    await settle();
    timers.tick(Math.min(50, left));
  }
  await settle();
}
export async function settle() {
  for (let i = 0; i < 20; i++) await Promise.resolve();
  await new Promise(resolve => setImmediate(resolve));
}
