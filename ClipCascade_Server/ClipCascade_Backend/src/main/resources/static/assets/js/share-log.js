/* The list of what went and came on the Share page. What the other side sent is only ever put there as text. */
(function () {
  "use strict";
  const { t, tn } = window.ClipCascadeI18n;
  const { el, icon, copyText, savedText, saveButtons } = window.ClipCascadeUI;
  const MAX_ITEMS = 200;
  const MAX_NAMES = 5;
  const SPEED_MS = 3000;
  const SAVING = { asking: "share.savingAsking", closed: "share.savingClosed", noWindow: "share.savingNoWindow" };

  function formatSize(bytes) {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let unit = 0;
    let value = bytes;
    for (; value >= 1000 && unit < units.length - 1; unit++) value /= 1024;
    const digits = unit === 0 || value >= 100 ? 0 : 1;
    return `${new Intl.NumberFormat(window.ClipCascadeI18n.locale, { maximumFractionDigits: digits }).format(value)} ${units[unit]}`;
  }
  const describe = ({ files, list }) => (list ? list.name : files.length === 1 ? files[0].name : tn("share.files", files.length));
  const isOver = (status) => !["offered", "moving", "finishing"].includes(status);

  /** The address in a text that is nothing but one, or null. */
  function webAddress(text) {
    if (!/^\s*https?:\/\/\S+\s*$/i.test(text)) return null;
    try {
      return new URL(text.trim());
    } catch (error) {
      return null;
    }
  }

  /** actions: {accept(t, asDownload), decline(t), cancel(t), fits(transfer), hasOtherWay(transfer), folderAs(transfer), largest} */
  function createShareLog({ list, empty, actions }) {
    let items = [];
    let hadTrouble = false; // Choosing a place did not work out here, so from now on the other way is always offered too.

    function add(item) {
      items.unshift(item);
      for (const old of items.splice(MAX_ITEMS)) old.node.remove();
      item.node = draw(item);
      list.prepend(item.node);
      empty.hidden = true;
    }
    function redraw(item) {
      const node = draw(item);
      const hadFocus = item.node.contains(document.activeElement);
      item.node.replaceWith(node);
      item.node = node;
      if (hadFocus) {
        node.tabIndex = -1;
        node.focus({ preventScroll: true });
      }
    }
    /** Somebody is asked something, and on a phone the list is below the end of the screen. Not while a message is being written. */
    function bringIntoView(node) {
      if (document.activeElement?.matches?.("textarea, input") && document.activeElement.value) return;
      node.scrollIntoView({ block: "nearest", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
    const draw = (item) => (item.transfer ? drawTransfer(item) : drawText(item));
    const who = (isMine) => el("span", {}, t(isMine ? "share.mine" : "share.theirs"));

    /* ---- Texts ---- */
    function drawText({ isMine, text, state }) {
      const address = isMine ? null : webAddress(text);
      const states = { sent: "share.textOnWay", seen: "share.textSeen", lost: "share.textLost" };
      return el("li", { "data-kind": "text", "data-from": isMine ? "me" : "them" },
        el("pre", {}, text),
        el("div", { class: "actions" },
          address && el("a", { class: "btn btn-sm", href: address.href, target: "_blank", rel: "noopener noreferrer" }, t("share.open", { host: address.host })),
          el("button", { type: "button", class: "btn btn-sm", onclick: () => copyText(text) }, icon("copy"), t("common.copy"))),
        el("div", { class: "meta" }, who(isMine), state ? el("span", { "data-state": state }, t(states[state])) : null));
    }

    /* ---- Files ---- */
    function outcome(item) {
      const { transfer: { direction, status, by, reason, kept }, saved } = item;
      const incoming = direction === "in";
      if (status === "offered") return incoming ? "share.offerIn" : "share.offerOut";
      if (status === "finishing") return incoming ? "share.finishingIn" : "share.finishingOut";
      if (status === "done") return !incoming ? (kept ? "share.doneOut" : "share.doneOutReceived") : saved ? savedText(saved) : "share.doneDisk";
      if (status === "declined") return by === "me" ? "share.declinedMe" : "share.declinedThem";
      if (status === "cancelled") return by === "me" ? "share.stoppedMe" : "share.stoppedThem";
      if (status !== "failed") return null;
      if (reason === "interrupted") return "share.failedInterrupted";
      if (reason === "ended") return "share.failedEnded";
      if (reason === "overLimit") return "share.failedTooLarge";
      if (reason === "changed") return "share.failedChanged";
      if (reason === "space") return by === "me" ? "share.failedSpaceMe" : "share.failedSpaceThem";
      return by === "them" ? "share.failedThem" : !incoming ? "share.failed" : hadTrouble && actions.hasOtherWay(item.transfer) ? "share.failedSaveMeDisk" : "share.failedSaveMe";
    }

    function drawTransfer(item) {
      const { transfer, saved } = item;
      const { t: number, direction, status, files, total, list, finished } = transfer;
      const incoming = direction === "in";
      const named = list ? [] : files.slice(0, MAX_NAMES).map((file) => el("li", {}, file.name, " ", el("span", { class: "muted" }, formatSize(file.size))));
      if (!list && files.length > MAX_NAMES) named.push(el("li", { class: "muted" }, tn("share.moreFiles", files.length - MAX_NAMES)));
      const tooLarge = incoming && status === "offered" && !actions.fits(transfer);
      const isAsked = incoming && status === "offered" && !tooLarge;
      const saving = isAsked ? item.saving : null;
      const otherWay = isAsked && (saving || hadTrouble) && actions.hasOtherWay(transfer);
      const said = tooLarge ? t("share.tooLarge", { max: formatSize(actions.largest) })
        : saving ? t(SAVING[saving]) : outcome(item) && t(outcome(item));
      const isUnsaved = saved && savedText(saved) !== "share.doneMemory" && savedText(saved) !== "apple.doneAsked";
      const tone = isUnsaved ? "warn" : status === "done" ? "ok" : status === "failed" || tooLarge ? "danger" : saving === "closed" || saving === "noWindow" ? "warn" : "";
      item.bar = status === "moving" ? el("progress", { max: Math.max(1, total), value: transfer.moved, "aria-label": describe(transfer) }) : null;
      item.amount = status === "moving" ? el("p", { class: "muted small" }) : null;
      const asWhat = list && incoming && status === "offered" && !tooLarge
        ? t(actions.folderAs(transfer) === "disk" ? "share.folderToDisk" : "share.folderAsZip", { name: `${list.name}.zip` }) : null;
      const partly = list && item.keepsPart && isOver(status) && status !== "done" && finished > 0 ? tn("share.folderPartly", list.count, { finished }) : null;

      const buttons = [];
      const button = (label, action, name, tone = "") => buttons.push(el("button", { type: "button", class: `btn ${tone}`, "data-action": name, onclick: action }, t(label)));
      if (status === "offered" && incoming) {
        button("share.decline", () => actions.decline(number), "decline");
        if (otherWay) button("share.asDownload", () => actions.accept(number, true), "download");
        if (!tooLarge) {
          button("share.accept", () => actions.accept(number, false), "accept", "btn-primary");
          buttons.at(-1).disabled = saving === "asking";
        }
      } else if (!isOver(status)) {
        button("share.stop", () => actions.cancel(number), "stop");
      }
      buttons.push(...saveButtons(saved ?? [], "btn btn-sm"));
      const node = el("li", { "data-kind": "files", "data-from": incoming ? "them" : "me", "data-status": status, "data-transfer": number },
        el("div", { class: "share-files" },
          el("strong", {}, icon("file"), list || files.length === 1 ? describe(transfer) : `${describe(transfer)}, ${formatSize(total)}`),
          list ? el("span", { class: "muted" }, tn("share.folderSize", list.count, { size: formatSize(total) }))
            : files.length > 1 ? el("ul", {}, ...named) : el("span", { class: "muted" }, formatSize(total)),
          item.bar, item.amount,
          said && el("p", { "data-tone": tone }, said),
          asWhat && el("p", { class: "muted" }, asWhat),
          partly && el("p", { class: "muted" }, partly)),
        buttons.length ? el("div", { class: "actions share-buttons" }, ...buttons) : null,
        el("div", { class: "meta" }, who(!incoming)));
      showAmount(item);
      return node;
    }

    function showAmount(item) {
      if (!item.bar) return;
      const { moved, total, list, finished, isPaused, isTooLarge } = item.transfer;
      item.bar.value = moved;
      if (isPaused) {
        item.speed = [];
        item.amount.textContent = `${t(isTooLarge ? "share.waitsForDirect" : "share.waitsForNetwork")} ${t("share.progress", { moved: formatSize(moved), total: formatSize(total) })}`;
        return;
      }
      const first = item.speed[0];
      const seconds = first ? (performance.now() - first.at) / 1000 : 0;
      const values = { moved: formatSize(moved), total: formatSize(total) };
      const amount = seconds < 1 ? t("share.progress", values)
        : t("share.progressSpeed", { ...values, speed: formatSize((moved - first.moved) / seconds) });
      item.amount.textContent = list ? `${tn("share.folderCount", list.count, { finished })}, ${amount}` : amount;
    }

    const find = (transfer) => items.find((item) => item.transfer && item.session === transfer.session && item.transfer.t === transfer.t);

    return {
      /** Returns the item, for seen() and lost(). */
      addText(isMine, text) {
        const item = { isMine, text, state: isMine ? "sent" : null };
        add(item);
        return item;
      },
      setTextState(item, state) {
        item.state = state;
        redraw(item);
      },
      /** Called very often while files are on their way, so only the numbers change then. */
      showTransfer(transfer) {
        const item = find(transfer);
        if (!item) {
          add({ session: transfer.session, transfer, saved: null, speed: [] });
          if (transfer.direction === "in" && transfer.status === "offered") bringIntoView(items[0].node);
          return;
        }
        const before = item.transfer;
        item.transfer = transfer;
        if (transfer.status === "failed" && transfer.direction === "in" && transfer.by === "me" && transfer.reason === "error") hadTrouble = true;
        if (transfer.status !== before.status) {
          item.speed = [];
          redraw(item);
        } else if (transfer.isPaused !== before.isPaused) {
          item.speed = [];
          showAmount(item);
        } else if (transfer.status === "moving" && !item.drawing) {
          item.drawing = true;
          setTimeout(() => {
            item.drawing = false;
            const now = performance.now();
            showAmount(item);
            item.speed.push({ at: now, moved: item.transfer.moved });
            while (item.speed.length > 2 && now - item.speed[0].at > SPEED_MS) item.speed.shift();
          }, 200);
        }
      },
      /**
       * How far it is with a place for the files: "asking", "closed", "noWindow", or null for a download. Returns the
       * number of this attempt. How it ended is told with that number, and only counts if nothing else was tried since.
       */
      setSaving(transfer, saving, attempt = null) {
        const item = find(transfer);
        if (attempt !== null && (item.attempt !== attempt || item.transfer.status !== "offered")) return attempt;
        if (attempt === null) item.attempt = (item.attempt ?? 0) + 1;
        else hadTrouble = true;
        item.saving = saving;
        redraw(item);
        return item.attempt;
      },
      /** What is finished of a transfer stays on the disk, also when it stops early. */
      keepsPart(transfer) { find(transfer).keepsPart = true; },
      /** The files of a transfer that are only in memory. Those of earlier ones are dropped to stay within the limit. */
      keep(transfer, files, limit) {
        const size = (saved) => (saved ?? []).reduce((sum, file) => sum + (file.blob?.size ?? 0), 0);
        let held = size(files);
        for (const item of items) {
          if (!item.saved) continue;
          held += size(item.saved);
          if (held <= limit) continue;
          item.saved = item.saved.map(({ name }) => ({ name, blob: null }));
          redraw(item);
        }
        find(transfer).saved = files;
      },
      redrawAll() { for (const item of items) redraw(item); },
      clear() {
        items = [];
        list.replaceChildren();
        empty.hidden = false;
      },
      get isEmpty() { return items.length === 0; },
      get isBusy() { return items.some(({ transfer }) => transfer && !isOver(transfer.status)); },
    };
  }

  window.ClipCascadeShareLog = { createShareLog, formatSize, describe };
})();
