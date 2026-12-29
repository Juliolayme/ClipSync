/*
 * Where the files of the Share page come from and go to. With the file pickers of Chrome and Edge a
 * received file goes straight to the disk. Other browsers keep it in memory and then download it.
 */
(function () {
  "use strict";
  const MiB = 1024 * 1024;
  const WRITE_BYTES = MiB; // Many small writes to the disk would be slow.
  const JOIN_BYTES = 16 * MiB; // The browser can move joined pieces out of memory.
  const onPhone = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent) || window.matchMedia("(pointer: coarse)").matches;
  const memoryLimit = (onPhone ? 300 : 1024) * MiB;

  /** A chosen file as share-core.js wants it. */
  const sourceOf = (file) => ({
    name: file.name, size: file.size, type: file.type,
    read: async (offset, length) => new Uint8Array(await file.slice(offset, offset + length).arrayBuffer()),
  });

  const canPick = (count) => typeof (count === 1 ? window.showSaveFilePicker : window.showDirectoryPicker) === "function";
  /** Whether this browser can take that much. The disk itself is only known when it is full. */
  const fits = (files, total) => canPick(files.length) || total <= memoryLimit;

  /** The browser says "quota exceeded" when the disk is full. */
  function told(error) {
    if (error?.name === "QuotaExceededError") error.reason = "space";
    return error;
  }

  /** A name that is still free in the folder, with a number when needed. */
  async function freeName(folder, name) {
    const dot = name.lastIndexOf(".");
    const [stem, ending] = dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, ""];
    for (let number = 0; ; number++) {
      const candidate = number === 0 ? name : `${stem} (${number})${ending}`;
      try {
        await folder.getFileHandle(candidate);
      } catch (error) {
        if (error.name === "NotFoundError") return candidate;
        if (error.name !== "TypeMismatchError") throw error; // That is a folder of this name.
      }
    }
  }

  /** place(index, file) gives the handle to write to, undo() removes what was made so far. */
  function diskSink(place, undo) {
    let output = null;
    let waiting = [];
    let waitingBytes = 0;
    let stopped = false;
    async function flush() {
      const pieces = waiting;
      waiting = [];
      waitingBytes = 0;
      if (pieces.length) await output.write(new Blob(pieces));
    }
    const step = (run) => async (...values) => {
      try {
        await run(...values);
      } catch (error) {
        throw told(error);
      }
    };
    return {
      start: step(async (index, file) => {
        const handle = await place(index, file);
        if (!stopped) output = await handle.createWritable();
      }),
      write: step(async (bytes) => {
        waiting.push(bytes);
        waitingBytes += bytes.length;
        if (waitingBytes >= WRITE_BYTES) await flush();
      }),
      end: step(async () => {
        await flush();
        await output.close();
        output = null;
      }),
      finish: () => {},
      keeps: true,
      async abort() {
        stopped = true;
        waiting = [];
        try {
          await output?.abort();
        } catch (error) {
          // It was closed already.
        }
        await undo();
      },
    };
  }

  function memorySink(done) {
    const files = [];
    let pieces = [];
    let pieceBytes = 0;
    const join = () => {
      pieces = [new Blob(pieces, { type: "application/octet-stream" })];
      pieceBytes = 0;
    };
    return {
      start(index, file) {
        files[index] = { name: file.name, blob: null };
        pieces = [];
        pieceBytes = 0;
      },
      write(bytes) {
        pieces.push(bytes);
        pieceBytes += bytes.length;
        if (pieceBytes >= JOIN_BYTES) join();
      },
      end(index) {
        join();
        // Never the type the other side claims, so that the browser saves it and does not open it.
        [files[index].blob] = pieces;
        pieces = [];
      },
      finish: () => done(files), // Only a download has begun then. Nobody tells the page how it ends.
      keeps: false,
      abort() {
        pieces = [];
        files.length = 0;
      },
    };
  }

  /**
   * Must be called while the press on "Receive" still counts. Null when the person closed the picker.
   * done gets the files that are in memory now, or null when they are on the disk.
   */
  async function open(files, total, done) {
    if (canPick(files.length)) {
      try {
        return await onDisk(files, done);
      } catch (error) {
        if (error.name === "AbortError") return null;
        if (total > memoryLimit) throw error;
        console.warn("Saving straight to the disk is not possible:", error);
      }
    }
    return memorySink(done);
  }

  async function onDisk(files, done) {
    if (files.length === 1) {
      const handle = await window.showSaveFilePicker({ suggestedName: files[0].name });
      const sink = diskSink(async () => handle, async () => { await handle.remove?.(); });
      return { ...sink, finish: () => done(null) };
    }
    const folder = await window.showDirectoryPicker({ mode: "readwrite", id: "clipcascade-share" });
    const made = [];
    const sink = diskSink(async (index, file) => {
      const name = await freeName(folder, file.name);
      made.push(name);
      return folder.getFileHandle(name, { create: true });
    }, async () => { for (const name of made) await folder.removeEntry(name).catch(() => {}); });
    return { ...sink, finish: () => done(null) };
  }

  window.ClipCascadeShareSave = { sourceOf, fits, open, memoryLimit, onPhone };
})();
