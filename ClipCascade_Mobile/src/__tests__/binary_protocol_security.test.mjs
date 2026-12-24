import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const binary = require('../BinaryProtocol.js');

test('Mobile BinaryProtocol.js and Server static binary-protocol.js are byte-for-byte identical', () => {
  const mobilePath = path.resolve(__dirname, '../BinaryProtocol.js');
  const serverPath = path.resolve(
    __dirname,
    '../../../ClipCascade_Server/ClipCascade_Backend/src/main/resources/static/assets/js/binary-protocol.js',
  );
  const mobileBytes = fs.readFileSync(mobilePath);
  const serverBytes = fs.readFileSync(serverPath);
  assert.deepEqual(mobileBytes, serverBytes);
});

test('CCB1 text and files encode/decode roundtrip', async () => {
  const rawText = await binary.encodeContent('Xin chào Android 📱', 'text');
  const decodedText = await binary.decodeContent(rawText, 'text');
  assert.equal(decodedText, 'Xin chào Android 📱');

  const files = {
    'document.pdf': new Uint8Array([0x25, 0x50, 0x44, 0x46]),
    'hello.txt': new TextEncoder().encode('world'),
  };
  const rawFiles = await binary.encodeContent(files, 'files');
  const decodedFiles = await binary.decodeContent(rawFiles, 'files', null, null, true);
  assert.deepEqual(Array.from(decodedFiles['document.pdf']), [0x25, 0x50, 0x44, 0x46]);
  assert.equal(new TextDecoder().decode(decodedFiles['hello.txt']), 'world');
});

test('CCB1 rejects path traversal, control chars, and Windows reserved filenames', async () => {
  const unsafeNames = [
    '../etc/passwd',
    'a/b.txt',
    'a\\b.txt',
    'null\0byte.txt',
    'ctrl\nchar.txt',
    'CON',
    'NUL.txt',
    'COM1.log',
    'LPT9.bin',
    'dot.',
    'space ',
    'x'.repeat(256),
  ];
  for (const name of unsafeNames) {
    const raw = binary.pack({type: 'files', files: [[name, 3]]}, new Uint8Array([97, 98, 99]));
    await assert.rejects(
      () => binary.decodeContent(raw, 'files', null, null, true),
      /Invalid file entry/,
      `Expected rejection for ${JSON.stringify(name)}`,
    );
  }
});

test('CCB1 decodeFrame rejects contradictory fragmentation and non-object metadata', () => {
  const badFrag = binary.encodeFrame(
    new Uint8Array([1, 2, 3]),
    'text',
    {contentSizeBytes: 3, isFragmented: true},
    true,
  );
  assert.throws(() => binary.decodeFrame(badFrag), /Invalid binary fragments/);

  const badMeta = binary.pack({type: 'text', metadata: 'bad', encrypted: true}, new Uint8Array([1]));
  assert.throws(() => binary.decodeFrame(badMeta), /Invalid binary metadata/);
});

test('CCB1 decodeContent enforces receive limit and rejects trailing bytes', async () => {
  const raw = await binary.encodeContent('a'.repeat(200), 'text');
  await assert.rejects(() => binary.decodeContent(raw, 'text', null, 50), /exceeds receive limit/);

  const trailing = binary.pack({type: 'files', files: [['ok.txt', 2]]}, new Uint8Array([1, 2, 3, 4]));
  await assert.rejects(() => binary.decodeContent(trailing, 'files'), /Trailing binary content/);
});
