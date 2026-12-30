import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const here = path.dirname(fileURLToPath(import.meta.url));
const {syncState, syncDetail, directStatus} = require('../SyncStatus.js');
const {STRINGS} = require('../Strings.js');

test('the state follows the service and the connection', () => {
  assert.equal(syncState({running: 'false', connection: 'true'}), 'stopped', 'a dead service is never connected');
  assert.equal(syncState({running: 'true', connection: 'false'}), 'connecting');
  assert.equal(syncState({running: 'true', connection: undefined}), 'connecting');
  assert.equal(syncState({running: 'true', connection: 'true'}), 'connected');
  assert.equal(syncState({running: 'true', connection: 'lost'}), 'reconnecting');
  assert.equal(syncState({running: 'false', changing: true}), 'starting');
  assert.equal(syncState({running: 'true', connection: 'true', changing: true}), 'stopping');
  const message = '❌ JSON Parse error: Unexpected character: <; retrying…';
  assert.equal(syncState({running: 'true', connection: 'lost', message}), 'signedOut', 'trying again does not help');
  assert.equal(syncState({running: 'false', connection: 'lost', message}), 'stopped');
});

test('a healthy service needs no explanation', () => {
  for (const message of ['', undefined, '✅ Connected', '✅ Disconnected', 'Disconnected']) {
    assert.equal(syncDetail(message), null, String(message));
  }
});

test('messages of the service get the right explanation', () => {
  const cases = {
    '✅ Connected - ⏳ Loading files…': 'loadingFiles',
    '✅ Connected - ⏳ Loading image…': 'loadingImage',
    '❌ JSON Parse error: Unexpected character: <; retrying…': 'signInExpired',
    '❌ Server discovery failed (401); retrying…': 'signInExpired',
    '❌ Server discovery failed (502); retrying…': 'cannotReach',
    '❌ Network request failed; retrying…': 'cannotReach',
    '❌ Another device answers at the address of the server; retrying…': 'stranger',
    '❌ WebSocket Error: Failed to connect to /10.0.0.1:8080': 'cannotReach',
    '⚠️ WebSocket Close (1006): No close reason received. Check network and server/proxy logs.': 'cannotReach',
    '⚠️ Outbound clipboard ignored: size (5 bytes) exceeds limits; Server max size (1 bytes)': 'tooLargeToSend',
    '⚠️ Inbound clipboard ignored: size (5 bytes) exceeds limits': 'tooLargeToReceive',
    '⚠️ Incoming clipboard ignored: original content exceeds the local size limit.': 'tooLargeToReceive',
    '⚠️ Clipboard not sent: content exceeds connected peers’ receive limits.': 'tooLargeToSend',
    '❌ Inbound Error: Error: Encryption must be enabled on all devices if enabled. JSON parsing failed: JSON Parse error: x': 'encryption',
    '❌ Inbound Error: Error: Encryption settings differ between devices': 'encryption',
    '❌ P2P Inbound Error: Error: bad': 'receiveFailed',
    '❌ Inbound Error: Error: Android could not copy this text because it is too large for a system clipboard transaction.': 'tooLargeForAndroid',
    '❌ Inbound Error: Error: The image is too large for this phone': 'tooLargeForAndroid',
    '❌ Share failed: Error: Share expired during startup. Share it again.': 'sendFailed',
    '❌ Outbound Error: Error: x': 'sendFailed',
    '❌ Error: Error: Sync is still stopping. Wait and try again. A replacement was not started.': 'busy',
    '❌ something new': 'unknown',
  };
  for (const [message, kind] of Object.entries(cases)) {
    const detail = syncDetail(message);
    assert.equal(detail?.kind, kind, message);
    assert.ok(STRINGS.en[`sync.detail.${kind}`] && STRINGS.vi[`sync.detail.${kind}`], kind);
    assert.doesNotMatch(detail.technical, /^\p{Extended_Pictographic}/u);
  }
});

test('the patterns still match what the service writes', () => {
  const service = fs.readFileSync(path.join(here, '../StartForegroundService.js'), 'utf8');
  for (const written of ["'❌ Inbound Error: '", "'❌ Outbound Error: '", "'❌ Share failed: '", "'❌ P2P Inbound Error: '",
    "' clipboard ignored: size ('", "'; retrying…'", '`✅ Connected - ⏳ ${loading.message}`', '⚠️ Incoming clipboard ignored']) {
    assert.ok(service.includes(written), written);
  }
});

test('reads the direct-connection line', () => {
  assert.equal(directStatus(''), null);
  assert.deepEqual(directStatus('📊 Peers: 2'), {peers: 2, loading: '', sending: '', receiving: '', problem: ''});
  assert.deepEqual(
    directStatus('📊 Peers: 1 | Loading image… | Sending: 3/10 | Receiving: 1/4 | ⚠️ Outbound clipboard ignored: size'),
    {peers: 1, loading: 'image', sending: '3/10', receiving: '1/4', problem: '⚠️ Outbound clipboard ignored: size'});
});
