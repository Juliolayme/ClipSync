/*
 * Puts the files of a folder into one zip file in memory, for browsers that cannot write a folder to the disk.
 * Nothing is packed smaller: that takes long, and most large files are small already. Names are in UTF-8.
 */
(function () {
  "use strict";
  const MiB = 1024 * 1024;
  const JOIN_BYTES = 16 * MiB; // The browser can move joined pieces out of memory.
  // Above this the format needs other fields, which not every program reads.
  const MAX_BYTES = 0xffffffff;
  const MAX_FILES = 0xffff - 1;
  const LOCAL_BYTES = 30;
  const CENTRAL_BYTES = 46;
  const END_BYTES = 22;
  const encoder = new TextEncoder();

  // Eight tables, so that eight bytes are dealt with at a time.
  const tables = Array.from({ length: 8 }, () => new Uint32Array(256));
  for (let byte = 0; byte < 256; byte++) {
    let value = byte;
    for (let bit = 0; bit < 8; bit++) value = value & 1 ? (value >>> 1) ^ 0xedb88320 : value >>> 1;
    tables[0][byte] = value;
  }
  for (let table = 1; table < 8; table++) {
    for (let byte = 0; byte < 256; byte++) {
      const before = tables[table - 1][byte];
      tables[table][byte] = (before >>> 8) ^ tables[0][before & 255];
    }
  }
  const [t0, t1, t2, t3, t4, t5, t6, t7] = tables;

  /** The checksum of these bytes behind those of before, which is 0 at the start. */
  function crc32(bytes, before = 0) {
    let crc = ~before;
    let index = 0;
    for (const end = bytes.length - 7; index < end; index += 8) {
      crc ^= bytes[index] | (bytes[index + 1] << 8) | (bytes[index + 2] << 16) | (bytes[index + 3] << 24);
      crc = t7[crc & 255] ^ t6[(crc >>> 8) & 255] ^ t5[(crc >>> 16) & 255] ^ t4[crc >>> 24]
        ^ t3[bytes[index + 4]] ^ t2[bytes[index + 5]] ^ t1[bytes[index + 6]] ^ t0[bytes[index + 7]];
    }
    for (; index < bytes.length; index++) crc = (crc >>> 8) ^ t0[(crc ^ bytes[index]) & 255];
    return ~crc >>> 0;
  }

  /** How large the zip file gets at most: names are at most so long, see share-core.js. */
  const sizeAtMost = (count, bytes, nameBytes = 1000) => bytes + count * (LOCAL_BYTES + CENTRAL_BYTES + 2 * nameBytes) + END_BYTES;
  const fits = (count, bytes) => count <= MAX_FILES && sizeAtMost(count, bytes) <= MAX_BYTES;

  /** Date and time as this format has them, in the time of this computer. */
  function stamp(date) {
    const time = (date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1);
    const day = ((Math.max(1980, date.getFullYear()) - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate();
    return { time, day };
  }

  /** Files one after the other: start(path), write(bytes) as often as needed, end(). In the end finish() gives the Blob. */
  function create(date = new Date()) {
    const { time, day } = stamp(date);
    const whole = []; // Finished files, each with its head before it.
    const central = [];
    let offset = 0;
    let name = null;
    let crc = 0;
    let size = 0;
    let pieces = [];
    let pieceBytes = 0;

    /** What both kinds of heads have in common, from the version needed to the length of the name. */
    function describe(view, at) {
      view.setUint16(at, 20, true);
      view.setUint16(at + 2, 0x0800, true); // The name is UTF-8.
      view.setUint16(at + 4, 0, true); // Not packed.
      view.setUint16(at + 6, time, true);
      view.setUint16(at + 8, day, true);
      view.setUint32(at + 10, crc, true);
      view.setUint32(at + 14, size, true);
      view.setUint32(at + 18, size, true);
      view.setUint16(at + 22, name.length, true);
    }
    const join = () => {
      if (pieces.length > 1) pieces = [new Blob(pieces)];
      pieceBytes = 0;
    };
    return {
      start(path) {
        name = encoder.encode(path);
        crc = size = pieceBytes = 0;
        pieces = [];
      },
      write(bytes) {
        crc = crc32(bytes, crc);
        size += bytes.length;
        pieces.push(bytes);
        pieceBytes += bytes.length;
        if (pieceBytes >= JOIN_BYTES) join();
      },
      end() {
        const head = new DataView(new ArrayBuffer(LOCAL_BYTES));
        head.setUint32(0, 0x04034b50, true);
        describe(head, 4);
        const entry = new DataView(new ArrayBuffer(CENTRAL_BYTES));
        entry.setUint32(0, 0x02014b50, true);
        entry.setUint16(4, (3 << 8) | 20, true); // Made like on Unix, whose programs then know what the last field means.
        describe(entry, 6);
        entry.setUint32(38, (0o100644 << 16) >>> 0, true); // A file that its owner may change.
        entry.setUint32(42, offset, true);
        offset += LOCAL_BYTES + name.length + size;
        if (offset > MAX_BYTES || central.length >= 2 * MAX_FILES) throw new RangeError("Too large for a zip file");
        whole.push(new Blob([head.buffer, name, ...pieces]));
        central.push(entry.buffer, name);
        pieces = [];
      },
      finish() {
        const bytes = central.reduce((sum, part) => sum + part.byteLength, 0);
        if (offset + bytes + END_BYTES > MAX_BYTES) throw new RangeError("Too large for a zip file");
        const end = new DataView(new ArrayBuffer(END_BYTES));
        end.setUint32(0, 0x06054b50, true);
        end.setUint16(8, central.length / 2, true);
        end.setUint16(10, central.length / 2, true);
        end.setUint32(12, bytes, true);
        end.setUint32(16, offset, true);
        return new Blob([...whole, ...central, end.buffer], { type: "application/zip" });
      },
      drop() {
        whole.length = central.length = 0;
        pieces = [];
      },
    };
  }

  window.ClipCascadeZip = { create, crc32, fits, sizeAtMost };
})();
