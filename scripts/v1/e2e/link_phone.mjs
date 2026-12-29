// The phone's own JavaScript for signing in with a code (LinkCode.js, LinkSession.js, ServerDiscovery.js)
// against a real server. What Android adds is replaced by a few lines: the keys, the certificates and the cookies.
//
//   node link_phone.mjs '{"text": "<what the QR code says>", "name": "…", "folder": "<for two copied files>"}'
//
// Says what happens in lines of JSON. The line "cancel" on its input is the Cancel button.
import crypto from 'node:crypto';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import readline from 'node:readline';
import {fileURLToPath, pathToFileURL} from 'node:url';

const SOURCE = fileURLToPath(new URL('../../../ClipCascade_Mobile/src/', import.meta.url));
const {text, name, folder} = JSON.parse(process.argv[2]);
const {parseLinkCode} = createRequire(import.meta.url)(path.join(SOURCE, 'LinkCode.js'));

// Metro finds './ServerAddress' without an ending and reads .js files as modules; node does neither.
const load = async file => {
  mkdirSync(folder, {recursive: true});
  const copy = path.join(folder, file.replace(/\.js$/, '.mjs'));
  writeFileSync(copy, readFileSync(path.join(SOURCE, file), 'utf8')
    .replace(/from '\.\/(\w+)'/g, (_, part) => `from ${JSON.stringify(pathToFileURL(path.join(SOURCE, `${part}.js`)).href)}`));
  return import(pathToFileURL(copy).href);
};
const {signInWithLink} = await load('LinkSession.js');
const {discoverServer} = await load('ServerDiscovery.js');

const say = message => console.log(JSON.stringify(message));

const cookies = new Map();
const underWay = new Set(); // The app does not wait for everything it says, but goes on running. This does not.
const fetchWithCookies = (url, init) => {
  const answer = fetchOnce(url, init);
  underWay.add(answer);
  return answer;
};
const fetchOnce = async (url, init = {}) => {
  const headers = {...init.headers};
  if (cookies.size && init.credentials !== 'omit') headers.Cookie = [...cookies].map(pair => pair.join('=')).join('; ');
  const response = await fetch(url, {...init, headers});
  for (const line of response.headers.getSetCookie()) {
    const [pair] = line.split(';');
    cookies.set(pair.slice(0, pair.indexOf('=')), pair.slice(pair.indexOf('=') + 1));
  }
  return response;
};

// link/LinkCrypto.kt, written once more from docs/v1/LINK.md.
const hkdf = (secret, info) => Buffer.from(crypto.hkdfSync('sha256', Buffer.from(secret, 'base64url'), Buffer.alloc(32), info, 32));
const keys = {
  start: async secret => JSON.stringify({
    claimKey: hkdf(secret, 'clipcascade link claim v1').toString('base64url'),
    ticket: crypto.randomBytes(32).toString('base64url'),
  }),
  openBox: async (secret, box) => {
    const bytes = Buffer.from(box, 'base64url');
    const cipher = crypto.createDecipheriv('aes-256-gcm', hkdf(secret, 'clipcascade link box v1'), bytes.subarray(0, 12));
    cipher.setAAD(Buffer.from('clipcascade link v1')).setAuthTag(bytes.subarray(-16));
    return Buffer.concat([cipher.update(bytes.subarray(12, -16)), cipher.final()]).toString();
  },
};

const cancel = new AbortController();
readline.createInterface({input: process.stdin}).on('line', line => { if (line === 'cancel') cancel.abort(); });

const code = parseLinkCode(text);
if (!code) {
  say({event: 'end', reason: 'incomplete'});
  process.exit(0);
}
say({event: 'question', addresses: code.addresses.map(({url}) => url)});
const result = await signInWithLink({
  code, name, signal: cancel.signal, crypto: keys, certificate: '',
  tls: {configure: async () => {}, probe: async () => 'unknown'},
  fetchRequest: fetchWithCookies,
  clearCookies: async () => cookies.clear(),
  agreesToPlain: async url => { say({event: 'plain', url}); return true; },
  onNumber: number => say({event: 'number', number}),
});
if (!result.reason) {
  // As App.js goes on: is the session good, and what are the settings of this server?
  result.session = await (await fetchWithCookies(`${result.address}/validate-session`)).text();
  result.settings = await discoverServer({server_url: result.address}, fetchWithCookies);
}
await Promise.allSettled(underWay);
say({event: 'end', ...result, cookies: Object.fromEntries(cookies)});
process.exit(0);
