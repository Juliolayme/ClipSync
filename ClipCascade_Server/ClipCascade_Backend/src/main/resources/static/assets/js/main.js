/* The signed-in page: device status, adding devices, sending text, and user administration. */
(function () {
  "use strict";
  const { t, tn, apply } = window.ClipCascadeI18n;
  const {
    setIcon, el, toast, showNotice, confirmDialog, openFormDialog, UserMessage, handleSubmit, setFieldError, copyText,
  } = window.ClipCascadeUI;
  const { getJson, getPage, send, whenSessionEnds } = window.ClipCascadeApi;
  const { newPasswordFields, signInForm } = window.ClipCascadeKeys;
  const { parametersOf, parametersOfNewAccount, showNewAccountNote } = window.ClipCascadePasswords;
  const sync = window.ClipCascadeSync;
  const devices = window.ClipCascadeDevices;
  const byId = (id) => document.getElementById(id);

  /*
   * Where the "Download the app" links go. Left empty on purpose: the original project's
   * releases are a different build from this server, so the page tells people to ask whoever
   * runs the server. Fill in https addresses to show the links.
   */
  const DOWNLOAD_URLS = { windows: "", android: "" };

  let user = { username: "", role: "USER" };
  let isAdmin = false;
  let hasOwnKey = false; // The account's key is one that this page never has, see docs/v1/KEYS.md, section 9.
  let failed = false;
  let leaving = false;
  let changingAccount = false;
  let usesDefaultPassword = false;
  let askedForUpdates = false;
  let usersTable = null;
  let log = null;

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
    updateLogWatch();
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
      let protection;
      [user, protection] = await Promise.all([getJson("/whoami"), getJson("/account-protection", { timeout: 30000 })]);
      hasOwnKey = protection.v !== 1;
    } catch (error) {
      console.warn("Could not load the account:", error);
      failed = true;
      renderStatus();
      return;
    }
    isAdmin = user.role === "ADMIN";
    try {
      window.sessionStorage.removeItem("clipcascade.login.tried"); // See login.js: there was no mistake.
    } catch (error) {
      // This browser keeps nothing.
    }
    byId("main-tabs").hidden = !isAdmin;
    document.body.classList.toggle("has-tabs", isAdmin); // On a phone they stand over the end of the page.
    byId("change-username-link").hidden = !isAdmin;
    byId("send-form").hidden = hasOwnKey;
    byId("send-unavailable").hidden = !hasOwnKey;
    byId("log-field").hidden = hasOwnKey;
    renderNames();
    if (isAdmin) await checkDefaultPassword();
    showView(false);
    devices.start();
    loadFooter();
    if (isAdmin && !usesDefaultPassword && !askedForUpdates) {
      askedForUpdates = true;
      window.ClipCascadeUpdates.start();
    }
  }
  async function goToLogin(reason) {
    if (leaving) return;
    leaving = true;
    devices.stop();
    sync.stop();
    // The first request of a revoked session is always redirected to "/login?expired". Spend that
    // one here, so that the next page can say what really happened.
    await fetch("/login", { cache: "no-store" }).catch(() => {});
    window.location.href = `/login?${reason}`;
  }
  /**
   * For changes after which the server ends this session. Everything that could notice the end
   * first is stopped, so that the sign-in page can say what the person did.
   */
  async function changeAccount(method, url, json, reason) {
    const wasWatching = watchingLog;
    changingAccount = true;
    devices.stop();
    sync.stop();
    try {
      await send(method, url, json, { throwWhenEnded: true });
    } catch (error) {
      if (error.sessionEnded) return goToLogin("expired");
      changingAccount = false;
      devices.start();
      if (wasWatching) sync.watch(true);
      throw error;
    }
    return goToLogin(reason);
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
    getJson("/share-info")
      .then((data) => {
        byId("share-card").hidden = data.enabled !== true;
        byId("send-share").hidden = data.enabled !== true || !window.isSecureContext; // Share needs https or localhost.
      })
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
  function describeStatus({ phase, count, retrySeconds }) {
    if (failed) return { tone: "danger", icon: "alert", title: "status.failed", body: t("status.failedBody"), retry: true };
    if (phase === "retrying") {
      return { tone: "warn", icon: "sync", busy: true, title: "status.reconnecting", body: tn("status.reconnectingBody", retrySeconds) };
    }
    if (count === null) return { tone: "info", icon: "sync", busy: true, title: "status.connecting", body: t("status.connectingBody") };
    if (count === 0) return { tone: "info", icon: "devices", title: "status.noDevice", body: t("status.noDeviceBody") };
    if (count === 1) return { tone: "ok", icon: "check", title: "status.oneDevice", body: t("status.oneDeviceBody"), note: true };
    return { tone: "ok", icon: "check", title: "status.syncing", body: t("status.syncingBody", { count }), note: true };
  }
  let shownStatus = "";
  function renderStatus() {
    if (leaving || changingAccount) return;
    const view = describeStatus(devices.state);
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
    byId("status-note").hidden = !view.note || hasOwnKey;
    byId("status-action").hidden = !view.retry;
  }
  function initStatus() {
    whenSessionEnds(() => { if (!changingAccount) goToLogin("expired"); });
    let connected = null;
    devices.listen((state) => {
      renderStatus();
      // How to add one is what somebody without a device needs first. Asked once, then it is up to the person.
      if (connected === null && state.count === 0) byId("add-steps").open = true;
      if (state.count !== connected) { // Somebody came or went.
        connected = state.count;
        window.ClipCascadeSignedIn.refresh();
      }
    });
    byId("status-action").addEventListener("click", start);
  }

  /* ---- Advanced: this page's own connection and the message log ---- */
  let watchingLog = false;
  /** The log needs a connection, and the other devices then see a device more. So only while it is on screen. */
  function updateLogWatch() {
    const watch = byId("advanced-details").open && !byId("home-view").hidden && !hasOwnKey;
    if (watch === watchingLog) return;
    watchingLog = watch;
    sync.watch(watch);
  }
  function describeConnection({ phase, retrySeconds, refused }) {
    if (phase === "connected") return t("adv.stateConnected");
    if (phase === "connecting") return t("adv.stateConnecting");
    if (phase === "reconnecting") return t(refused ? "adv.stateRefused" : "adv.stateReconnecting", { count: retrySeconds });
    return t("adv.stateStopped");
  }
  function renderConnection(state = sync.state) {
    const running = state.phase !== "stopped";
    byId("connection-state").textContent = describeConnection(state);
    byId("connect").disabled = running;
    byId("disconnect").disabled = !running;
    byId("broker-url").disabled = running;
    if (running || !byId("broker-url").value) byId("broker-url").value = state.url;
    byId("server-mode").textContent = state.url ? t(state.mode === "P2P" ? "adv.modeP2P" : "adv.modeP2S") : "-";
    byId("max-message-size").textContent = state.maxSizeMiB === null
      ? (state.mode === "P2P" ? t("adv.noLimit") : "-")
      : t("adv.maxSizeValue", { size: formatNumber(state.maxSizeMiB) });
  }
  const formatNumber = (value) => new Intl.NumberFormat(window.ClipCascadeI18n.locale).format(value);
  const renderLogHint = () => { byId("log-hint").textContent = t("adv.logHint", { max: window.ClipCascadeLog.MAX_ENTRIES }); };

  function initAdvanced() {
    log = window.ClipCascadeLog.createMessageLog({ list: byId("message-log"), empty: byId("log-empty"), clear: byId("log-clear") });
    sync.listen({
      onState: renderConnection,
      onMessage: (message) => log.add(message, false),
      onSessionEnded: () => { if (!changingAccount) goToLogin("expired"); },
    });
    byId("advanced-details").addEventListener("toggle", updateLogWatch);
    byId("connect").addEventListener("click", () => {
      sync.setUrl(byId("broker-url").value.trim());
      sync.watch(true);
    });
    byId("disconnect").addEventListener("click", () => sync.stop());
    renderConnection();
    renderLogHint();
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
      result.hidden = true;
      if (!text.trim()) {
        setFieldError(input, t("send.empty"));
        input.focus();
        return;
      }
      const button = byId("send");
      button.textContent = t("send.sending");
      try {
        const sent = await sync.sendText(text);
        if (sent.delivered && watchingLog) log.add({ payload: text, type: "text" }, true);
        const [message, tone] = describeSent(sent);
        showNotice(result, message, tone);
        // Text that did not reach every device stays, so it can be changed and sent again.
        if (tone === "ok" && input.value === text) input.value = "";
      } catch (error) {
        console.warn("Send failed:", error);
        showNotice(result, describeSendError(error));
      } finally {
        button.textContent = t("send.submit");
      }
    });
  }

  function describeSent({ delivered, skipped, failed: missed }) {
    if (delivered && skipped) return [tn("send.skipped", skipped), "warn"];
    if (delivered && missed) return [tn("send.missed", missed), "warn"];
    if (delivered) return [t("send.done"), "ok"];
    if (missed) return [t("send.unreachable"), "danger"];
    if (skipped) return [t("send.tooLargeForDevices"), "danger"];
    return [t("send.nobody"), "warn"];
  }
  function describeSendError(error) {
    if (error.code === "tooLarge") return t("send.tooLarge", { size: formatNumber(error.maxSizeMiB) });
    if (error.code === "refused") return t("send.refused");
    return t(error.code === "offline" ? "send.offline" : "send.failed");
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
    openFormDialog(byId("change-password-dialog"), async (data, say) => {
      const parameters = await parametersOf(user.username);
      if (parameters.v === 2) say(t("form.working"));
      try {
        await changeAccount("PUT", "/update-password", {
          currentPassword: await signInForm(data.get("current"), parameters),
          ...await newPasswordFields(data.get("new"), parameters.v),
        }, "changed");
      } catch (error) {
        throw new UserMessage(passwordError(error));
      }
    });
  }
  function passwordError(error) {
    if (error.status === 429) return error.minutes ? t("password.errorWait", { minutes: error.minutes }) : t("password.errorTooMany");
    if (error.reason === "wrongPassword" || /current password/i.test(error.text || "")) return t("password.errorCurrent");
    if (error.reason === "defaultPassword") return t("form.passwordCommon");
    if (error.reason) return t("form.reloadPage"); // The account has moved, or this page is older than the server.
    console.warn("Could not change the password:", error);
    return t("password.errorOther");
  }

  function openChangeUsername() {
    openFormDialog(byId("change-username-dialog"), async (data) => {
      try {
        await changeAccount("PUT", "/admin/update-username", { oldUsername: user.username, newUsername: data.get("username") }, "renamed");
      } catch (error) {
        console.warn("Could not change the username:", error);
        throw new UserMessage(adminError(error, "username.error"));
      }
    });
  }

  async function signOutEverywhere() {
    if (!(await confirmDialog({ title: t("signOutAll.heading"), body: t("signOutAll.body"), action: t("common.signOut"), danger: true }))) return;
    try {
      await changeAccount("DELETE", "/logout-session", undefined, "everywhere");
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
    // The menu button takes the focus first, so that it gets it back when the dialog closes.
    const onMenu = (id, action) => byId(id).addEventListener("click", () => {
      closeMenu();
      menu.querySelector("summary").focus();
      action();
    });
    window.ClipCascadeSignedIn.init({ changePassword: openChangePassword });
    onMenu("signed-in-link", () => {
      if (currentHash()) { // Also on the administrator's other pages.
        history.pushState(null, "", location.pathname);
        showView(false);
      }
      window.ClipCascadeSignedIn.show();
    });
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
    if (error.reason) return t("form.reloadPage"); // The account has moved meanwhile, or this page is older than the server.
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
        sort: "username", searchKey: "users.searchLabel", emptyKey: "users.empty",
        load: (params) => getPage("/admin/users/page", params),
        rowActions: (row) => [
          userButton("users.edit", "users.editNamed", row, () => openEditUser(row)),
          userButton("users.signOut", "users.signOutNamed", row, () => signOutUser(row.username)),
          userButton("users.delete", "users.deleteNamed", row, () => deleteUser(row.username), "btn-danger"),
        ],
      });
    }
    usersTable.reload();
  }
  function userButton(key, namedKey, row, onclick, extraClass = "") {
    return el("button", {
      type: "button", class: `btn btn-sm ${extraClass}`, "aria-label": t(namedKey, { name: row.username }), onclick,
    }, t(key));
  }

  function openAddUser() {
    const showNote = (parameters) => showNewAccountNote(byId("add-user-note"), parameters);
    showNote({ v: 1 });
    parametersOfNewAccount().then(showNote).catch(() => {}); // Asked once more below.
    openFormDialog(byId("add-user-dialog"), async (data, say) => {
      const username = data.get("username");
      const parameters = await parametersOfNewAccount();
      showNote(parameters);
      if (parameters.v === 2) say(t("form.working"));
      try {
        const { newPassword, ...settings } = await newPasswordFields(data.get("password"), parameters.v);
        await send("POST", "/admin/register-user", {
          username, password: newPassword, ...settings, role: "USER", enabled: data.get("enabled") === "true",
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
    openFormDialog(dialog, async (data, say) => {
      const username = row.username;
      let password = null;
      if (data.get("password")) {
        const parameters = await parametersOf(username);
        if (parameters.v === 2) say(t("form.working"));
        password = await newPasswordFields(data.get("password"), parameters.v);
      }
      try {
        // The new name goes last, because the other changes are addressed by the old one.
        await send("DELETE", "/admin/logout-user-session", { username });
        if (password) await send("PUT", "/admin/update-user-password", { username, ...password });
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
      await changeAccount("DELETE", "/admin/logout-all-sessions", undefined, "everywhere");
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
    initAdvanced();
    initAddDevice();
    initSend();
    initAccount();
    byId("add-user").addEventListener("click", openAddUser);
    byId("sign-out-everyone").addEventListener("click", signOutEveryone);
    document.addEventListener("clipcascade:language", () => {
      renderNames();
      renderStatus();
      renderConnection();
      renderLogHint();
      log.render();
      byId("send-result").hidden = true;
      document.title = t(views[currentHash()].title);
    });
    start();
  });
})();
