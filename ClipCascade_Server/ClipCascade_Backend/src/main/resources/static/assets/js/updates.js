/*
 * Whether a newer version of this server is out, for administrators: a notice on top of the page and
 * a card on the Server page. This server asks, not the browser, and at most once a day.
 */
(function () {
  "use strict";
  const { t } = window.ClipCascadeI18n;
  const { getJson, send } = window.ClipCascadeApi;
  const ADDRESS = "/admin/latest-server-version";
  const STORAGE = "clipcascade-update";
  const DAY = 24 * 60 * 60 * 1000;
  const byId = (id) => document.getElementById(id);

  const TEXTS = {
    checking: ["updates.checking", "updates.checkingBody"],
    new: ["updates.new", "updates.newBody"],
    latest: ["updates.latest", "updates.latestBody"],
    failed: ["updates.failed", "updates.failedBody"],
    off: ["updates.off", "updates.offBody"],
  };

  let view = null; // What the server said last.
  let state = "checking"; // checking, new, latest, failed or off

  /** What this person said about a version. Anything else in the storage counts as nothing. */
  function choice(version) {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE));
      return saved && saved.version === version ? saved : {};
    } catch (error) {
      return {};
    }
  }
  function choose(kind) {
    try {
      localStorage.setItem(STORAGE, JSON.stringify({ version: view.server, kind, until: Date.now() + DAY }));
    } catch (error) {
      console.warn("Could not remember the choice:", error);
    }
    byId("update-notice").hidden = true;
  }
  function isWanted() {
    if (!view?.newer) return false;
    const { kind, until } = choice(view.server);
    const left = Number(until) - Date.now();
    return kind !== "skipped" && !(kind === "later" && left > 0 && left <= DAY);
  }
  function note() {
    const notes = view?.notes ?? {};
    return notes[window.ClipCascadeI18n.language] ?? Object.values(notes)[0] ?? "";
  }

  function render() {
    // An answer from before still counts when the server is offline now.
    const shown = view?.newer && state !== "checking" ? "new" : state;
    const title = t(TEXTS[shown][0], { latest: view?.server ?? "" });
    for (const [place, visible] of [["update-notice", isWanted()], ["update-card", true]]) {
      const box = byId(place);
      if (!box) continue; // The Server page is not open yet.
      box.hidden = !visible;
      box.querySelector("[data-update=title]").textContent = title;
      box.querySelector("[data-update=current]").textContent = view ? t(TEXTS[shown][1], { current: view.current }) : "";
      const text = box.querySelector("[data-update=note]");
      text.textContent = shown === "new" ? note() : "";
      text.hidden = !text.textContent;
      for (const node of box.querySelectorAll("[data-update-new]")) node.hidden = shown !== "new";
    }
    const check = byId("update-check");
    if (check) {
      check.hidden = shown === "off";
      check.disabled = state === "checking";
    }
  }

  async function ask(question) {
    state = "checking";
    render();
    try {
      let answer = await question();
      // Somebody else's question is on its way. It takes ten seconds at most.
      for (let tries = 0; answer.result === "checking" && tries < 6; tries++) {
        await new Promise((resolve) => { setTimeout(resolve, 2000); });
        answer = await getJson(ADDRESS);
      }
      view = answer;
      state = !answer.enabled ? "off" : ["new", "latest"].includes(answer.result) ? answer.result : "failed";
    } catch (error) {
      console.warn("Could not ask about new versions:", error);
      state = "failed";
    }
    render();
  }

  window.ClipCascadeUpdates = {
    start() {
      byId("update-later").addEventListener("click", () => choose("later"));
      byId("update-skip").addEventListener("click", () => choose("skipped"));
      document.addEventListener("clipcascade:language", render);
      return ask(() => getJson(ADDRESS));
    },
    /** Once the Server page is there. */
    showCard() {
      byId("update-check").addEventListener("click", () => ask(() => send("POST", ADDRESS, undefined, { parse: true })));
      render();
    },
  };
})();
