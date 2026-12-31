/* The page of a link to download. The protocol is in held-core.js, and share-save.js knows where files can go. */
(function () {
  "use strict";
  const { t, tn } = window.ClipCascadeI18n;
  const { el, icon, showNotice, hideNotice, downloadBlob } = window.ClipCascadeUI;
  const { formatSize } = window.ClipCascadeShareLog;
  const held = window.ClipCascadeHeld;
  const save = window.ClipCascadeShareSave;
  const page = window.ClipCascadeHeldPage;
  const { byId, text, show, message } = page;
  const progress = page.createProgress(() => t("get.waiting"));
  const link = held.readLink(window.location.hash);

  let download = null;
  let found = null; // What the server has said about the link.
  let sink = null; // As long as something is on its way or can go on.
  let notice = null; // {text(), tone} on the offer.
  let stoppedBy = null; // The sentence while it does not go on by itself.
  let saved = null; // The files that are only in memory.

  /* ---- What there is ---- */
  /** ticket: of a download that ended here. As long as it is good, beginning again costs nothing. */
  async function look(ticket = null) {
    message(() => t("held.looking"), () => "");
    download = new held.Download({ ...page.tools, link, listener: renderMoving });
    try {
      found = await download.look();
    } catch (problem) {
      failed(problem);
      return;
    }
    download.ticket = ticket;
    renderOffer();
    show("offer");
  }

  /** Before anything has begun. */
  function failed(problem) {
    if (problem.reason === "gone") message(() => t("get.goneHeading"), () => t("get.goneBody"));
    else if (problem.reason === "note") message(() => t("held.incompleteHeading"), () => t("get.incompleteBody"));
    else if (problem.reason === "off") message(() => t("held.offHeading"), () => t("held.offBody"));
    else message(() => t("held.troubleHeading"), page.sentence(problem) ?? (() => t("get.damaged")), () => look());
  }

  /** As share-save.js wants it. The size is the one that the server knows, whatever the note says. */
  function transfer() {
    const { name, count, folders, bytes } = found.note;
    const list = count === 1 && folders === 0 ? null : { name, count, folders, bytes };
    return { total: found.plainBytes, list, files: list ? [] : [{ name, size: bytes }] };
  }

  function renderOffer() {
    if (!found) return;
    const { note, secondsLeft, usedUp } = found;
    const wanted = transfer();
    const isDisk = save.folderAs(wanted) === "disk";
    text("offer-name", page.nameOf(note));
    text("offer-size", page.sizeOf(note));
    text("offer-from", note.from ? t("get.from", { name: note.from }) : "");
    text("offer-until", page.until(secondsLeft));
    text("offer-as", wanted.list ? t(isDisk ? "share.folderToDisk" : "share.folderAsZip", { name: `${note.name}.zip` }) : isDisk ? t("get.toDisk") : "");
    const isTooLarge = !save.fits(wanted);
    const why = isTooLarge ? { tone: "warn", text: () => t("get.tooLarge", { max: formatSize(save.memoryLimit) }) }
      : usedUp ? { tone: "warn", text: page.sentence({ reason: "usedUp", detail: { until: usedUp } }) } : notice;
    if (why) showNotice(byId("offer-notice"), why.text(), why.tone);
    else hideNotice(byId("offer-notice"));
    byId("offer-download").hidden = isTooLarge || Boolean(usedUp);
    byId("offer-as").hidden = isTooLarge;
  }

  /* ---- On the way ---- */
  /** First the place, because the browser only lets the person choose one right after the press. */
  async function begin() {
    byId("offer-download").disabled = true;
    notice = null;
    saved = null;
    try {
      sink = await save.open(transfer(), (files) => { saved = files; });
    } catch (error) {
      console.warn("Could not prepare to save:", error);
      notice = { tone: "danger", text: () => t("get.failedSave") };
    }
    byId("offer-download").disabled = false;
    renderOffer();
    if (sink) await run();
  }

  async function run() {
    stoppedBy = null;
    progress.begin();
    renderMoving();
    show("moving");
    try {
      await download.run(sink);
    } catch (problem) {
      await ended(problem);
      return;
    }
    sink = null;
    for (const { blob, name } of saved ?? []) downloadBlob(blob, name);
    renderDone();
    show("done");
  }

  async function ended(problem) {
    if (problem.canGoOn) {
      stoppedBy = page.sentence(problem);
      renderMoving();
      return;
    }
    const { finished, ticket, moved } = download;
    const isPartly = sink.keepsPart && finished > 0;
    const { count } = found.note;
    await sink.abort();
    sink = null;
    const { reason, detail } = problem;
    if (reason === "gone") message(() => t("get.goneHeading"), () => t(moved ? "get.endedBody" : "get.goneBody"));
    else {
      const key = reason === "stopped" ? "get.stopped" : reason !== "saving" ? "get.damaged" : detail.error?.reason === "space" ? "share.failedSpaceMe" : "get.failedSave";
      if (reason === "saving") console.warn("Could not save:", detail.error);
      notice = { tone: reason === "stopped" ? "info" : "danger", text: () => [t(key), isPartly ? tn("share.folderPartly", count, { finished }) : ""].filter(Boolean).join(" ") };
      await look(ticket);
    }
  }

  function renderMoving() {
    if (!sink) return;
    text("moving-name", page.nameOf(found.note));
    progress.render(download);
    if (stoppedBy) showNotice(byId("moving-notice"), stoppedBy(), "warn");
    else hideNotice(byId("moving-notice"));
    byId("moving-go-on").hidden = !stoppedBy;
    byId("moving-hint").hidden = Boolean(stoppedBy);
  }

  function renderDone() {
    text("done-body", t(saved ? "share.doneMemory" : "share.doneDisk"));
    byId("done-files").replaceChildren(...(saved ?? []).map(({ blob, name }) => el("button", { type: "button", class: "btn", onclick: () => downloadBlob(blob, name) },
      icon("download"), el("span", {}, t("share.save", { name })))));
  }

  byId("offer-download").addEventListener("click", begin);
  byId("moving-go-on").addEventListener("click", run);
  byId("moving-stop").addEventListener("click", () => {
    if (stoppedBy) ended(new held.HeldProblem("stopped"));
    else download.stop();
  });
  page.watch(() => (sink ? download : null), () => {
    renderOffer();
    renderMoving();
    renderDone();
  });

  const why = page.whyNot(link, () => t("get.incompleteBody"));
  if (why) message(...why);
  else look();
})();
