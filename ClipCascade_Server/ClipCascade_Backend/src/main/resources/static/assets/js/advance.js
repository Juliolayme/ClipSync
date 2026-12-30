/* The Server page for administrators. Its HTML comes from /admin/advance/fragment. */
(function () {
  "use strict";
  const { t, apply } = window.ClipCascadeI18n;
  const { showNotice, hideNotice, toast, handleSubmit, downloadBlob } = window.ClipCascadeUI;
  const { request, getJson, getPage, send } = window.ClipCascadeApi;
  const { createDataTable, formatEpoch } = window.ClipCascadeTable;

  let loading = false;
  let refreshAll = null;

  /** Loads the page the first time it is opened, then only refreshes its data. */
  async function open() {
    if (loading) return;
    if (refreshAll) {
      refreshAll();
      return;
    }
    const status = document.getElementById("advanced-status");
    const tools = document.getElementById("advanced-tools");
    loading = true;
    showNotice(status, t("server.loading"), "info");
    try {
      const response = await request("/admin/advance/fragment");
      // Our own server's template, with every value escaped by Thymeleaf.
      tools.innerHTML = await response.text();
      refreshAll = initialize(tools);
      apply(tools);
      hideNotice(status);
      window.ClipCascadeUpdates.showCard();
      refreshAll();
    } catch (error) {
      console.warn("Could not load the server page:", error);
      tools.replaceChildren();
      refreshAll = null;
      if (error.status === 403) showNotice(status, t("server.locked"));
      else showNotice(status, t("server.error"), "danger", open);
    } finally {
      loading = false;
    }
  }

  function initialize(section) {
    const byId = (id) => section.querySelector(`#${id}`);

    const online = createDataTable({
      mount: byId("online-users"), id: "online-users",
      columns: [
        { key: "username", label: "common.username" },
        { key: "connections", label: "server.connections" },
      ],
      sort: "connections", direction: "desc", searchKey: "server.onlineSearch",
      load: (params) => {
        loadOnlineSummary();
        return getPage("/admin/online-users/page", params);
      },
    });

    let summary = null;
    function renderSummary() {
      byId("online-users-summary").textContent = summary ? t("server.onlineSummary", summary) : "";
    }
    async function loadOnlineSummary() {
      try {
        const counts = Object.values((await getJson("/admin/online-users")) || {});
        summary = { users: counts.length, connections: counts.reduce((sum, count) => sum + (Number(count) || 0), 0) };
      } catch (error) {
        summary = null; // The table below shows the error.
      }
      renderSummary();
    }

    const details = createDataTable({
      mount: byId("user-details"), id: "user-details",
      columns: [
        { key: "username", label: "common.username", width: 180 },
        { key: "enabled", label: "users.enabled", type: "badge", width: 150 },
        { key: "markedForDeletion", label: "server.markedForDeletion", type: "yesno", width: 170 },
        { key: "firstSignup", label: "server.firstSignup", type: "date", width: 190 },
        { key: "lastLogin", label: "server.lastLogin", type: "date", width: 190 },
        { key: "firstSignupIp", label: "server.firstSignupIp", width: 170 },
        { key: "lastLoginIp", label: "server.lastLoginIp", width: 190 },
        { key: "failedLoginAttempts", label: "server.failedLogins", width: 200 },
        { key: "lockoutTime", label: "server.lockoutTime", width: 160 },
        { key: "passwordChangedAt", label: "server.passwordChangedAt", type: "date", width: 190 },
        { key: "email", label: "server.email", width: 200 },
        { key: "otp", label: "server.otp", width: 150 },
        { key: "phone", label: "server.phone", width: 140 },
        { key: "firstName", label: "server.firstName", width: 140 },
        { key: "lastName", label: "server.lastName", width: 140 },
        { key: "notes", label: "server.notes", width: 200 },
      ],
      sort: "lastLogin", direction: "desc", searchKey: "server.detailsSearch",
      load: (params) => getPage("/admin/user-details/page", params),
    });

    const protection = createDataTable({
      mount: byId("bfa-snapshot"), id: "bfa-snapshot",
      columns: [
        { key: "username", label: "common.username", width: 180 },
        { key: "sourceIp", label: "server.sourceIp", width: 170 },
        { key: "attempts", label: "server.attempts", width: 190 },
        { key: "lockCount", label: "server.lockCount", width: 170 },
        { key: "lockTimeout", label: "server.lockTimeout", type: "date", width: 190 },
        { key: "uniqueIpCount", label: "server.uniqueIps", width: 170 },
        { key: "userLockTimeout", label: "server.userLockTimeout", type: "date", width: 210 },
      ],
      sort: "username", searchKey: "server.protectionSearch",
      load: (params) => getPage("/admin/bfa-snapshot/page", params),
    });

    byId("bfa-download").addEventListener("click", async () => {
      try {
        const response = await request("/admin/bfa-snapshot-file");
        const timestamp = new Date().toISOString().replace(/[:.]/g, "-");
        downloadBlob(await response.blob(), `brute_force_tracker_snapshot_${timestamp}.json`);
      } catch (error) {
        console.warn("Could not download the snapshot:", error);
        toast(t("server.downloadFailed"), "danger");
      }
    });

    const unlockForm = byId("unlock-user-form");
    handleSubmit(unlockForm, async () => {
      const name = byId("unlock-username").value.trim();
      try {
        await send("PUT", "/admin/unlock-user", { username: name });
        unlockForm.reset();
        toast(t("server.unlocked", { name }));
        protection.reload();
      } catch (error) {
        console.warn("Could not unlock:", error);
        toast(t("server.unlockFailed", { name }), "danger");
      }
    });

    let serverTime = "";
    function renderTime() {
      const epoch = /(\d{9,})/.exec(serverTime);
      byId("server-time-output").textContent = epoch ? `${formatEpoch(Number(epoch[1]))} (${serverTime})` : serverTime;
    }

    let usage = null;
    function renderUsage() {
      if (!usage) return;
      const { locale } = window.ClipCascadeI18n;
      const size = (bytes) => `${new Intl.NumberFormat(locale, { maximumFractionDigits: bytes < 1024 ** 3 * 100 ? 2 : 0 }).format(bytes / 1024 ** 3)} GB`;
      const month = new Intl.DateTimeFormat(locale, { month: "2-digit", year: "numeric", timeZone: "UTC" }).format(new Date(`${usage.month}-01T00:00:00Z`));
      const isFull = usage.limitBytes > 0 && usage.limitBytes - usage.usedBytes < 1024 ** 2;
      byId("relay-usage-output").textContent = t(isFull ? "server.relayFull" : usage.limitBytes > 0 ? "server.relayUsed" : "server.relayNoLimit",
        { used: size(usage.usedBytes), limit: size(usage.limitBytes), month });
    }
    async function loadText(url, id, show) {
      try {
        show(await (await request(url)).text());
      } catch (error) {
        console.warn(`Could not load ${url}:`, error);
        byId(id).textContent = t("table.error");
      }
    }

    document.addEventListener("clipcascade:language", () => { renderSummary(); renderTime(); renderUsage(); });
    return () => {
      online.reload();
      details.reload();
      protection.reload();
      loadText("/admin/server-time", "server-time-output", (text) => { serverTime = text; renderTime(); });
      loadText("/admin/relay-usage", "relay-usage-output", (text) => { usage = JSON.parse(text); renderUsage(); });
      loadText("/admin/websocket-stats", "websocket-stats-output", (text) => { byId("websocket-stats-output").textContent = text; });
    };
  }

  window.ClipCascadeServerPage = { open };
})();
