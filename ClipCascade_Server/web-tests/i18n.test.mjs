// Run with: node --test ClipCascade_Server/web-tests/i18n.test.mjs
import assert from 'node:assert/strict';
import {readFileSync, readdirSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import test from 'node:test';
import {fileURLToPath} from 'node:url';

const resources = path.join(path.dirname(fileURLToPath(import.meta.url)), '../ClipCascade_Backend/src/main/resources');
const scripts = path.join(resources, 'static/assets/js');
const strings = createRequire(import.meta.url)(path.join(scripts, 'strings.js'));
const read = file => readFileSync(file, 'utf8');

const pages = ['static/index.html', ...readdirSync(path.join(resources, 'templates')).map(name => `templates/${name}`)]
  .map(name => ({name, html: read(path.join(resources, name)).replace(/<!--[\s\S]*?-->/g, '')}));
const ownScripts = readdirSync(scripts)
  .filter(name => !name.endsWith('.min.js') && !['strings.js', 'binary-protocol.js', 'relay-recipients.js'].includes(name))
  .map(name => ({name, code: read(path.join(scripts, name))}));

const placeholders = text => [...text.matchAll(/\{(\w+)\}/g)].map(match => match[1]).sort();
const attributeKeys = html => [...html.matchAll(/data-i18n-attr="([^"]+)"/g)]
  .flatMap(match => match[1].split(';').map(pair => pair.split(':')[1].trim()));
const decode = text => text.replace(/&amp;/g, '&').replace(/&#39;/g, "'").replace(/&quot;/g, '"');

test('English and Vietnamese have the same keys and no empty text', () => {
  assert.deepEqual(Object.keys(strings.vi).sort(), Object.keys(strings.en).sort());
  for (const [language, table] of Object.entries(strings)) {
    for (const [key, text] of Object.entries(table)) assert.ok(text.trim(), `${language} ${key} is empty`);
  }
});

test('both languages use the same placeholders', () => {
  for (const [key, text] of Object.entries(strings.en)) {
    assert.deepEqual(placeholders(strings.vi[key]), placeholders(text), key);
  }
});

test('counted strings have both forms', () => {
  for (const key of Object.keys(strings.en)) {
    if (key.endsWith('.one')) assert.ok(key.replace(/one$/, 'other') in strings.en, key);
    if (key.endsWith('.other')) assert.ok(key.replace(/other$/, 'one') in strings.en, key);
  }
});

test('every key used in the pages exists', () => {
  for (const {name, html} of pages) {
    const keys = [...html.matchAll(/data-i18n="([^"]*)"/g)].map(match => match[1]).concat(attributeKeys(html));
    assert.ok(keys.length > 0, `${name} has no translated text`);
    for (const key of keys) assert.ok(key in strings.en, `${name} uses unknown key ${key}`);
  }
});

test('the English text written in the pages matches the strings file', () => {
  for (const {name, html} of pages) {
    for (const [, key, text] of html.matchAll(/data-i18n="([^"]+)"[^>]*>([^<]*)</g)) {
      // The apps look for this exact text after a failed sign in; people see the translation.
      const expected = key === 'login.badCredentials' ? 'Bad credentials' : strings.en[key];
      assert.equal(decode(text.trim()), expected, `${name} ${key}`);
    }
  }
});

test('every key used in the scripts exists, and no string is left over', () => {
  const groups = new Set(Object.keys(strings.en).map(key => key.split('.')[0]));
  const used = new Set(pages.flatMap(({html}) => [...html.matchAll(/data-i18n="([^"]*)"/g)].map(match => match[1]).concat(attributeKeys(html))));
  for (const {name, code} of ownScripts) {
    for (const [, key] of code.matchAll(/["':]([a-z][A-Za-z]*\.[A-Za-z][A-Za-z0-9.]*)(?=["';])/g)) {
      if (!groups.has(key.split('.')[0])) continue;
      const known = key in strings.en ? [key] : [`${key}.one`, `${key}.other`];
      for (const found of known) assert.ok(found in strings.en, `${name} uses unknown key ${key}`);
      known.forEach(found => used.add(found));
    }
    // A key put together from parts would hide unused and misspelled ones from this test.
    for (const [text, group] of code.matchAll(/`([a-z][A-Za-z]*)\.\$\{/g)) assert.ok(!groups.has(group), `${name} builds a key: ${text}`);
  }
  const unused = Object.keys(strings.en).filter(key => !used.has(key));
  assert.deepEqual(unused, []);
});

test('every search box has its own name', () => {
  const names = ownScripts.flatMap(({code}) => [...code.matchAll(/searchKey: "([^"]+)"/g)].map(match => match[1]));
  assert.equal(names.length, ownScripts.reduce((sum, {code}) => sum + [...code.matchAll(/(?<!function )createDataTable\(/g)].length, 0));
  assert.deepEqual(names, [...new Set(names)]);
  assert.ok(!names.includes('common.search'));
});

test('no message sends people to a button that is not there', () => {
  // "Tải lại" / "Refresh" is only on the lists of users.
  const allowed = ['common.refresh', 'users.errorDelete'];
  for (const [key, text] of Object.entries(strings.vi)) {
    if (/tải lại/i.test(text)) assert.ok(allowed.includes(key), `${key}: ${text}`);
  }
  for (const [key, text] of Object.entries(strings.en)) if (/refresh/i.test(text)) assert.ok(allowed.includes(key), `${key}: ${text}`);
});

test('scripts use no browser pop-ups and never build HTML from data', () => {
  for (const {name, code} of ownScripts) {
    assert.doesNotMatch(code, /(?<![\w.])(?:window\.)?(?:alert|prompt|confirm)\(/, name);
    assert.doesNotMatch(code, /insertAdjacentHTML|outerHTML|document\.write|\beval\(/, name);
    // One exception: the administrator page fragment, which Thymeleaf has already escaped.
    const html = [...code.matchAll(/innerHTML[^\n]*/g)].map(match => match[0]);
    assert.deepEqual(html, name === 'advance.js' ? ['innerHTML = await response.text();'] : [], name);
  }
});

test('pages load nothing from other sites and have no inline event handlers', () => {
  for (const {name, html} of pages) {
    assert.doesNotMatch(html, /<(?:script|link|img)[^>]+(?:src|href)="(?:https?:)?\/\//, name);
    assert.doesNotMatch(html, /\son[a-z]+="/, name);
    assert.doesNotMatch(html, /<script(?![^>]*\bsrc=)/, `${name} has an inline script`);
  }
});
