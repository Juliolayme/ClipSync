/*
 * QR codes (ISO/IEC 18004): bytes, error correction level M, the smallest version that fits. The same
 * steps as ClipCascade_Desktop/src/link/qr.py, and both are tested against the same drawings.
 *
 * encode(bytes) returns the rows of modules, true for dark, without the quiet zone.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.ClipCascadeQr = factory();
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  // For versions 1 to 40 at level M.
  const CHECK_BYTES = [10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26,
    26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28];
  const BLOCKS = [1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16,
    17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49];
  const MAX_VERSION = 40;

  const MASKS = [
    (x, y) => (x + y) % 2 === 0,
    (x, y) => y % 2 === 0,
    (x) => x % 3 === 0,
    (x, y) => (x + y) % 3 === 0,
    (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0,
    (x, y) => ((x * y) % 2) + ((x * y) % 3) === 0,
    (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2 === 0,
    (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2 === 0,
  ];
  // A finder pattern with its light side, either way round.
  const FINDER_LIKE = ["00001011101", "10111010000"];

  function alignmentCenters(version) {
    if (version === 1) return [];
    const count = Math.floor(version / 7) + 2;
    const step = version === 32 ? 26 : Math.floor((version * 4 + count * 2 + 1) / (count * 2 - 2)) * 2;
    return [6, ...Array.from({ length: count - 1 }, (_, index) => version * 4 + 10 - step * (count - 2 - index))];
  }

  /** How many bytes, data and error correction together, a version holds. */
  function allBytes(version) {
    let bits = (16 * version + 128) * version + 64;
    if (version >= 2) {
      const count = Math.floor(version / 7) + 2;
      bits -= (25 * count - 10) * count - 55;
      if (version >= 7) bits -= 36;
    }
    return Math.floor(bits / 8);
  }
  const dataBytes = (version) => allBytes(version) - CHECK_BYTES[version - 1] * BLOCKS[version - 1];

  /* ---- Error correction ---- */
  /** In the field GF(256) of QR codes. */
  function multiply(one, other) {
    let result = 0;
    for (; other; other >>= 1) {
      if (other & 1) result ^= one;
      one = (one << 1) ^ (one & 0x80 ? 0x11d : 0);
    }
    return result;
  }
  /** The coefficients of (x-1)(x-2)(x-4)..., without the leading 1. */
  function generatorOf(degree) {
    const result = [...Array(degree - 1).fill(0), 1];
    for (let step = 0, root = 1; step < degree; step++, root = multiply(root, 2)) {
      for (let index = 0; index < degree; index++) result[index] = multiply(result[index], root) ^ (index + 1 < degree ? result[index + 1] : 0);
    }
    return result;
  }
  function checkBytes(data, generator) {
    let rest = Array(generator.length).fill(0);
    for (const value of data) {
      const factor = value ^ rest[0];
      rest = generator.map((coefficient, index) => (index + 1 < rest.length ? rest[index + 1] : 0) ^ multiply(coefficient, factor));
    }
    return rest;
  }

  /** The data with its header, padding and error correction, in the order it is drawn. */
  function codeBytes(data, version) {
    const capacity = dataBytes(version);
    const binary = (value, length) => value.toString(2).padStart(length, "0");
    let bits = `0100${binary(data.length, version < 10 ? 8 : 16)}${Array.from(data, (value) => binary(value, 8)).join("")}`;
    bits += "0".repeat(Math.min(4, capacity * 8 - bits.length));
    bits += "0".repeat((8 - (bits.length % 8)) % 8);
    const content = bits.match(/.{8}/g).map((byte) => parseInt(byte, 2));
    for (let number = 0; content.length < capacity; number++) content.push(number % 2 ? 0x11 : 0xec);

    const count = BLOCKS[version - 1];
    const generator = generatorOf(CHECK_BYTES[version - 1]);
    const short = Math.floor(capacity / count);
    const longer = capacity % count; // The last blocks hold one byte more.
    const blocks = [];
    for (let number = 0, start = 0; number < count; number++) {
      const end = start + short + (number >= count - longer ? 1 : 0);
      blocks.push(content.slice(start, end));
      start = end;
    }
    const checks = blocks.map((block) => checkBytes(block, generator));
    const result = [];
    for (let index = 0; index <= short; index++) for (const block of blocks) if (index < block.length) result.push(block[index]);
    for (let index = 0; index < generator.length; index++) for (const check of checks) result.push(check[index]);
    return result;
  }

  /* ---- Drawing ---- */
  /** The value followed by its remainder, as for the format and version information. */
  function withRemainder(value, bits, polynomial) {
    const length = (number) => 32 - Math.clz32(number);
    let rest = value << bits;
    while (length(rest) > bits) rest ^= polynomial << (length(rest) - bits - 1);
    return (value << bits) | rest;
  }

  class Drawing {
    constructor(version) {
      this.size = version * 4 + 17;
      // Null where the data goes.
      this.rows = Array.from({ length: this.size }, () => Array(this.size).fill(null));
      const last = this.size - 1;
      for (let index = 0; index < this.size; index++) this.rows[6][index] = this.rows[index][6] = index % 2 === 0;
      for (const [x, y] of [[3, 3], [last - 3, 3], [3, last - 3]]) this.rings(x, y, 4, [2, 4]);
      const centers = alignmentCenters(version);
      for (const x of centers) {
        for (const y of centers) {
          if (!((x === 6 && (y === 6 || y === last - 6)) || (x === last - 6 && y === 6))) this.rings(x, y, 2, [1]);
        }
      }
      this.drawFormat(0);
      if (version >= 7) {
        const information = withRemainder(version, 12, 0x1f25);
        for (let bit = 0; bit < 18; bit++) {
          const across = last - 10 + (bit % 3);
          const along = Math.floor(bit / 3);
          this.rows[along][across] = this.rows[across][along] = Boolean((information >> bit) & 1);
        }
      }
    }
    rings(centerX, centerY, radius, light) {
      for (let y = Math.max(0, centerY - radius); y <= Math.min(this.size - 1, centerY + radius); y++) {
        for (let x = Math.max(0, centerX - radius); x <= Math.min(this.size - 1, centerX + radius); x++) {
          this.rows[y][x] = !light.includes(Math.max(Math.abs(x - centerX), Math.abs(y - centerY)));
        }
      }
    }
    drawFormat(mask) {
      const information = withRemainder(mask, 10, 0x537) ^ 0x5412; // Level M is 00.
      const last = this.size - 1;
      for (let bit = 0; bit < 15; bit++) {
        const dark = Boolean((information >> bit) & 1);
        // Around the first finder pattern, then once more beside the other two.
        if (bit < 8) {
          this.rows[bit + (bit >= 6 ? 1 : 0)][8] = dark;
          this.rows[8][last - bit] = dark;
        } else {
          this.rows[8][15 - bit - (bit >= 9 ? 1 : 0)] = dark;
          this.rows[last - 14 + bit][8] = dark;
        }
      }
      this.rows[last - 7][8] = true;
    }
    /** Where the data goes, in order: two columns at a time from the right, up and down. */
    places() {
      const places = [];
      for (let right = this.size - 1, up = true; right > 0; right -= 2, up = !up) {
        if (right === 6) right = 5;
        for (let step = 0; step < this.size; step++) {
          const y = up ? this.size - 1 - step : step;
          for (const x of [right, right - 1]) if (this.rows[y][x] === null) places.push([x, y]);
        }
      }
      return places;
    }
  }

  /** How hard a drawing is to scan. The mask with the lowest value is used. */
  function penalty(rows) {
    const size = rows.length;
    const across = rows.map((row) => row.map(Number).join(""));
    const down = rows.map((_, x) => rows.map((row) => Number(row[x])).join(""));
    let total = 0;
    for (const text of [...across, ...down]) {
      for (const [run] of text.matchAll(/0{5,}|1{5,}/g)) total += run.length - 2;
      const framed = `0000${text}0000`; // The quiet zone around the code is light too.
      for (let start = 0; start < framed.length - 10; start++) {
        if (FINDER_LIKE.some((pattern) => framed.startsWith(pattern, start))) total += 40;
      }
    }
    let dark = 0;
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        dark += Number(rows[y][x]);
        if (x + 1 < size && y + 1 < size && rows[y][x] === rows[y][x + 1] && rows[y][x] === rows[y + 1][x] && rows[y][x] === rows[y + 1][x + 1]) total += 3;
      }
    }
    return total + 10 * Math.floor(Math.abs(dark * 20 - size * size * 10) / (size * size));
  }

  /** Throws for more bytes than a QR code can hold. */
  function encode(data, onlyMask = null) {
    let version = 1;
    while (version <= MAX_VERSION && 4 + (version < 10 ? 8 : 16) + 8 * data.length > 8 * dataBytes(version)) version++;
    if (version > MAX_VERSION) throw new RangeError("Too long for a QR code");
    const drawing = new Drawing(version);
    const places = drawing.places();
    const bytes = codeBytes(data, version);
    let best = null;
    for (const mask of onlyMask === null ? MASKS.keys() : [onlyMask]) {
      drawing.drawFormat(mask);
      places.forEach(([x, y], index) => {
        const bit = (bytes[index >> 3] >> (7 - (index & 7))) & 1; // 0 for the few places that stay over.
        drawing.rows[y][x] = Boolean(bit) !== MASKS[mask](x, y);
      });
      const value = penalty(drawing.rows);
      if (best === null || value < best.value) best = { value, rows: drawing.rows.map((row) => [...row]) };
    }
    return best.rows;
  }

  return { encode, penalty };
});
