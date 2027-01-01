import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const {STRINGS, translate} = require('../Strings.js');
const {en, vi} = STRINGS;

const placeholders = text => [...text.matchAll(/\{(\w+)\}/g)].map(match => match[1]).sort();
const has = key => key in en || (`${key}.one` in en && `${key}.other` in en);

const sources = ['.', 'components', 'screens'].flatMap(folder =>
  fs.readdirSync(path.join(root, folder))
    .filter(name => name.endsWith('.js') && name !== 'Strings.js')
    .map(name => [name, fs.readFileSync(path.join(root, folder, name), 'utf8')]));

test('both languages have the same keys', () => {
  assert.deepEqual(Object.keys(vi).sort(), Object.keys(en).sort());
});

test('no text is empty and both languages use the same placeholders', () => {
  for (const key of Object.keys(en)) {
    assert.ok(en[key].trim() && vi[key].trim(), key);
    // "1 file" may spell the number out in either language.
    // The help for snippets names words to type, which differ between the languages.
    if (!key.endsWith('.one') && key !== 'snippets.fieldHelp') assert.deepEqual(placeholders(vi[key]), placeholders(en[key]), key);
  }
});

test('every .one has its .other', () => {
  for (const key of Object.keys(en)) {
    const base = key.replace(/\.(one|other)$/, '');
    if (base !== key) assert.ok(`${base}.one` in en && `${base}.other` in en, key);
  }
});

test('every key used in the code exists', () => {
  const missing = [];
  let used = 0;
  for (const [name, source] of sources) {
    for (const match of source.matchAll(/\bt\(\s*'([^']+)'/g)) {
      used += 1;
      if (!has(match[1])) missing.push(`${name}: ${match[1]}`);
    }
    // Keys passed around before they are translated.
    for (const match of source.matchAll(/'((?:common|tab|start|login|scan|link|pair|devices|signOut|sync|send|share|links|files|notify|history|filter|sensitive|clean|snippets|pause|settings|guide|update|report)\.[A-Za-z.]+)'/g)) {
      if (!has(match[1])) missing.push(`${name}: ${match[1]}`);
    }
  }
  assert.ok(used > 100, `found only ${used} uses`);
  assert.deepEqual(missing, []);
});

test('keys built from a value exist for every value', () => {
  const expected = {
    'tab.': ['home', 'history', 'share', 'settings'],
    'history.': ['now', 'minutes', 'hours', 'days'],
    'sync.': ['connected', 'connecting', 'reconnecting', 'signedOut', 'stopped', 'starting', 'stopping'],
    'send.result.': ['sent', 'noDevice', 'empty', 'tooLarge', 'typeOff', 'sendOff', 'notConnected', 'notRunning',
      'superseded', 'timeout', 'failed'],
    'filter.': ['all', 'text', 'link', 'image', 'pinned'],
    'sensitive.kind.': ['otp', 'card', 'key'],
    'sensitive.mode.': ['hide', 'skip', 'normal'],
    'report.part.': ['version', 'system', 'language', 'settings', 'connection', 'errors', 'permissions', 'room', 'log'],
    'report.place.': ['home', 'internet'],
    'report.port.': ['usual', 'another'],
    'report.permission.': ['notifications', 'battery', 'overlay', 'readLogs', 'camera', 'storage'],
    'share.phase.': ['waiting', 'asking', 'connecting'],
    'share.end.': ['signedOut', 'signedOutThere'],
    'login.error.': ['signedOut'],
    'links.problem.': ['sync', 'server', 'off', 'links', 'plain'],
    'links.receiveProblem.': ['tooMany', 'off', 'offline'],
    'links.ended.': ['usedUp', 'expired', 'gone'],
    'devices.kind.': ['windows', 'mac', 'linux', 'android', 'computer'],
    'devices.unnamed.': ['windows', 'mac', 'linux', 'android', 'computer', 'unknown'],
    'devices.error.': ['connection', 'server', 'needsUpdate', 'signIn'],
  };
  for (const [prefix, names] of Object.entries(expected)) {
    for (const name of names) assert.ok(has(prefix + name), prefix + name);
  }
});

test('English shows no Vietnamese letters and Vietnamese is really translated', () => {
  const same = Object.keys(en).filter(key => en[key] === vi[key]);
  assert.deepEqual(same, []);
  for (const key of Object.keys(en)) assert.doesNotMatch(en[key], /[ăâđêôơưạ-ỹ]/i, key);
});

test('texts carry no emoji in place of icons', () => {
  for (const table of [en, vi]) {
    for (const [key, text] of Object.entries(table)) assert.doesNotMatch(text, /\p{Extended_Pictographic}/u, key);
  }
});

test('lookup fills in values, picks the plural and falls back', () => {
  assert.equal(translate('en', 'files.available', {count: 1}), '1 file is ready to save.');
  assert.equal(translate('en', 'files.available', {count: 3}), '3 files are ready to save.');
  assert.equal(translate('vi', 'files.available', {count: 3}), 'Có 3 tệp chờ bạn lưu.');
  assert.equal(translate('vi', 'sync.account', {username: 'an', server: 'a.b'}), 'an tại a.b');
  assert.equal(translate('fr', 'common.close'), 'Close');
  assert.equal(translate('en', 'no.such.key'), 'no.such.key');
  assert.equal(translate('en', 'sync.directSending', {progress: '$&'}), 'Sending $&');
});

test('the computer and the web page call the button for scanning by its name', () => {
  const repository = path.join(root, '../..');
  for (const file of ['ClipCascade_Desktop/src/i18n.py',
    'ClipCascade_Server/ClipCascade_Backend/src/main/resources/static/assets/js/strings.js']) {
    const source = fs.readFileSync(path.join(repository, file), 'utf8');
    for (const table of [en, vi]) assert.ok(source.includes(`“${table['scan.action']}”`), `${file}: ${table['scan.action']}`);
  }
});

test('native texts exist in both languages with the same placeholders', () => {
  const read = folder => Object.fromEntries(
    [...fs.readFileSync(path.join(root, 'android/app/src/main/res', folder, 'strings.xml'), 'utf8')
      .matchAll(/<string name="(\w+)"([^>]*)>([^<]*)<\/string>/g)]
      .filter(match => !match[2].includes('translatable="false"'))
      .map(match => [match[1], match[3]]));
  const english = read('values');
  const vietnamese = read('values-vi');
  assert.ok(Object.keys(english).length > 10);
  assert.deepEqual(Object.keys(vietnamese).sort(), Object.keys(english).sort());
  for (const key of Object.keys(english)) {
    const marks = text => text.match(/%\d?\$?[sd]/g) || [];
    assert.deepEqual(marks(vietnamese[key]), marks(english[key]), key);
  }
});
