/* The signed-in page: device status, adding devices, sending text, and user administration. */
(function () {
  "use strict";
  const { t, tn, apply } = window.ClipCascadeI18n;
  const {
    icon, setIcon, el, toast, showNotice, confirmDialog, openFormDialog, UserMessage, handleSubmit, setFieldError, copyText, downloadBlob,
  } = window.ClipCascadeUI;
  const { getJson, getPage, send } = window.ClipCascadeApi;
  const sync = window.ClipCascadeSync;
  const byId = (id) => document.getElementById(id);

  /*
   * Where the "Download the app" links go. Left empty on purpose: the original project's
   * releases are a different build from this server, so the page tells people to ask whoever
   * runs the server. Fill in https addresses to show the links.
   */
  const DOWNLOAD_URLS = { windows: "", android: "" };
  const LOG_LIMIT = 50;
  const PREVIEW_LENGTH = 2000;

  let user = { username: "", role: "USER" };
  let isAdmin = false;
  let failed = false;
  let leaving = false;
  let usesDefaultPassword = false;
  let usersTable = null;

  /* ---- Pages inside the page: #, #users, #advanced ---- */
  const views = {
    "": { id: "home-view", title: "home.title" },
    "#users": { id: "users-view", title: "users.title", admin: true, open: openUsers },
    "#advanced": { id: "advanced-view", title: "server.title", admin: true, open: () => window.ClipCascadeServerPage.open() },
  };
  function currentHash() {
    const view = views[location.hash];
    return view && (!view.admin || isAdmin) ? location.hash : "";
  }
  function showView(moveFocus) {
    const hash = currentHash();
    for (const [key, view] of Object.entries(views)) byId(view.id).hidden = key !== hash;
    for (const link of document.querySelectorAll(".tabs a")) {
      if (link.hash === hash) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    document.title = t(views[hash].title);
    views[hash].open?.();
    if (moveFocus) {
      byId(views[hash].id).querySelector("h1").focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }

  /* ---- Start ---- */
  async function start() {
    failed = false;
    renderStatus();
    try {
      user = await getJson("/whoami");
    } catch (error) {
      if (error.sessionEnded || error instanceof SyntaxError) {
        goToLogin("expired");
        return;
      }
      console.warn("Could not load the account:", error);
      failed = true;
      renderStatus();
      return;
    }
    isAdmin = user.role === "ADMIN";
    byId("main-tabs").hidden = !isAdmin;
    byId("change-username-link").hidden = !isAdmin;
    renderNames();
    if (isAdmin) await checkDefaultPassword();
    showView(false);
    sync.start();
    loadFooter();
  }
  async function goToLogin(reason) {
    if (leaving) return;
    leaving = true;
    sync.stop();
    // The first request of a revoked session is always redirected to "/login?expired". Spend that
    // one here, so that the next page can say what really happened.
    await fetch("/login", { cache: "no-store" }).catch(() => {});
    window.location.href = `/login?${reason}`;
  }

  async function loadFooter() {
    // Both are extras, so the page works the same without them.
    getJson("/server-version")
      .then((data) => {
        byId("server-version").dataset.version = data.version;
        renderNames();
      })
      .catch(() => {});
    getJson("/donation-status")
      .then((data) => { byId("donate-link").hidden = data.enabled !== true; })
      .catch(() => {});
  }

  /** Texts that contain the user name or version. */
  function renderNames() {
    byId("user-name").textContent = user.username;
    byId("account-name").textContent = t("nav.signedInAs", { name: user.username });
    for (const node of document.querySelectorAll("[data-sign-in-step]")) {
      node.textContent = t("add.stepSignInAs", { name: user.username });
    }
    const version = byId("server-version").dataset.version;
    if (version) byId("server-version").textContent = t("server.version", { version });
  }

  /* ---- Status card ---- */
  function describeStatus(state) {
    if (failed) return { tone: "danger", icon: "alert", title: "status.failed", body: t("status.failedBody"), action: "status.retry" };
    switch (state.phase) {
      case "connecting":
        return { tone: "info", icon: "sync", busy: true, title: "status.connecting", body: t("status.connectingBody") };
      case "reconnecting":
        return { tone: "warn", icon: "sync", busy: true, title: "status.reconnecting", body: tn("status.reconnectingBody", state.retrySeconds) };
      case "connected":
        if (state.others === null) return { tone: "ok", icon: "check", title: "status.connected", body: t("status.connectedBody") };
        if (state.others === 0) return { tone: "info", icon: "devices", title: "status.noDevice", body: t("status.noDeviceBody") };
        if (state.others === 1) return { tone: "ok", icon: "check", title: "status.oneDevice", body: t("status.oneDeviceBody"), note: true };
        return { tone: "ok", icon: "check", title: "status.syncing", body: t("status.syncingBody", { count: state.others }), note: true };
      default:
        if (!user.username) return { tone: "info", icon: "sync", busy: true, title: "status.connecting", body: t("status.connectingBody") };
        return { tone: "off", icon: "pause", title: "status.stopped", body: t("status.stoppedBody"), action: "status.connect" };
    }
  }
  let shownStatus = "";
  function renderStatus(state = sync.state) {
    if (leaving) return;
    const view = describeStatus(state);
    const card = byId("status-card");
    card.dataset.tone = view.tone;
    card.dataset.busy = String(Boolean(view.busy));
    setIcon(byId("status-icon"), view.icon);
    // Only touch the live region when the words change, so screen readers hear it once.
    const words = `${t(view.title)}\n${view.body}`;
    if (words !== shownStatus) {
      shownStatus = words;
      byId("status-title").textContent = t(view.title);
      byId("status-body").textContent = view.body;
    }
    byId("status-note").hidden = !view.note;
    byId("status-action").hidden = !view.action;
    if (view.action) byId("status-action").textContent = t(view.action);

    const running = state.phase !== "stopped";
    byId("connect").disabled = running;
    byId("disconnect").disabled = !running;
    byId("broker-url").disabled = running;
    if (running || !byId("broker-url").value) byId("broker-url").value = state.url;
    byId("server-mode").textContent = t(state.mode === "P2P" ? "adv.modeP2P" : "adv.modeP2S");
    byId("max-message-size").textContent = state.maxSizeMiB === null
      ? (state.mode === "P2P" ? t("adv.noLimit") : "-")
      : t("adv.maxSizeValue", { size: formatNumber(state.maxSizeMiB) });
  }
  const formatNumber = (value) => new Intl.NumberFormat(window.ClipCascadeI18n.locale).format(value);

  function initStatus() {
    sync.listen({
      onState: renderStatus,
      onMessage: (message) => logMessage(message, false),
      onSessionEnded: () => goToLogin("expired"),
    });
    byId("status-action").addEventListener("click", () => (failed ? start() : connect()));
    byId("connect").addEventListener("click", connect);
    byId("disconnect").addEventListener("click", () => sync.stop());
  }
  function connect() {
    sync.setUrl(byId("broker-url").value.trim());
    sync.start();
  }

  /* ---- Add a device ---- */
  function initAddDevice() {
    const address = window.location.origin;
    byId("server-address").value = address;
    byId("server-address").addEventListener("focus", (event) => event.target.select());
    byId("copy-address").addEventListener("click", () => copyText(address));
    byId("local-address-warning").hidden = !/^(localhost|127\.|\[::1\])/.test(window.location.hostname);
    for (const [platform, url] of Object.entries(DOWNLOAD_URLS)) {
      if (!url.startsWith("https://")) continue;
      const step = byId(`install-${platform}`);
      step.replaceChildren(el("span", { "data-i18n": "add.stepInstallLink" }), " ",
        el("a", { href: url, target: "_blank", rel: "noopener noreferrer", "data-i18n": "add.download" }));
      apply(step);
    }
  }

  /* ---- Send text ---- */
  function initSend() {
    const form = byId("send-form");
    const input = byId("ws_text");
    const result = byId("send-result");
    input.addEventListener("input", () => { result.hidden = true; });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit();
    });
    handleSubmit(form, async () => {
      const text = input.value;
      const state = sync.state;
      result.hidden = true;
      if (!text.trim()) {
        setFieldError(input, t("send.empty"));
        input.focus();
        return;
      }
      if (state.phase !== "connected") {
        showNotice(result, t("send.offline"));
        return;
      }
      if (state.maxSizeMiB !== null && new TextEncoder().encode(text).length > state.maxSizeMiB * 1048576) {
        showNotice(result, t("send.tooLarge", { size: formatNumber(state.maxSizeMiB) }));
        return;
      }
      try {
        const { skipped } = await sync.sendText(text);
        logMessage({ payload: text, type: "text" }, true);
        if (state.others === 0) showNotice(result, t("send.nobody"), "warn");
        else if (skipped) showNotice(result, tn("send.skipped", skipped), "warn");
        else {
          showNotice(result, t("send.done"), "ok");
          input.value = "";
        }
      } catch (error) {
        console.warn("Send failed:", error);
        showNotice(result, t("send.failed"));
      }
    });
  }

  /* ---- Message log (Advanced) ---- */
  const log = [];
  /** Encrypted items arrive as JSON with the ciphertext; only the user's devices hold the key. */
  function isEncrypted(payload) {
    if (typeof payload !== "string" || !payload.startsWith("{")) return false;
    try {
      const data = JSON.parse(payload);
      return Boolean(data && typeof data === "object" && (data.encrypted === true || (data.ciphertext !== undefined && data.nonce && data.tag)));
    } catch (error) {
      return false;
    }
  }
  function logMessage(message, sent) {
    const payload = typeof message.payload === "string" ? message.payload : JSON.stringify(message.payload ?? "");
    log.unshift({ time: new Date(), sent, payload, type: String(message.type || "text"), metadata: message.metadata });
    log.length = Math.min(log.length, LOG_LIMIT);
    renderLog();
  }
  function renderLog() {
    const time = new Intl.DateTimeFormat(window.ClipCascadeI18n.locale, { timeStyle: "medium" });
    byId("log-hint").textContent = t("adv.logHint", { max: LOG_LIMIT });
    byId("log-empty").hidden = log.length > 0;
    byId("log-clear").hidden = log.length === 0;
    byId("message-log").replaceChildren(...log.map((entry) => {
      const encrypted = isEncrypted(entry.payload);
      const preview = entry.payload.length > PREVIEW_LENGTH ? `${entry.payload.slice(0, PREVIEW_LENGTH)}…` : entry.payload;
      return el("li", {},
        el("div", { class: "meta" },
          el("span", {}, time.format(entry.time)),
          el("span", {}, t(entry.sent ? "adv.sent" : "adv.received")),
          el("span", {}, t("adv.type", { type: entry.type })),
          encrypted ? el("span", { class: "badge" }, t("adv.encrypted")) : null),
        el("pre", { tabindex: "0", title: entry.metadata ? JSON.stringify(entry.metadata) : null }, preview),
        el("div", { class: "actions" },
          el("button", { type: "button", class: "btn btn-icon btn-quiet", title: t("common.copy"), "aria-label": t("common.copy"), onclick: () => copyText(entry.payload) }, icon("copy")),
          el("button", { type: "button", class: "btn btn-icon btn-quiet", title: t("adv.download"), "aria-label": t("adv.download"), onclick: () => downloadEntry(entry) }, icon("download"))));
    }));
  }
  function downloadEntry(entry) {
    try {
      const name = entry.time.toISOString().replace(/[-:.]/g, "");
      downloadBlob(new Blob([entry.payload], { type: "text/plain;charset=utf-8" }), `${name}.txt`);
    } catch (error) {
      console.warn("Could not start the download:", error);
      toast(t("adv.downloadFailed"), "danger");
    }
  }

  /* ---- Account ---- */
  async function checkDefaultPassword() {
    try {
      const status = await getJson("/admin/default-password-status");
      usesDefaultPassword = status.usingDefaultPassword === true;
      byId("default-password-warning").hidden = !usesDefaultPassword;
      if (status.showPrompt) byId("default-password-dialog").showModal();
    } catch (error) {
      console.warn("Could not check the default administrator password:", error);
    }
  }

  function openChangePassword() {
    openFormDialog(byId("change-password-dialog"), async (data) => {
      try {
        await send("PUT", "/update-password", {
          currentPassword: sha3_512(data.get("current")),
          newPassword: sha3_512(data.get("new")),
        });
      } catch (error) {
        if (error.sessionEnded) return goToLogin("expired");
        if (error.status === 429) throw new UserMessage(t("password.errorTooMany"));
        if (/current password/i.test(error.text || "")) throw new UserMessage(t("password.errorCurrent"));
        console.warn("Could not change the password:", error);
        throw new UserMessage(t("password.errorOther"));
      }
      goToLogin("changed");
    });
  }

  function openChangeUsername() {
    openFormDialog(byId("change-username-dialog"), async (data) => {
      try {
        await send("PUT", "/admin/update-username", { oldUsername: user.username, newUsername: data.get("username") });
      } catch (error) {
        if (error.sessionEnded) return goToLogin("expired");
        console.warn("Could not change the username:", error);
        throw new UserMessage(adminError(error, "username.error"));
      }
      goToLogin("expired");
    });
  }

  async function signOutEverywhere() {
    if (!(await confirmDialog({ title: t("signOutAll.heading"), body: t("signOutAll.body"), action: t("common.signOut"), danger: true }))) return;
    try {
      await send("DELETE", "/logout-session");
      goToLogin("everywhere");
    } catch (error) {
      console.warn("Could not sign out everywhere:", error);
      toast(t("signOutAll.failed"), "danger");
    }
  }

  function initAccount() {
    const menu = byId("account-menu");
    const closeMenu = () => { menu.open = false; };
    document.addEventListener("click", (event) => { if (!menu.contains(event.target)) closeMenu(); });
    menu.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !menu.open) return;
      closeMenu();
      menu.querySelector("summary").focus();
    });
    menu.addEventListener("focusout", (event) => {
      if (event.relatedTarget && !menu.contains(event.relatedTarget)) closeMenu();
    });
    const onMenu = (id, action) => byId(id).addEventListener("click", () => { closeMenu(); action(); });
    onMenu("change-password-link", openChangePassword);
    onMenu("change-username-link", openChangeUsername);
    onMenu("logout-all-devices-link", signOutEverywhere);

    byId("default-password-warning-change").addEventListener("click", openChangePassword);
    byId("default-password-later").addEventListener("click", () => byId("default-password-dialog").close());
    byId("default-password-change").addEventListener("click", () => {
      byId("default-password-dialog").close();
      openChangePassword();
    });
  }

  /* ---- Users (administrators) ---- */
  /** What went wrong, in words the administrator can act on. */
  function adminError(error, key, vars) {
    if (usesDefaultPassword && error.status === 403) return t("server.locked");
    // HTTP 400 is the server refusing the change; anything else is a connection or server problem.
    return error.status === 400 ? t(key, vars) : t("form.failed");
  }

  function openUsers() {
    byId("users-locked").hidden = !usesDefaultPassword;
    byId("users-card").hidden = usesDefaultPassword;
    if (usesDefaultPassword) return;
    if (!usersTable) {
      usersTable = window.ClipCascadeTable.createDataTable({
        mount: byId("users-table"), id: "users",
        columns: [
          { key: "username", label: "common.username" },
          { key: "enabled", label: "users.enabled", type: "badge" },
        ],
        sort: "username", emptyKey: "users.empty",
        load: (params) => getPage("/admin/users/page", params),
        rowActions: (row) => [
          userButton("edit", row, () => openEditUser(row)),
          userButton("signOut", row, () => signOutUser(row.username)),
          userButton("delete", row, () => deleteUser(row.username), "btn-danger"),
        ],
      });
    }
    usersTable.reload();
  }
  function userButton(action, row, onclick, extraClass = "") {
    return el("button", {
      type: "button", class: `btn btn-sm ${extraClass}`, "aria-label": t(`users.${action}Named`, { name: row.username }), onclick,
    }, t(`users.${action}`));
  }

  function openAddUser() {
    openFormDialog(byId("add-user-dialog"), async (data) => {
      const username = data.get("username");
      try {
        await send("POST", "/admin/register-user", {
          username, password: sha3_512(data.get("password")), role: "USER", enabled: data.get("enabled") === "true",
        });
      } catch (error) {
        console.warn("Could not add the user:", error);
        throw new UserMessage(adminError(error, "users.errorAdd"));
      }
      toast(t("users.added", { name: username }));
      usersTable.reload();
    });
  }

  function openEditUser(row) {
    const dialog = byId("edit-user-dialog");
    byId("edit-user-title").textContent = t("users.editHeading", { name: row.username });
    openFormDialog(dialog, async (data) => {
      const username = row.username;
      try {
        // The new name goes last, because the other changes are addressed by the old one.
        await send("DELETE", "/admin/logout-user-session", { username });
        if (data.get("password")) {
          await send("PUT", "/admin/update-user-password", { username, newPassword: sha3_512(data.get("password")) });
        }
        await send("PUT", "/admin/toggle-user-status", { username, enabled: data.get("enabled") });
        if (data.get("username")) {
          await send("PUT", "/admin/update-username", { oldUsername: username, newUsername: data.get("username") });
        }
      } catch (error) {
        console.warn("Could not save the user:", error);
        throw new UserMessage(adminError(error, "users.errorSave"));
      } finally {
        usersTable.reload();
      }
      toast(t("users.saved"));
    });
    byId("edit-user-enabled").value = String(row.enabled);
  }

  async function signOutUser(name) {
    if (!(await confirmDialog({ title: t("users.confirmSignOut", { name }), body: t("users.confirmSignOutBody"), action: t("users.signOut") }))) return;
    try {
      await send("DELETE", "/admin/logout-user-session", { username: name });
      toast(t("users.signedOut", { name }));
    } catch (error) {
      console.warn("Could not sign the user out:", error);
      toast(t("users.errorSignOut", { name }), "danger");
    }
  }
  async function deleteUser(name) {
    if (!(await confirmDialog({ title: t("users.confirmDelete", { name }), body: t("users.confirmDeleteBody"), action: t("users.delete"), danger: true }))) return;
    try {
      await send("DELETE", "/admin/delete-user", { username: name });
      toast(t("users.deleted", { name }));
    } catch (error) {
      console.warn("Could not delete the user:", error);
      toast(t("users.errorDelete", { name }), "danger");
    }
    usersTable.reload();
  }
  async function signOutEveryone() {
    if (!(await confirmDialog({ title: t("users.confirmEveryone"), body: t("users.confirmEveryoneBody"), action: t("users.signOutEveryone"), danger: true }))) return;
    try {
      await send("DELETE", "/admin/logout-all-sessions");
      goToLogin("everywhere");
    } catch (error) {
      console.warn("Could not sign everyone out:", error);
      toast(t("users.errorEveryone"), "danger");
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    window.addEventListener("hashchange", () => { if (user.username) showView(true); });
    byId("skip-link").addEventListener("click", (event) => {
      event.preventDefault(); // The address after # selects the page.
      byId("main").focus();
    });
    initStatus();
    initAddDevice();
    initSend();
    initAccount();
    byId("add-user").addEventListener("click", openAddUser);
    byId("sign-out-everyone").addEventListener("click", signOutEveryone);
    byId("log-clear").addEventListener("click", () => { log.length = 0; renderLog(); });
    renderLog();
    document.addEventListener("clipcascade:language", () => {
      renderNames();
      renderStatus();
      renderLog();
      byId("send-result").hidden = true;
      document.title = t(views[currentHash()].title);
    });
    start();
  });
})();
