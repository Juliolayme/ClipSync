/*
 * Where the files of the Share page come from and go to. With the file pickers of Chrome and Edge a
 * received file or folder goes straight to the disk. Other browsers keep it in memory and then download it,
 * a folder as one zip file.
 */
(function () {
  "use strict";
  const zip = window.ClipCascadeZip;
  const MiB = 1024 * 1024;
  const WRITE_BYTES = MiB; // Many small writes to the disk would be slow.
  const JOIN_BYTES = 16 * MiB; // The browser can move joined pieces out of memory.
  const onPhone = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent) || window.matchMedia("(pointer: coarse)").matches;
  const memoryLimit = (onPhone ? 300 : 1024) * MiB;

  /** A chosen file as share-core.js wants it, with its path when it is in a folder. */
  const sourceOf = (file, path) => ({
    name: file.name, size: file.size, type: file.type, ...(typeof path === "string" ? { path } : {}),
    read: async (offset, length) => new Uint8Array(await file.slice(offset, offset + length).arrayBuffer()),
  });

  const canPick = ({ files, list }) => typeof (!list && files.length === 1 ? window.showSaveFilePicker : window.showDirectoryPicker) === "function";
  const fitsInMemory = ({ total, list }) => total <= memoryLimit && (!list || zip.fits(list.count, total));
  /** Whether this browser can take a transfer. The disk itself is only known when it is full. */
  const fits = (transfer) => canPick(transfer) || fitsInMemory(transfer);
  /** Whether it could also become a download when the window for choosing a place does not work out. */
  const hasOtherWay = (transfer) => canPick(transfer) && fitsInMemory(transfer);
  /** What becomes of a folder here: "disk", or "zip". */
  const folderAs = (transfer) => (canPick(transfer) ? "disk" : "zip");

  /** The browser says "quota exceeded" when the disk is full. */
  function told(error) {
    if (error?.name === "QuotaExceededError") error.reason = "space";
    return error;
  }

  /** A name that is still free in the folder, with a number when needed. */
  async function freeName(folder, name, isFolder = false) {
    const dot = isFolder ? 0 : name.lastIndexOf(".");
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

  /** A folder as one zip file. done gets it when it is complete. */
  function zipSink(name, done) {
    const file = zip.create();
    return {
      start: (index, { path }) => file.start(path),
      write: (bytes) => file.write(bytes),
      end: () => file.end(),
      finish: () => done([{ name: `${name}.zip`, blob: file.finish() }]),
      keeps: false,
      abort: () => file.drop(),
    };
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
   * Must be called while the press on "Receive" still counts. Null when the person closed the picker, or when the
   * browser closed it without showing it, which nobody can tell apart.
   * done gets the files that are in memory now, or null when they are on the disk. asDownload leaves the picker out.
   */
  async function open(transfer, done, asDownload = false) {
    const { list } = transfer;
    if (canPick(transfer) && !asDownload) {
      try {
        return await (list ? folderOnDisk(done) : onDisk(transfer.files, done));
      } catch (error) {
        if (error.name === "AbortError") return null;
        if (!fitsInMemory(transfer)) throw error;
        console.warn("Saving straight to the disk is not possible:", error);
      }
    }
    return list ? zipSink(list.name, done) : memorySink(done);
  }

  /**
   * Into the folder that the person chooses. Each folder that comes gets a name there that is still free, once,
   * and everything goes in there. Files that are finished stay when the transfer stops early.
   */
  async function folderOnDisk(done) {
    const chosen = await window.showDirectoryPicker({ mode: "readwrite", id: "clipcascade-share" });
    const folders = new Map(); // By the path as it came: the folder on the disk.
    let last = null; // The file that is not finished yet.
    async function folderOf(parts) {
      if (parts.length === 0) return chosen;
      const path = parts.join("/");
      if (!folders.has(path)) {
        const parent = await folderOf(parts.slice(0, -1));
        const name = parts.length === 1 ? await freeName(chosen, parts[0], true) : parts[parts.length - 1];
        folders.set(path, await parent.getDirectoryHandle(name, { create: true }));
      }
      return folders.get(path);
    }
    const sink = diskSink(async (index, { path }) => {
      const parts = path.split("/");
      const folder = await folderOf(parts.slice(0, -1));
      let name = parts[parts.length - 1];
      if (folder === chosen) name = await freeName(folder, name);
      let handle;
      try {
        handle = await folder.getFileHandle(name, { create: true });
      } catch (error) {
        // The browser takes some endings for dangerous. Better another name than nothing at all.
        if (error.name !== "TypeError") throw error;
        name += "_";
        handle = await folder.getFileHandle(name, { create: true });
      }
      last = { folder, name };
      return handle;
    }, async () => { if (last) await last.folder.removeEntry(last.name).catch(() => {}); });
    return {
      ...sink, keepsPart: true, finish: () => done(null),
      async end(index) {
        await sink.end(index);
        last = null;
      },
    };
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

  /* ---- Folders to send ---- */
  /** What was dropped: {files: [{file, path}], folders, name, unreadable}. onCount hears how many there are so far, and most ends it. */
  async function readDropped(entries, most, onCount) {
    const found = { files: [], folders: entries.filter(({ isDirectory }) => isDirectory).length, name: "", unreadable: 0 };
    const listOf = (folder) => {
      const reader = folder.createReader(); // It gives a hundred at a time.
      return (async () => {
        const all = [];
        for (;;) {
          const some = await new Promise((resolve, reject) => { reader.readEntries(resolve, reject); });
          if (some.length === 0) return all;
          all.push(...some);
        }
      })();
    };
    async function add(entry, path) {
      if (found.files.length > most || window.ClipCascadeShare.isClutter(entry.name)) return;
      try {
        if (entry.isDirectory) for (const one of await listOf(entry)) await add(one, `${path}/${one.name}`);
        else {
          found.files.push({ file: await new Promise((resolve, reject) => { entry.file(resolve, reject); }), path });
          onCount(found.files.length);
        }
      } catch (error) {
        found.unreadable++;
      }
    }
    for (const entry of entries) await add(entry, entry.name);
    found.name = (entries.find(({ isDirectory }) => isDirectory) ?? entries[0]).name;
    return found;
  }
  /** The same for a folder that was chosen with the button. */
  function readChosen(files) {
    const wanted = files.filter(({ name }) => !window.ClipCascadeShare.isClutter(name)).map((file) => ({ file, path: file.webkitRelativePath || file.name }));
    return { files: wanted, folders: 1, name: files.length ? (files[0].webkitRelativePath || files[0].name).split("/")[0] : "", unreadable: 0 };
  }

  window.ClipCascadeShareSave = { sourceOf, canPick, fits, hasOtherWay, folderAs, open, readDropped, readChosen, memoryLimit, onPhone };
})();
