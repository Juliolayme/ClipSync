import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const binary = require('../BinaryProtocol.js');
const {normalizeInboundPayload} = require('../InboundFiles.js');
const fixturesPath = path.resolve(
  __dirname,
  '../../../ClipCascade_Desktop/src/tests/shared_protocol_fixtures.json',
);
const sharedFixtures = JSON.parse(fs.readFileSync(fixturesPath, 'utf8'));

test('Mobile BinaryProtocol.js and Server static binary-protocol.js are byte-for-byte identical', () => {
  const mobilePath = path.resolve(__dirname, '../BinaryProtocol.js');
  const serverPath = path.resolve(
    __dirname,
    '../../../ClipCascade_Server/ClipCascade_Backend/src/main/resources/static/assets/js/binary-protocol.js',
  );
  assert.deepEqual(fs.readFileSync(mobilePath), fs.readFileSync(serverPath));
});

test('G1-08: Shared cross-language frame header fixtures match expected results', () => {
  for (const item of sharedFixtures.frame_header_cases) {
    const hdr = new TextEncoder().encode(item.header_json);
    const frame = new Uint8Array(8 + hdr.length + 3);
    frame.set([67, 67, 66, 49]);
    new DataView(frame.buffer).setUint32(4, hdr.length);
    frame.set(hdr, 8);
    frame.set([97, 98, 99], 8 + hdr.length);

    if (item.expected_valid) {
      const decoded = binary.decodeFrame(frame);
      assert.equal(decoded._cc_binary, true, item.id);
    } else {
      assert.throws(() => binary.decodeFrame(frame), `Should reject ${item.id}`);
    }
  }
});

test('G1-08: Rejects excessive JSON nesting depth (> 64)', () => {
  const nested = '{"a":'.repeat(80) + '1' + '}'.repeat(80);
  const hdr = new TextEncoder().encode(nested);
  const frame = new Uint8Array(8 + hdr.length);
  frame.set([67, 67, 66, 49]);
  new DataView(frame.buffer).setUint32(4, hdr.length);
  frame.set(hdr, 8);
  assert.throws(() => binary.decodeFrame(frame), /JSON nesting depth exceeds limit/);
});

test('G1-02 & G1-04: Shared unsafe filenames rejected (dangerous) or safely renamed (awkward OS) on CCB1 & legacy JSON', async () => {
  for (const name of [...sharedFixtures.unsafe_filenames, 'x'.repeat(256)]) {
    assert.equal(binary.isSafeFilename(name), false, `Must not be marked safe: ${JSON.stringify(name)}`);
    const raw = binary.pack({type: 'files', files: [[name, 3]]}, new Uint8Array([97, 98, 99]));
    const legacy = JSON.stringify({[name]: 'YWJj'});

    if (binary.isDangerousFilename(name)) {
      await assert.rejects(
        () => binary.decodeContent(raw, 'files', null, null, true),
        /Invalid file entry/,
        `CCB1 must reject ${JSON.stringify(name)}`,
      );
      assert.throws(
        () => binary.originalContent(legacy, 'files'),
        /Invalid file entry/,
        `Legacy JSON must reject ${JSON.stringify(name)}`,
      );
    } else {
      const decoded = await binary.decodeContent(raw, 'files', null, null, true);
      const keys = Object.keys(decoded);
      assert.equal(keys.length, 1);
      assert.notEqual(keys[0], name);
      assert.equal(binary.isSafeFilename(keys[0]), true);
      assert.deepEqual(Array.from(decoded[keys[0]]), [97, 98, 99]);

      const legacyDecoded = binary.originalContent(legacy, 'files');
      assert.deepEqual(Object.keys(legacyDecoded), [keys[0]]);
    }
  }
});

test('G1-04 & G1-08: Multi-file batch preserves valid siblings, renames ":" on send, rejects ":" on receive, and matches sanitize parity', async () => {
  const senderSkipped = [];
  const senderBatch = {
    'good.txt': new Uint8Array([1, 2, 3]),
    '../evil.txt': new Uint8Array([9, 9]),
    'meeting_10:30.txt': new Uint8Array([8, 8]),
    'CON.txt': new Uint8Array([4, 5]),
    'bad<name>.txt': new Uint8Array([6]),
    ' .c': new Uint8Array([12]),
    'valid.pdf': new Uint8Array([10, 11]),
  };
  const encoded = await binary.encodeContent(senderBatch, 'files', null, () => {}, () => {}, n => senderSkipped.push(n));
  assert.deepEqual(senderSkipped, [1]);
  const decoded = await binary.decodeContent(encoded, 'files', null, null, true);
  assert.deepEqual(Array.from(decoded['good.txt']), [1, 2, 3]);
  assert.deepEqual(Array.from(decoded['valid.pdf']), [10, 11]);
  assert.deepEqual(Array.from(decoded['meeting_10_30.txt']), [8, 8]);
  assert.deepEqual(Array.from(decoded['_CON.txt']), [4, 5]);
  assert.deepEqual(Array.from(decoded['bad_name_.txt']), [6]);
  assert.deepEqual(Array.from(decoded['_file.c']), [12]);
  assert.equal(Object.prototype.hasOwnProperty.call(decoded, '../evil.txt'), false);
  assert.equal(Object.prototype.hasOwnProperty.call(decoded, 'meeting_10:30.txt'), false);

  // Receiver path: crafted raw CCB1 frame with dangerous (including ':') + awkward + valid entries
  const recvSkipped = [];
  const crafted = binary.pack(
    {
      type: 'files',
      files: [
        ['good.txt', 3],
        ['../escape.txt', 2],
        ['D:drive.txt', 2],
        ['file.txt:ads', 2],
        ['CON.txt', 2],
        [' .c', 1],
        ['valid.pdf', 2],
      ],
    },
    new Uint8Array([1, 2, 3, 9, 9, 8, 8, 7, 7, 4, 5, 12, 10, 11]),
  );
  const received = await binary.decodeContent(crafted, 'files', null, null, true, n => recvSkipped.push(n));
  assert.deepEqual(recvSkipped, [3]);
  assert.deepEqual(Object.keys(received).sort(), ['_CON.txt', '_file.c', 'good.txt', 'valid.pdf']);
  assert.deepEqual(Array.from(received['good.txt']), [1, 2, 3]);
  assert.deepEqual(Array.from(received['_CON.txt']), [4, 5]);
  assert.deepEqual(Array.from(received['_file.c']), [12]);
  assert.deepEqual(Array.from(received['valid.pdf']), [10, 11]);

  // Shared cross-language sanitize_os_filename & case-collision parity fixtures (" .c" -> "_file.c", ß/SS)
  for (const item of sharedFixtures.sanitize_parity_cases) {
    const raw = binary.pack({type: 'files', files: [[item.input, 1]]}, new Uint8Array([1]));
    const out = await binary.decodeContent(raw, 'files', null, null, true);
    assert.deepEqual(Object.keys(out), [item.expected], `Parity mismatch for ${JSON.stringify(item.input)}`);
  }
  for (const item of sharedFixtures.case_collision_parity_cases) {
    const used = new Set();
    const actual = item.inputs.map(name => binary.sanitizeOsFilename(name, used));
    assert.deepEqual(actual, item.expected, `Case-collision parity mismatch for ${JSON.stringify(item.inputs)}`);
  }
});

test('G1-02: Safe filenames roundtrip on CCB1 and legacy JSON', async () => {
  for (const name of sharedFixtures.safe_filenames) {
    const raw = await binary.encodeContent({[name]: new Uint8Array([1, 2, 3])}, 'files');
    const decoded = await binary.decodeContent(raw, 'files', null, null, true);
    assert.deepEqual(Array.from(decoded[name]), [1, 2, 3]);
  }
});

test('G1-02 & G1-04: Android legacy files receive normalizes batch, keeps only ok.txt, and reports 2 skipped', () => {
  const skipped = [];
  const legacyPayload = JSON.stringify({
    'ok.txt': 'YWJj',
    'file.txt:ads': 'MTIz',
    '../x': 'NDU2',
  });
  const normalized = normalizeInboundPayload(legacyPayload, 'files', false, n => skipped.push(n));
  assert.deepEqual(skipped, [2]);
  assert.deepEqual(Object.keys(normalized), ['ok.txt']);
  assert.deepEqual(Array.from(normalized['ok.txt']), [97, 98, 99]);
  assert.equal(normalized['ok.txt'].length, 3);

  // Guard: verify StartForegroundService.js calls normalizeInboundPayload on BOTH STOMP and P2P receive paths
  const sfsPath = path.resolve(__dirname, '../StartForegroundService.js');
  const sfsSource = fs.readFileSync(sfsPath, 'utf8');
  const callMatches = sfsSource.match(/cb\s*=\s*normalizeInboundPayload\(\s*cb\s*,\s*type_\s*,\s*isBinary\s*,/g) || [];
  assert.equal(
    callMatches.length,
    2,
    'StartForegroundService.js must call normalizeInboundPayload(cb, type_, isBinary, ...) on both STOMP and P2P receive paths',
  );
});
