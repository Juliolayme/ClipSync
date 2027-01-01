/*
 * The real Share page in Chrome for the emulator check. Needs only Node and an installed Chrome.
 *
 *   node share_browser.mjs <download folder> [--window]
 *
 * With --window it can be seen, and has its own windows for choosing where to save.
 * Reads one JSON command a line, {goto} or {run} or {press} or {wait} or {files} or {folder}, and answers with one line, see share_partner.py.
 */
import {spawn} from 'node:child_process';
import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
import readline from 'node:readline';

const isSeen = process.argv.includes('--window');
const chrome = spawn(process.env.CHROME || 'google-chrome', [
  // Without this first switch, direct connections depend on the machine's mDNS service.
  '--disable-features=WebRtcHideLocalIpsWithMdns', ...(isSeen ? ['--window-size=900,900', '--window-position=0,0'] : ['--headless=new']), '--remote-debugging-pipe', '--no-sandbox', '--no-first-run', '--disable-gpu',
  `--user-data-dir=${mkdtempSync(path.join(tmpdir(), 'chrome-'))}`, 'about:blank',
], {stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe']});
chrome.on('exit', code => { console.error(`Chrome stopped with code ${code}`); process.exit(1); });
let nextId = 0;
let buffer = '';
const waiting = new Map();
chrome.stdio[4].setEncoding('utf8').on('data', chunk => {
  const parts = (buffer + chunk).split('\0');
  buffer = parts.pop();
  for (const message of parts.map(part => JSON.parse(part))) {
    const asked = waiting.get(message.id);
    waiting.delete(message.id);
    if (message.method === 'Page.javascriptDialogOpening') call('Page.handleJavaScriptDialog', {accept: true}, message.sessionId); // "Leave the page?"
    if (message.method === 'Runtime.exceptionThrown') console.error('In the page:', message.params.exceptionDetails.exception?.description);
    if (message.error) asked?.reject(new Error(message.error.message));
    else asked?.resolve(message.result);
  }
});
const call = (method, params = {}, sessionId = undefined) => new Promise((resolve, reject) => {
  const id = ++nextId;
  waiting.set(id, {resolve, reject});
  chrome.stdio[3].write(`${JSON.stringify({id, method, params, sessionId})}\0`);
});
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

const {targetId} = await call('Target.createTarget', {url: 'about:blank'});
const {sessionId} = await call('Target.attachToTarget', {targetId, flatten: true});
for (const domain of ['Page', 'Runtime']) await call(`${domain}.enable`, {}, sessionId);
await call('Browser.setDownloadBehavior', {behavior: 'allow', downloadPath: process.argv[2]});
// Nobody can press the buttons of a file picker here, so files go through memory to the downloads.
await call('Page.addScriptToEvaluateOnNewDocument', {source: `${isSeen ? '' : 'delete window.showSaveFilePicker; delete window.showDirectoryPicker;'}
  localStorage.setItem('clipcascade-language', 'vi');`}, sessionId);

async function run(expression) {
  const {result, exceptionDetails} = await call('Runtime.evaluate', {expression, awaitPromise: true, returnByValue: true, userGesture: !isSeen}, sessionId);
  if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || exceptionDetails.text);
  return result.value ?? null;
}
const commands = {
  async goto({goto}) {
    await call('Page.navigate', {url: 'about:blank'}, sessionId);
    await sleep(300);
    await call('Page.navigate', {url: goto}, sessionId);
    return commands.wait({wait: `location.href !== 'about:blank' && document.readyState === 'complete'`, seconds: 20});
  },
  run: command => run(command.run),
  async press({press}) {
    const [x, y] = await run(`(() => { const node = document.querySelector(${JSON.stringify(press)}); node.scrollIntoView({block: 'center'});
      const {left, top, width, height} = node.getBoundingClientRect(); const place = [left + width / 2, top + height / 2];
      if (node.disabled || !node.contains(document.elementFromPoint(...place))) throw new Error('Nobody can press ' + node.outerHTML); return place; })()`);
    for (const type of ['mousePressed', 'mouseReleased']) await call('Input.dispatchMouseEvent', {type, x, y, button: 'left', clickCount: 1}, sessionId);
    return true;
  },
  /** What the expression gives once that is something. */
  async wait({wait, seconds}) {
    for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(100)) {
      const value = await run(wait).catch(() => null); // The page may be changing.
      if (value) return value;
    }
    throw new Error(`Not within ${seconds} s: ${wait}\n${await run('location.pathname + "\\n" + document.body.innerText.slice(0, 1500)')}`);
  },
  folder: ({folder, input = 'share-folder'}) => commands.files({files: [folder], input}),
  async files({files, input = 'share-files'}) {
    const {result} = await call('Runtime.evaluate', {expression: `document.getElementById('${input}')`}, sessionId);
    await call('DOM.setFileInputFiles', {objectId: result.objectId, files}, sessionId);
    return true;
  },
};
console.log(JSON.stringify({value: 'ready'}));
let line = Promise.resolve();
readline.createInterface({input: process.stdin}).on('line', text => {
  const command = JSON.parse(text);
  line = line.then(() => commands[Object.keys(command)[0]](command)).then(value => ({value}), error => ({error: error.message}))
    .then(answer => console.log(JSON.stringify(answer)));
}).on('close', () => {
  chrome.removeAllListeners('exit');
  chrome.kill();
  process.exit(0);
});
