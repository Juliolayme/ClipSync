/*
 * How many of the user's other devices are connected. Asks the server, so that this page does
 * not have to connect like a device itself. Only asks while the page is visible.
 */
(function () {
  "use strict";
  const { getJson } = window.ClipCascadeApi;
  const POLL_MS = 10000;

  /*
   * phase: loading | ready | retrying | stopped
   * count: devices connected to this account, without the ones in this browser
   */
  const state = { phase: "stopped", count: null, retrySeconds: 0 };
  let onChange = () => {};
  let timer = null;
  let failures = 0;
  let generation = 0;

  function update(changes) {
    Object.assign(state, changes);
    onChange({ ...state });
  }

  function start() {
    if (state.phase !== "stopped") return;
    failures = 0;
    update({ phase: "loading" });
    refresh();
  }
  function stop() {
    generation++;
    clearTimeout(timer);
    update({ phase: "stopped" });
  }

  async function refresh() {
    clearTimeout(timer);
    if (state.phase === "stopped" || document.hidden) return; // Showing the page again asks at once.
    const current = ++generation;
    let seconds = POLL_MS / 1000;
    try {
      const { count } = await getJson("/connected-devices");
      if (current !== generation) return;
      if (!Number.isSafeInteger(count) || count < 0) throw new Error("Invalid number of devices");
      failures = 0;
      update({ phase: "ready", count });
    } catch (error) {
      if (current !== generation) return;
      console.warn("Could not ask which devices are connected:", error);
      seconds = Math.min(2 ** Math.min(failures++, 5), 30);
      update({ phase: "retrying", retrySeconds: seconds });
    }
    timer = setTimeout(refresh, seconds * 1000);
  }

  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("online", refresh);

  window.ClipCascadeDevices = {
    start,
    stop,
    refresh,
    get state() { return { ...state }; },
    listen(handler) { onChange = handler; },
  };
})();
