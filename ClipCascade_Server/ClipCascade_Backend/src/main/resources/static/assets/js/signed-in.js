/*
 * The devices that are signed in to this account, and signing single ones out. Asks the server only
 * while the list is open. Names come from the devices themselves, so they are only ever set as text.
 */
(function () {
  "use strict";
  const { t } = window.ClipCascadeI18n;
  const { icon, el, toast, showNotice, confirmDialog } = window.ClipCascadeUI;
  const { getJson, send } = window.ClipCascadeApi;
  const byId = (id) => document.getElementById(id);
  const SHOWN_AT_FIRST = 10;

  // Names of their own, the same in both languages.
  const SYSTEMS = {
    windows: "Windows", mac: "Mac", linux: "Linux", android: "Android", iphone: "iPhone", ipad: "iPad", chromeos: "ChromeOS",
  };
  const KINDS = { windows: "my.windows", mac: "my.mac", linux: "my.linux", android: "my.android", computer: "my.computer", browser: "my.browser" };
  const PHONES = ["android", "iphone", "ipad"];

  let list = null; // {devices, ahead}: ahead is how far this browser's clock is before the server's.
  let failed = false;
  let showsAll = false;
  let question = 0;
  let changePassword = () => {};

  /* ---- Words ---- */
  /** What a person would call it. */
  function nameOf({ name, kind, system }) {
    if (kind === "browser") {
      const browser = name || t("my.browser");
      return SYSTEMS[system] ? t("my.browserOn", { browser, system: SYSTEMS[system] }) : browser;
    }
    if (name) return name;
    if (kind === "computer") return t("my.computerUnnamed");
    return t(KINDS[kind] || "my.unnamed");
  }
  function timeOf(at, now = Date.now()) {
    const { locale } = window.ClipCascadeI18n;
    const date = new Date(at);
    const time = new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" }).format(date);
    const day = (value) => new Date(value).setHours(0, 0, 0, 0);
    const days = Math.round((day(now) - day(at)) / 86400000);
    if (days === 0) return t("my.today", { time });
    if (days === 1) return t("my.yesterday", { time });
    return t("my.onDay", { time, day: new Intl.DateTimeFormat(locale, { day: "2-digit", month: "2-digit", year: "numeric" }).format(date) });
  }
  function detailsOf(device, ahead) {
    const name = nameOf(device);
    const kind = device.kind === "browser" ? "" : KINDS[device.kind] ? t(KINDS[device.kind]) : "";
    return [
      kind === name ? "" : kind,
      device.current ? "" : device.connected ? t("my.connected") : t("my.lastUsed", { time: timeOf(device.lastUsedAt + ahead) }),
      t("my.signedInAt", { time: timeOf(device.signedInAt + ahead) }),
    ].filter(Boolean);
  }

  /* ---- On the page ---- */
  function row(device) {
    const name = nameOf(device);
    const phone = PHONES.includes(device.kind) || PHONES.includes(device.system);
    return el("li", {},
      icon(phone ? "phone" : "computer"),
      el("div", { class: "device-text" },
        el("p", {}, el("strong", {}, name), " ", device.current ? el("span", { class: "badge badge-ok" }, t("my.thisDevice")) : ""),
        el("p", { class: "muted small" }, detailsOf(device, list.ahead).join(" · "))),
      device.current ? "" : el("button", {
        type: "button", class: "btn btn-sm btn-danger", "aria-label": t("my.signOutNamed", { name }), onclick: () => signOut(device),
      }, t("my.signOut")));
  }
  function render() {
    const notice = byId("signed-in-failed");
    if (failed) showNotice(notice, t("my.failed"), "danger", refresh);
    else notice.hidden = true;
    byId("signed-in-loading").hidden = failed || Boolean(list);
    const devices = list ? list.devices : [];
    const shown = showsAll ? devices : devices.slice(0, SHOWN_AT_FIRST);
    byId("signed-in-list").replaceChildren(...shown.map(row));
    byId("signed-in-alone").hidden = devices.length !== 1;
    byId("signed-in-others").hidden = devices.length < 2;
    const more = byId("signed-in-more");
    more.hidden = shown.length === devices.length;
    more.textContent = t("my.showAll", { count: devices.length });
  }

  async function refresh() {
    if (!byId("signed-in-details").open) return;
    const current = ++question;
    try {
      const answer = await getJson("/my-devices");
      if (current !== question) return;
      list = { devices: answer.devices, ahead: Date.now() - answer.now };
      failed = false;
    } catch (error) {
      if (current !== question) return;
      console.warn("Could not ask which devices are signed in:", error);
      failed = true;
    }
    render();
  }

  /* ---- Signing out ---- */
  /** Stays on the page, because this is where the person decides whether to change the password too. */
  function showDone(message) {
    const done = byId("signed-in-done");
    showNotice(done, message, "ok");
    done.append(el("button", { type: "button", class: "btn btn-sm", onclick: () => changePassword() }, t("nav.changePassword")));
    byId("signed-in-details").querySelector("summary").focus({ preventScroll: true }); // The button is gone with its row.
  }
  async function signOut(device) {
    const name = nameOf(device);
    if (!(await confirmDialog({ title: t("my.ask", { name }), body: t("my.askBody"), action: t("my.signOut"), danger: true }))) return;
    try {
      await send("DELETE", `/my-devices/${encodeURIComponent(device.id)}`);
    } catch (error) {
      if (error.status !== 404) { // It is signed out already, perhaps on another screen.
        console.warn("Could not sign a device out:", error);
        toast(t("my.signOutFailed", { name }), "danger");
        return;
      }
    }
    await refresh();
    showDone(`${t("my.done", { name })} ${t("my.lost")}`);
  }
  async function signOutOthers() {
    if (!(await confirmDialog({ title: t("my.askOthers"), body: t("my.askOthersBody"), action: t("my.signOutOthers"), danger: true }))) return;
    try {
      await send("DELETE", "/my-devices");
    } catch (error) {
      console.warn("Could not sign the other devices out:", error);
      toast(t("my.signOutOthersFailed"), "danger");
      return;
    }
    await refresh();
    showDone(`${t("my.doneOthers")} ${t("my.lost")}`);
  }

  function init(options) {
    changePassword = options.changePassword;
    byId("signed-in-details").addEventListener("toggle", refresh);
    byId("signed-in-more").addEventListener("click", () => {
      showsAll = true;
      render();
      byId("signed-in-list").children[SHOWN_AT_FIRST]?.querySelector("button")?.focus();
    });
    byId("signed-in-others").addEventListener("click", signOutOthers);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
    document.addEventListener("clipcascade:language", () => {
      byId("signed-in-done").hidden = true;
      render();
    });
  }
  function show() {
    const details = byId("signed-in-details");
    if (details.open) refresh();
    details.open = true;
    details.scrollIntoView({ block: "start" });
    details.querySelector("summary").focus({ preventScroll: true });
  }

  window.ClipCascadeSignedIn = { init, show, refresh, nameOf, timeOf, detailsOf };
})();
