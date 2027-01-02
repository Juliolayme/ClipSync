/* What the two pages of a link have in common: showing one part at a time, and the sentences. What strangers have written is only ever put there as text. */
(function () {
  "use strict";
  const { t, tn } = window.ClipCascadeI18n;
  const { keepAwake, setIcon } = window.ClipCascadeUI;
  const { formatSize } = window.ClipCascadeShareLog;
  const byId = (id) => document.getElementById(id);
  const SPEED_MS = 3000;
  const DAY = 86400;

  function text(id, value) {
    if (byId(id).textContent !== value) byId(id).textContent = value;
  }

  let shown = null;
  function show(part) {
    if (part === shown) return;
    const isFirst = shown === null;
    shown = part;
    for (const section of document.querySelectorAll("[data-held-state]")) section.hidden = section.dataset.heldState !== part;
    if (isFirst) return;
    document.querySelector(`[data-held-state="${part}"] h1`).focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }

  let said = null;
  /** heading and body are functions, so that they can be said in the other language. retry is what the button does, if there is one. */
  function message(heading, body, retry = null) {
    said = { heading, body, retry };
    renderMessage();
    show("message");
  }
  function renderMessage() {
    if (!said) return;
    text("message-heading", said.heading());
    text("message-body", said.body());
    byId("message-retry").hidden = !said.retry;
    setIcon(byId("message-picture"), said.retry ? "alert" : "link");
    byId("message-picture").dataset.tone = said.retry ? "warn" : "";
  }

  /** Why nothing at all can work here, or null. link is what stands in the address. */
  function whyNot(link, incomplete) {
    if (!window.isSecureContext || !window.crypto?.subtle) return [() => t("held.insecureHeading"), () => t("held.insecureBody")];
    return link ? null : [() => t("held.incompleteHeading"), incomplete];
  }

  /** The sentence for a problem that has to do with the server or the way there, or null. */
  function sentence({ reason, detail }) {
    switch (reason) {
      case "broken": return () => t("held.unreachable");
      case "lost": return () => t("held.lost");
      case "wait": return () => tn("held.wait", detail.minutes);
      case "usedUp": return () => t(detail.until === "month" ? "held.usedUpMonth" : "held.usedUpDay");
      default: return null;
    }
  }

  /** Never less than there is, so rounded up. */
  const until = (seconds) => (seconds >= 2 * DAY ? tn("held.untilDays", Math.ceil(seconds / DAY)) : tn("held.untilHours", Math.max(1, Math.ceil(seconds / 3600))));
  /** What is shown for files before all of them are listed. */
  const nameOf = ({ name, count, folders }) => (count > 1 && folders === 0 ? tn("held.firstOf", count - 1, { name }) : name);
  const sizeOf = ({ count, folders, bytes }) => (count === 1 && folders === 0 ? formatSize(bytes) : tn("held.size", count, { size: formatSize(bytes) }));

  /** The bar and the words of a transfer. waiting is the sentence for when there is no network. */
  function createProgress(waiting) {
    let samples = [];
    return {
      begin() { samples = []; },
      render(transfer) {
        const { moved, plainBytes, isWaiting } = transfer;
        const now = performance.now();
        if (isWaiting) samples = [];
        const [first] = samples;
        const seconds = first ? (now - first.at) / 1000 : 0;
        const values = { moved: formatSize(moved), total: formatSize(plainBytes) };
        const amount = seconds < 1 ? t("share.progress", values) : t("share.progressSpeed", { ...values, speed: formatSize((moved - first.moved) / seconds) });
        samples.push({ at: now, moved });
        while (samples.length > 2 && now - samples[0].at > SPEED_MS) samples.shift();
        byId("moving-bar").max = plainBytes;
        byId("moving-bar").value = moved;
        text("moving-amount", isWaiting ? `${waiting()} ${t("share.progress", values)}` : amount);
      },
    };
  }

  const tools = {
    crypto: window.crypto, fetch: window.fetch,
    clock: { setTimeout: (run, ms) => setTimeout(run, ms), clearTimeout: (timer) => clearTimeout(timer), time: () => performance.now() },
  };
  /** The screen stays on until this promise has ended. */
  async function awake(work) {
    keepAwake(true);
    try {
      return await work;
    } finally {
      keepAwake(false);
    }
  }
  /** current() gives the transfer that is under way, or null. Leaving the page then asks first. */
  function watch(current, render) {
    const hurry = () => { if (!document.hidden) current()?.hurry(); };
    document.addEventListener("visibilitychange", hurry);
    window.addEventListener("online", hurry);
    window.addEventListener("beforeunload", (event) => {
      if (!current()) return;
      event.preventDefault();
      event.returnValue = true; // For older browsers.
    });
    window.addEventListener("hashchange", () => window.location.reload()); // Another link in the same tab.
    byId("message-retry").addEventListener("click", () => said.retry());
    document.addEventListener("clipcascade:language", () => {
      renderMessage();
      render();
    });
  }

  window.ClipCascadeHeldPage = { byId, text, show, message, whyNot, sentence, until, nameOf, sizeOf, createProgress, tools, awake, watch };
})();
