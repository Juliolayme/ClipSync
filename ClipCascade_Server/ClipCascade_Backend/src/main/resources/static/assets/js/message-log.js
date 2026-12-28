/*
 * The message log under Advanced: the last items this page sent or received.
 * Each item is examined once, when it arrives, and only its own row is built. The text of old
 * items is dropped when all of them together would take too much memory.
 */
(function () {
  "use strict";
  const { t } = window.ClipCascadeI18n;
  const { icon, el, toast, copyText, downloadBlob } = window.ClipCascadeUI;

  const MAX_ENTRIES = 50;
  const MAX_CHARACTERS = 4 * 1024 * 1024; // About 8 MB of memory.
  const PREVIEW_LENGTH = 2000;

  /** Encrypted items arrive as JSON with the ciphertext; only the user's devices hold the key. */
  function isEncrypted(payload) {
    if (!payload.startsWith("{")) return false;
    try {
      const data = JSON.parse(payload);
      return Boolean(data && typeof data === "object" && (data.encrypted === true || (data.ciphertext !== undefined && data.nonce && data.tag)));
    } catch (error) {
      return false;
    }
  }

  /**
   * list   element that receives the rows
   * empty  element shown while there are none
   * clear  button that removes them all
   */
  function createMessageLog({ list, empty, clear }) {
    let entries = [];
    clear.addEventListener("click", () => {
      entries = [];
      render();
    });

    function add(message, sent) {
      const metadata = message.metadata;
      if (metadata?.isFragmented === true) {
        addPart(message, metadata, sent);
        return;
      }
      const payload = typeof message.payload === "string" ? message.payload : JSON.stringify(message.payload ?? "");
      insert({
        time: new Date(), sent, type: String(message.type || "text"), payload, encrypted: isEncrypted(payload),
        // Copied, because a slice keeps the whole text in memory.
        preview: payload.length > PREVIEW_LENGTH ? `${JSON.parse(JSON.stringify(payload.slice(0, PREVIEW_LENGTH)))}…` : payload,
        details: metadata ? JSON.stringify(metadata).slice(0, PREVIEW_LENGTH) : null,
      });
    }

    /** Large items travel in many parts. They share one row that counts them. */
    function addPart(message, metadata, sent) {
      const type = String(message.type || "text");
      const id = String(metadata.id ?? "");
      const known = entries.find((entry) => entry.parts && entry.id === id && entry.type === type && entry.sent === sent);
      if (!known) {
        insert({ time: new Date(), sent, type, id, payload: null, parts: 1, total: Number(metadata.totalFragments) || 1 });
        return;
      }
      known.parts++;
      known.partsNode.textContent = partsText(known);
    }
    const partsText = (entry) => t("adv.parts", { count: entry.parts, total: entry.total });

    function insert(entry) {
      entry.row = buildRow(entry);
      entries.unshift(entry);
      list.prepend(entry.row);
      for (const old of entries.splice(MAX_ENTRIES)) old.row.remove();
      let kept = 0;
      for (const item of entries) {
        kept += item.payload?.length ?? 0;
        if (kept <= MAX_CHARACTERS || item.payload === null) continue;
        item.payload = null;
        const row = buildRow(item);
        item.row.replaceWith(row);
        item.row = row;
      }
      showEmpty();
    }

    function buildRow(entry) {
      const time = new Intl.DateTimeFormat(window.ClipCascadeI18n.locale, { timeStyle: "medium" });
      const button = (name, label, run) => el("button", {
        type: "button", class: "btn btn-icon btn-quiet", title: t(label), "aria-label": t(label), onclick: run,
      }, icon(name));
      if (entry.parts) entry.partsNode = el("span", {}, partsText(entry));
      return el("li", {},
        el("div", { class: "meta" },
          el("span", {}, time.format(entry.time)),
          el("span", {}, t(entry.sent ? "adv.sent" : "adv.received")),
          el("span", {}, t("adv.type", { type: entry.type })),
          entry.encrypted ? el("span", { class: "badge" }, t("adv.encrypted")) : null,
          entry.parts ? entry.partsNode : null,
          !entry.parts && entry.payload === null ? el("span", {}, t("adv.notKept")) : null),
        entry.parts ? null : el("pre", { tabindex: "0", title: entry.details }, entry.preview),
        entry.payload === null ? null : el("div", { class: "actions" },
          button("copy", "common.copy", () => copyText(entry.payload)),
          button("download", "adv.download", () => download(entry))));
    }

    function showEmpty() {
      empty.hidden = entries.length > 0;
      clear.hidden = entries.length === 0;
    }
    /** Builds every row again, for another language. */
    function render() {
      for (const entry of entries) entry.row = buildRow(entry);
      list.replaceChildren(...entries.map((entry) => entry.row));
      showEmpty();
    }
    render();
    return { add, render };
  }

  function download(entry) {
    try {
      const name = entry.time.toISOString().replace(/[-:.]/g, "");
      downloadBlob(new Blob([entry.payload], { type: "text/plain;charset=utf-8" }), `${name}.txt`);
    } catch (error) {
      console.warn("Could not start the download:", error);
      toast(t("adv.downloadFailed"), "danger");
    }
  }

  window.ClipCascadeLog = { createMessageLog, MAX_ENTRIES };
})();
