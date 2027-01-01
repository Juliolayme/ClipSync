/* The page of a link to send files with. The protocol is in held-core.js. */
(function () {
  "use strict";
  const { t, tn } = window.ClipCascadeI18n;
  const { showNotice, hideNotice } = window.ClipCascadeUI;
  const { formatSize } = window.ClipCascadeShareLog;
  const held = window.ClipCascadeHeld;
  const save = window.ClipCascadeShareSave;
  const page = window.ClipCascadeHeldPage;
  const { byId, text, show, message } = page;
  const progress = page.createProgress(() => t("share.waitsForNetwork"));
  const inbox = held.readInbox(window.location.hash);

  let found = null; // What the server has said about the link.
  let chosen = null; // {sources, room, note}, the note as it is shown here.
  let isCounting = false;
  let notice = null; // {text(), tone} on the form.
  let upload = null; // As long as something is on its way or can go on.
  let stoppedBy = null; // The sentence while it does not go on by itself.

  /* ---- Whether the link still takes something ---- */
  async function look() {
    message(() => t("held.looking"), () => "");
    try {
      if (!await held.isPublicKey(page.tools.crypto, inbox.key)) throw new held.HeldProblem("note");
      found = await held.lookAtInbox({ ...page.tools, inbox });
    } catch (problem) {
      failed(problem);
      return;
    }
    renderForm();
    show("form");
  }
  function failed(problem) {
    if (problem.reason === "gone") message(() => t("give.goneHeading"), () => t("give.goneBody"));
    else if (problem.reason === "note") message(() => t("held.incompleteHeading"), () => t("give.incompleteBody"));
    else if (problem.reason === "off") message(() => t("held.offHeading"), () => t("held.offBody"));
    else message(() => t("held.troubleHeading"), page.sentence(problem) ?? (() => t("held.unreachable")), look);
  }

  /** The sentence for what keeps files from going, or null. */
  function sentence(problem) {
    switch (problem.reason) {
      case "tooManyFiles": return () => t("give.tooManyFiles", { max: problem.detail.max });
      case "badPaths": return () => t("share.badPaths");
      case "changed": return () => t("share.failedChanged");
      case "full": case "tooLarge": return () => t("give.full");
      case "tooMany": return () => t("give.tooMany");
      case "serverFull": return () => t("give.serverFull");
      default: return page.sentence(problem);
    }
  }

  function renderForm() {
    if (!found) return;
    const usedUp = found.usedUp && page.sentence({ reason: "usedUp", detail: { until: found.usedUp } });
    const isTooLarge = chosen !== null && chosen.room > found.bytesLeft;
    const why = usedUp ? { tone: "warn", text: usedUp }
      : isTooLarge ? { tone: "warn", text: () => t("give.tooLarge", { size: formatSize(chosen.room), left: formatSize(found.bytesLeft) }) } : notice;
    if (why) showNotice(byId("give-notice"), why.text(), why.tone);
    else hideNotice(byId("give-notice"));
    byId("give-choose").hidden = chosen !== null;
    byId("give-chosen").hidden = chosen === null;
    if (chosen) {
      text("chosen-name", page.nameOf(chosen.note));
      text("chosen-size", page.sizeOf(chosen.note));
    }
    for (const id of ["give-pick", "give-pick-folder"]) byId(id).disabled = isCounting || Boolean(usedUp);
    byId("give-send").disabled = chosen === null || isTooLarge || Boolean(usedUp);
    text("give-limit", `${t("give.left", { left: formatSize(found.bytesLeft) })} ${page.until(found.secondsLeft)}`);
  }
  function tell(words, tone = "warn") {
    notice = words && { text: words, tone };
    renderForm();
  }

  /* ---- Choosing ---- */
  /** find gives {files: [{file, path}], folders, name, unreadable}, see share-save.js, and says how many there are so far. */
  async function choose(find) {
    if (isCounting) return;
    isCounting = true;
    let shown = 0;
    tell(() => t("share.countingFirst"), "info");
    try {
      const { files, folders, name, unreadable } = await find((number) => {
        if (number - shown < 50 && number !== 1) return;
        shown = number;
        tell(() => tn("share.counting", number), "info");
      });
      const without = unreadable ? () => tn("share.folderUnreadable", unreadable) : null;
      if (files.length) {
        const sources = files.map(({ file, path }) => save.sourceOf(file, path));
        chosen = { sources, room: held.roomFor(sources), note: { name, folders, count: files.length, bytes: sources.reduce((sum, { size }) => sum + size, 0) } };
      }
      isCounting = false;
      tell(files.length ? without : without ?? (() => t("share.folderEmpty")));
      if (chosen) byId("give-send").focus({ preventScroll: true });
    } catch (problem) {
      isCounting = false;
      if (!(problem instanceof held.HeldProblem)) console.warn("Could not read what was chosen:", problem);
      tell(sentence(problem) ?? (() => t("share.failedChanged")));
    }
  }
  const chooseFiles = (files) => { if (files.length) choose(async () => ({ files: files.map((file) => ({ file, path: file.name })), folders: 0, name: files[0].name, unreadable: 0 })); };
  function clear() {
    chosen = null;
    tell(null);
    byId("give-pick").focus({ preventScroll: true });
  }

  function watchDrops() {
    const area = byId("give-drop");
    const hasFiles = (event) => [...(event.dataTransfer?.types ?? [])].includes("Files");
    // Over the whole page, or a file dropped beside the area would open and end everything.
    for (const name of ["dragenter", "dragover"]) {
      window.addEventListener(name, (event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        area.classList.add("is-over");
      });
    }
    window.addEventListener("dragleave", (event) => { if (!event.relatedTarget) area.classList.remove("is-over"); });
    window.addEventListener("drop", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      area.classList.remove("is-over");
      if (!found || found.usedUp || upload) return;
      // Both only exist until this function is done.
      const entries = [...event.dataTransfer.items].map((item) => item.webkitGetAsEntry?.()).filter(Boolean);
      const files = [...event.dataTransfer.files];
      if (entries.some(({ isDirectory }) => isDirectory)) choose((count) => save.readDropped(entries, held.MAX_FILES, count));
      else chooseFiles(files);
    });
  }

  /* ---- On the way ---- */
  function send(event) {
    event.preventDefault();
    if (byId("give-send").disabled || upload) return;
    const { sources, note } = chosen;
    upload = new held.Upload({ ...page.tools, inbox, files: sources, name: note.name, folders: note.folders, from: byId("give-name").value, listener: renderMoving });
    run();
  }

  async function run() {
    stoppedBy = null;
    progress.begin();
    renderMoving();
    show("moving");
    try {
      await page.awake(upload.run());
    } catch (problem) {
      await ended(problem);
      return;
    }
    upload = null;
    chosen = null;
    notice = null;
    show("done");
  }

  async function ended(problem) {
    if (problem.canGoOn) {
      stoppedBy = sentence(problem);
      renderMoving();
      return;
    }
    if (!(problem instanceof held.HeldProblem)) console.warn("Could not send:", problem);
    const own = upload;
    upload = null;
    await own.cancel();
    if (problem.reason === "changed") chosen = null; // It has to be chosen again.
    notice = problem.reason === "stopped" ? { tone: "info", text: () => t("give.stopped") } : { tone: "danger", text: sentence(problem) ?? (() => t("give.failed")) };
    await look();
  }

  function renderMoving() {
    if (!upload) return;
    text("moving-name", page.nameOf(chosen.note));
    progress.render(upload);
    if (stoppedBy) showNotice(byId("moving-notice"), stoppedBy(), "warn");
    else hideNotice(byId("moving-notice"));
    byId("moving-go-on").hidden = !stoppedBy;
    byId("moving-hint").hidden = Boolean(stoppedBy);
  }

  /* ---- Buttons ---- */
  byId("give-pick").addEventListener("click", () => byId("give-files").click());
  byId("give-files").addEventListener("change", ({ target }) => {
    const files = [...target.files];
    target.value = ""; // So that the same file can be chosen again.
    chooseFiles(files);
  });
  // Not every phone can choose a folder in the browser.
  byId("give-pick-folder").hidden = !("webkitdirectory" in byId("give-folder"));
  byId("give-pick-folder").addEventListener("click", () => byId("give-folder").click());
  byId("give-folder").addEventListener("change", ({ target }) => {
    const files = [...target.files];
    target.value = "";
    choose(async () => save.readChosen(files)); // Also without files: an empty folder looks like that.
  });
  byId("give-clear").addEventListener("click", clear);
  byId("give-form").addEventListener("submit", send);
  byId("moving-go-on").addEventListener("click", run);
  byId("moving-stop").addEventListener("click", () => {
    if (stoppedBy) ended(new held.HeldProblem("stopped"));
    else upload.stop();
  });
  byId("done-again").addEventListener("click", look);
  watchDrops();
  page.watch(() => upload, () => {
    renderForm();
    renderMoving();
  });
  window.addEventListener("pagehide", () => upload?.cancel(true));
  // Brought back by the "back" button with an upload that was given up.
  window.addEventListener("pageshow", (event) => { if (event.persisted && upload) window.location.reload(); });

  const why = page.whyNot(inbox, () => t("give.incompleteBody"));
  if (why) message(...why);
  else look();
})();
