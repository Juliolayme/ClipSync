// Run with: node --test ClipCascade_Server/web-tests/link.test.mjs
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {loadScripts} from './load-scripts.mjs';

const {code} = JSON.parse(readFileSync(new URL('../../docs/v1/link_vectors.json', import.meta.url), 'utf8'));
const [address, hash] = [code.slice(0, code.indexOf('#')), code.slice(code.indexOf('#'))];
const android = 'Mozilla/5.0 (Linux; Android 14; RMX3301) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36';
const windows = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36';
const tablet = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36';

/** The page as link.js leaves it at this address. */
function page(href, {userAgent = android, finger = false, apple} = {}) {
  const parts = ['phone', 'apple', 'computer', 'incomplete'].map(linkState => ({dataset: {linkState}, hidden: true}));
  const shares = ['ready', 'insecure'].map(linkShare => ({dataset: {linkShare}, hidden: true}));
  const button = {href: '/'};
  const listeners = {};
  const window = {
    location: new URL(href), isSecureContext: href.startsWith('https:'), ClipCascadeApple: apple,
    matchMedia: query => ({matches: query === '(pointer: coarse)' && finger}),
    addEventListener(name, run) { listeners[name] = run; },
  };
  loadScripts(['link.js'], {window, navigator: {userAgent}, document: {
    getElementById: id => (assert.equal(id, 'open-app'), button),
    querySelectorAll: selector => ({'[data-link-state]': parts, '[data-link-share]': shares})[selector],
  }});
  return {
    button, listeners, window,
    get share() { return shares.filter(part => !part.hidden).map(part => part.dataset.linkShare).join(); },
    get shown() { return parts.filter(part => !part.hidden).map(part => part.dataset.linkState).join(); },
  };
}

test('on a phone the button hands the address and the code to the app unchanged', () => {
  const {button, shown} = page(code);
  assert.equal(shown, 'phone');
  assert.equal(button.href, `clipcascade://link?u=http%3A%2F%2F192.168.1.5%3A8080${hash}`);
  const opened = new URL(button.href);
  assert.equal(opened.searchParams.get('u'), 'http://192.168.1.5:8080');
  assert.equal(opened.hash, hash);
  assert.equal(page(`https://clip.example.com/link${hash}`).button.href, `clipcascade://link?u=https%3A%2F%2Fclip.example.com${hash}`);
});

test('a computer says to use the phone, and a tablet that calls itself a computer still gets the button', () => {
  assert.equal(page(code, {userAgent: windows}).shown, 'computer');
  assert.equal(page(code, {userAgent: tablet}).shown, 'computer');
  assert.equal(page(code, {userAgent: tablet, finger: true}).shown, 'phone');
});

test('an iPhone is told what it can do instead, whatever stands in the address, and Share only where it works', () => {
  const own = `https://clip.example.com/link${hash}`;
  for (const [href, share] of [[own, 'ready'], [code, 'insecure'], [address, 'insecure']]) {
    const opened = page(href, {userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) Safari/604.1', finger: true, apple: 'safari'});
    assert.deepEqual([opened.shown, opened.share], ['apple', share], href);
  }
  assert.equal(page(own).shown, 'phone');
});

test('with none, one or three more addresses the code is complete', () => {
  const short = hash.split(',').slice(0, 3).join(',');
  for (const more of ['', ',10.0.0.1', ',10.0.0.1,10.0.0.2,10.0.0.3']) assert.equal(page(address + short + more).shown, 'phone', more);
});

test('anything else after the # is not complete, on every device', () => {
  const [version, id, secret] = hash.slice(1).split(',');
  const broken = ['', '#', '#1', `#1,${id}`, `#1,${id},${secret.slice(1)}`, `#1,${id}x,${secret}`, `#1,${id.slice(1)},${secret}`,
    `#2,${id},${secret}`, `#${id},${secret}`, `#1,${id},${secret},`, `#1,${id},${secret},evil.example`,
    `#1,${id},${secret},10.0.0.1:80`, `#1,${id},${secret},1.1.1.1,1.1.1.2,1.1.1.3,1.1.1.4`,
    `#1,${id},${secret}&u=http://evil.example`, `#1,${id},${secret}#`, `#1,${id},${secret}\u0131`];
  assert.equal(version, '1');
  for (const part of broken) {
    for (const userAgent of [android, windows]) {
      const {shown, button} = page(address + part, {userAgent});
      assert.equal(shown, 'incomplete', part);
      assert.equal(button.href, '/', part);
    }
  }
});

test('a code opened later in the same tab counts', () => {
  const opened = page(address);
  assert.equal(opened.shown, 'incomplete');
  opened.window.location.hash = hash;
  opened.listeners.hashchange();
  assert.equal(opened.shown, 'phone');
  assert.ok(opened.button.href.endsWith(hash));
});

test('the script sends the code nowhere and keeps it nowhere', () => {
  const script = readFileSync(new URL('../ClipCascade_Backend/src/main/resources/static/assets/js/link.js', import.meta.url), 'utf8');
  assert.doesNotMatch(script, /fetch|XMLHttpRequest|sendBeacon|WebSocket|Storage|cookie|console|innerHTML/);
});
