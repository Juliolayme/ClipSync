// Run with: node --test ClipCascade_Server/web-tests/iphone.test.mjs
import assert from 'node:assert/strict';
import {existsSync, readFileSync} from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import {fileURLToPath} from 'node:url';
import {loadScripts} from './load-scripts.mjs';

const resources = path.join(path.dirname(fileURLToPath(import.meta.url)), '../ClipCascade_Backend/src/main/resources');
const read = name => readFileSync(path.join(resources, name), 'utf8');

/** What theme.js says about this browser, in its window and for app.css. */
function kind(navigator) {
  const root = {dataset: {}};
  const window = loadScripts(['theme.js'], {navigator,
    document: {documentElement: root, querySelector: () => null, querySelectorAll: () => [], addEventListener() {}}, // It runs in the head, before the rest is there.
    window: {matchMedia: () => ({matches: false, addEventListener() {}})}});
  assert.equal(root.dataset.apple, window.ClipCascadeApple);
  assert.equal(root.dataset.theme, 'light');
  return window.ClipCascadeApple;
}

test('only iPhones and iPads count as such, and it is known where the page is open', () => {
  const webKit = 'AppleWebKit/605.1.15 (KHTML, like Gecko)';
  const iPhone = `Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) ${webKit}`;
  const mac = `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) ${webKit} Version/17.5 Safari/605.1.15`;
  for (const [navigator, expected] of [
    [{userAgent: `${iPhone} Version/17.5 Mobile/15E148 Safari/604.1`, maxTouchPoints: 5, standalone: false}, 'safari'],
    [{userAgent: `${iPhone} CriOS/126.0 Mobile/15E148 Safari/604.1`, maxTouchPoints: 5, standalone: false}, 'safari'],
    [{userAgent: `${iPhone} Mobile/15E148`, maxTouchPoints: 5, standalone: true}, 'home'],
    [{userAgent: `${iPhone} Mobile/15E148 Zalo`, maxTouchPoints: 5, standalone: false}, 'inside'],
    [{userAgent: mac, maxTouchPoints: 5, standalone: false}, 'safari'],
    [{userAgent: mac, maxTouchPoints: 0}, undefined],
    [{userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36', maxTouchPoints: 10}, undefined],
    [{userAgent: 'Mozilla/5.0 (Linux; Android 14; RMX3301) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36', maxTouchPoints: 5}, undefined],
  ]) assert.equal(kind(navigator), expected, navigator.userAgent);
});

test('an icon made on the Share page opens the Share page, and every other one the main page', () => {
  const manifestOf = name => JSON.parse(read(`static${/<link rel="manifest" href="([^"]+)"/.exec(read(name))[1]}`));
  const share = manifestOf('templates/share.html');
  assert.deepEqual([share.start_url, share.id, share.scope, share.display], ['/share', '/share', '/', 'standalone']);
  for (const name of ['static/index.html', 'templates/login.html', 'templates/link.html', 'templates/get.html', 'templates/give.html']) {
    const main = manifestOf(name);
    assert.deepEqual([main.start_url, main.id, main.scope], ['/', '/', '/'], name);
  }
  for (const {src} of share.icons) assert.ok(existsSync(path.join(resources, 'static', src)), src);
  assert.match(read('templates/share.html'), /rel="apple-touch-icon"/);
  assert.match(read('templates/share.html'), /name="apple-mobile-web-app-title" data-i18n-attr="content:apple.iconName"/);
});

test('words for an iPhone are marked as such in every page', () => {
  for (const name of ['static/index.html', ...['share', 'link', 'get', 'give', 'login'].map(page => `templates/${page}.html`)]) {
    for (const [tag] of read(name).matchAll(/<(?:h2|p|li|span|div)[^>]*data-i18n="apple\.[^>]*>/g)) {
      assert.ok(/class="[^"]*\bon-(?:apple|safari|inside)\b/.test(tag) || /data-i18n="apple\.(?:heading|scan|noApp)"/.test(tag), `${name}: ${tag}`);
    }
  }
});
