// Checks on Android sources that no JavaScript test can run.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {fileErrorKey} = require('../FileErrors.js');
const {STRINGS} = require('../Strings.js');
const main = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../android/app/src/main');
const read = name => fs.readFileSync(path.join(main, name), 'utf8');

test('nothing is copied to a cloud backup or to a new phone', () => {
  const manifest = read('AndroidManifest.xml');
  assert.match(manifest, /android:allowBackup="false"/);
  assert.match(manifest, /android:dataExtractionRules="@xml\/data_extraction_rules"/);
  const rules = read('res/xml/data_extraction_rules.xml');
  assert.doesNotMatch(rules, /<include/);
  for (const part of ['cloud-backup', 'device-transfer']) {
    const [, body] = new RegExp(`<${part}>([^]*?)</${part}>`).exec(rules);
    const excluded = [...body.matchAll(/<exclude domain="(\w+)" path="\."/g)].map(match => match[1]).sort();
    assert.deepEqual(excluded, ['database', 'device_database', 'device_file', 'device_root', 'device_sharedpref',
      'external', 'file', 'root', 'sharedpref'], part);
  }
});

test('every reason why files are not saved has a sentence in both languages', () => {
  const codes = [...read('java/com/clipcascade/NativeBridgeModule.kt').matchAll(/-> "(STORAGE_FULL|FOLDER_NO_ACCESS)"|reject\("(FILE_TOO_LARGE)"/g)]
    .map(match => match[1] || match[2]);
  assert.deepEqual(codes.sort(), ['FILE_TOO_LARGE', 'FOLDER_NO_ACCESS', 'STORAGE_FULL']);
  const keys = [...codes, 'FILES_GONE', 'ERROR', undefined].map(code => fileErrorKey(code && {code}));
  assert.equal(new Set(keys).size, 5, 'only the unknown ones share a sentence');
  for (const key of keys) assert.ok(STRINGS.en[key] && STRINGS.vi[key], key);
});

test('the tile tells apart what is switched off', () => {
  const activity = read('java/com/clipcascade/QuickSendActivity.kt');
  const text = result => new RegExp(`"${result}" -> show\\(R\\.string\\.(\\w+)`).exec(activity)?.[1];
  const vietnamese = name => new RegExp(`name="${name}">([^<]+)<`).exec(read('res/values-vi/strings.xml'))[1];
  // The same words as the button in the app.
  assert.equal(vietnamese(text('sendOff')), STRINGS.vi['send.result.sendOff']);
  assert.equal(vietnamese(text('typeOff')), STRINGS.vi['send.result.typeOff']);
});
