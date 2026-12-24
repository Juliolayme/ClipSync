import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const binary = require('../BinaryProtocol.js');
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

test('G1-02: Shared unsafe filenames rejected on both CCB1 and legacy JSON paths', async () => {
  for (const name of [...sharedFixtures.unsafe_filenames, 'x'.repeat(256)]) {
    const raw = binary.pack({type: 'files', files: [[name, 3]]}, new Uint8Array([97, 98, 99]));
    await assert.rejects(
      () => binary.decodeContent(raw, 'files', null, null, true),
      /Invalid file entry/,
      `CCB1 must reject ${JSON.stringify(name)}`,
    );
    const legacy = JSON.stringify({[name]: 'YWJj'});
    assert.throws(
      () => binary.originalContent(legacy, 'files'),
      /Invalid file entry/,
      `Legacy JSON must reject ${JSON.stringify(name)}`,
    );
  }
});

test('G1-02: Safe filenames roundtrip on CCB1 and legacy JSON', async () => {
  for (const name of sharedFixtures.safe_filenames) {
    const raw = await binary.encodeContent({[name]: new Uint8Array([1, 2, 3])}, 'files');
    const decoded = await binary.decodeContent(raw, 'files', null, null, true);
    assert.deepEqual(Array.from(decoded[name]), [1, 2, 3]);
  }
});
