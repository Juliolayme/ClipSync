/*
 * How well the words of a page can be read, from the real pixels behind them: the page is photographed with
 * see-through letters, and each colour is compared with what is there. 4.5 to 1 is wanted, 3 to 1 for large letters
 * (docs/v1/ui/LOOK.md). What is switched off does not count.
 */
import {inflateSync} from 'node:zlib';

/** {width, height, at(x, y)} of a PNG with 8 bits for each of 3 or 4 channels, as Chrome writes them. */
export function readPng(bytes) {
  const width = bytes.readUInt32BE(16);
  const height = bytes.readUInt32BE(20);
  const channels = {2: 3, 6: 4}[bytes[25]];
  if (bytes[24] !== 8 || !channels || bytes[28]) throw new Error('Not a kind of PNG that is read here');
  const parts = [];
  for (let at = 8; at < bytes.length;) {
    const length = bytes.readUInt32BE(at);
    if (bytes.toString('latin1', at + 4, at + 8) === 'IDAT') parts.push(bytes.subarray(at + 8, at + 8 + length));
    at += length + 12;
  }
  const packed = inflateSync(Buffer.concat(parts));
  const line = width * channels;
  const points = Buffer.alloc(line * height);
  for (let y = 0; y < height; y++) {
    const kind = packed[y * (line + 1)];
    for (let x = 0; x < line; x++) {
      const left = x >= channels ? points[y * line + x - channels] : 0;
      const up = y ? points[(y - 1) * line + x] : 0;
      const corner = y && x >= channels ? points[(y - 1) * line + x - channels] : 0;
      const guess = left + up - corner;
      const [a, b, c] = [left, up, corner].map(one => Math.abs(guess - one));
      const add = [0, left, up, (left + up) >> 1, a <= b && a <= c ? left : b <= c ? up : corner][kind];
      points[y * line + x] = packed[y * (line + 1) + 1 + x] + add;
    }
  }
  return {width, height, at: (x, y) => points.subarray((y * width + x) * channels, (y * width + x) * channels + 3)};
}

const linear = part => (part <= 10.31475 ? part / 255 / 12.92 : ((part / 255 + 0.055) / 1.055) ** 2.4);
const light = ([red, green, blue]) => 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue);

/** Of one piece of text over its ground. Nearly the worst place counts, so that one stray point does not. */
export function contrast(picture, {color: [red, green, blue, alpha], box: [left, top, right, bottom]}) {
  const found = [];
  for (let y = Math.max(0, Math.floor(top)); y < Math.min(picture.height, bottom); y += 2) {
    for (let x = Math.max(0, Math.floor(left)); x < Math.min(picture.width, right); x += 2) {
      const ground = picture.at(x, y);
      const letter = [red, green, blue].map((part, index) => part * alpha + ground[index] * (1 - alpha));
      const [a, b] = [light(letter), light(ground)];
      found.push((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05));
    }
  }
  return found.sort((a, b) => a - b)[Math.floor(found.length / 50)];
}

// Runs in the page. Only what is on the screen now and not covered.
const WORDS = `(() => {
  const words = [];
  const add = (text, node, style, box) => {
    if (box.width < 2 || box.bottom < 1 || box.top > innerHeight - 1) return;
    // Also not partly, as at the edge of a table that scrolls or below the bar at the top.
    for (const x of [box.left + 1, (box.left + box.right) / 2, box.right - 1]) for (const y of [box.top + 2, box.bottom - 2]) {
      const hit = document.elementFromPoint(x, y);
      if (!hit || !(node.contains(hit) || hit.contains(node))) return;
    }
    for (let one = node; one; one = one.parentElement) {
      if (one.matches(':disabled, [aria-disabled=true]') || getComputedStyle(one).opacity < 1) return;
    }
    const color = style.color.match(/[\\d.]+/g).map((part, index) => (style.color.startsWith('color(') && index < 3 ? part * 255 : Number(part)));
    const size = parseFloat(style.fontSize);
    words.push({text: text.trim().slice(0, 60), color: [...color.slice(0, 3), color[3] ?? 1], box: [box.left, box.top, box.right, box.bottom],
      wanted: size >= 24 || size >= 18.66 && style.fontWeight >= 700 ? 3 : 4.5});
  };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode.parentElement;
    if (!walker.currentNode.data.trim() || !node.checkVisibility({visibilityProperty: true}) || node.closest('.visually-hidden, .skip-link, option, script, style')) continue;
    const range = document.createRange();
    range.selectNodeContents(walker.currentNode);
    for (const box of range.getClientRects()) add(walker.currentNode.data, node, getComputedStyle(node), box);
  }
  for (const node of document.querySelectorAll('input[placeholder], textarea[placeholder]')) {
    if (!node.value && node.checkVisibility()) add(node.placeholder, node, getComputedStyle(node, '::placeholder'), node.getBoundingClientRect());
  }
  return words;
})()`;
const HIDE = `(() => { window.seeThrough ??= (sheet => { sheet.replaceSync('*, ::placeholder { color: transparent !important; transition: none !important; }'); return sheet; })(new CSSStyleSheet());
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, window.seeThrough]; return new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))); })()`;
const SHOW = `void (document.adoptedStyleSheets = document.adoptedStyleSheets.filter(sheet => sheet !== window.seeThrough))`;

/** The words of a page that are hard to read, from its beginning to its end: ['… 3.9 to 1']. And the lowest of all. */
export async function hardToRead(page) {
  const bad = [];
  let lowest = Infinity;
  const height = await page.evaluate('innerHeight');
  const end = await page.evaluate('document.documentElement.scrollHeight - innerHeight');
  for (let top = 0; ; top = Math.min(end, top + height - 200)) {
    await page.evaluate(`window.scrollTo({top: ${top}, behavior: 'instant'})`);
    const words = await page.evaluate(WORDS);
    await page.evaluate(HIDE);
    const {data} = await page.call('Page.captureScreenshot', {});
    await page.evaluate(SHOW);
    const picture = readPng(Buffer.from(data, 'base64'));
    for (const word of words) {
      const value = contrast(picture, word);
      if (value === undefined) continue;
      lowest = Math.min(lowest, value);
      if (value < word.wanted) bad.push(`"${word.text}" ${value.toFixed(1)} to 1`);
    }
    if (top >= end) break;
  }
  await page.evaluate(`window.scrollTo({top: 0, behavior: 'instant'})`);
  return {bad: [...new Set(bad)], lowest};
}
