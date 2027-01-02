import assert from 'node:assert/strict';
import test from 'node:test';
import {deflateSync} from 'node:zlib';
import {contrast, readPng} from './contrast.mjs';

/** A PNG with the given kind of filter on every line. */
function png(width, height, color, filter) {
  const channels = 4;
  const raw = Buffer.alloc(height * width * channels);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) Buffer.from([...color(x, y), 255]).copy(raw, (y * width + x) * channels);
  const lines = Buffer.alloc(height * (width * channels + 1));
  for (let y = 0; y < height; y++) {
    lines[y * (width * channels + 1)] = filter;
    for (let x = 0; x < width * channels; x++) {
      const here = y * width * channels + x;
      const left = x >= channels ? raw[here - channels] : 0;
      const up = y ? raw[here - width * channels] : 0;
      const corner = y && x >= channels ? raw[here - width * channels - channels] : 0;
      const guess = left + up - corner;
      const nearest = [left, up, corner].reduce((best, one) => (Math.abs(guess - one) < Math.abs(guess - best) ? one : best));
      lines[y * (width * channels + 1) + 1 + x] = raw[here] - [0, left, up, (left + up) >> 1, nearest][filter];
    }
  }
  const part = (name, data) => {
    const head = Buffer.alloc(8);
    head.writeUInt32BE(data.length);
    head.write(name, 4, 'latin1');
    return Buffer.concat([head, data, Buffer.alloc(4)]);
  };
  const size = Buffer.alloc(13);
  size.writeUInt32BE(width);
  size.writeUInt32BE(height, 4);
  size.set([8, 6, 0, 0, 0], 8);
  return Buffer.concat([Buffer.alloc(8), part('IHDR', size), part('IDAT', deflateSync(lines)), part('IEND', Buffer.alloc(0))]);
}

test('a picture is read as it was written, with each kind of filter', () => {
  const color = (x, y) => [(x * 37 + y) % 256, (y * 91) % 256, (x * y) % 256];
  for (const filter of [0, 1, 2, 3, 4]) {
    const picture = readPng(png(9, 7, color, filter));
    assert.deepEqual([picture.width, picture.height], [9, 7]);
    for (let y = 0; y < 7; y++) for (let x = 0; x < 9; x++) assert.deepEqual([...picture.at(x, y)], color(x, y), `filter ${filter} at ${x}, ${y}`);
  }
});

test('the contrast is that of WCAG, at nearly the worst place', () => {
  const white = readPng(png(40, 40, () => [255, 255, 255], 1));
  const box = [0, 0, 40, 40];
  assert.equal(contrast(white, {color: [0, 0, 0, 1], box}).toFixed(1), '21.0');
  assert.equal(contrast(white, {color: [118, 118, 118, 1], box}).toFixed(2), '4.54');
  assert.equal(contrast(white, {color: [0, 0, 0, 0], box}), 1);
  const half = readPng(png(40, 40, x => (x < 20 ? [255, 255, 255] : [0, 0, 0]), 1));
  assert.equal(contrast(half, {color: [0, 0, 0, 1], box}), 1);
  assert.equal(contrast(half, {color: [0, 0, 0, 1], box: [0, 0, 18, 40]}).toFixed(0), '21');
});
