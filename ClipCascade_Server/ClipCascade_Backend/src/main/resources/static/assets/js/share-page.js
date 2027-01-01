/* The Share page: what is shown when, and what each button does. The protocol is in share-core.js. */
(function () {
  "use strict";
  const { t, tn } = window.ClipCascadeI18n;
  const { showNotice, hideNotice, confirmDialog, copyText, saveAtOnce, keepAwake, setFieldError } = window.ClipCascadeUI;
  const share = window.ClipCascadeShare;
  const save = window.ClipCascadeShareSave;
  const scanner = window.ClipCascadeShareScan;
  const { createShareLog, formatSize, describe } = window.ClipCascadeShareLog;
  const byId = (id) => document.getElementById(id);
  const svgNamespace = "http://www.w3.org/2000/svg";
  const server = window.location.origin + window.location.pathname.replace(/\/share\/?$/, "");

  let stunUrl = "";
  let session = null;
  let role = null;
  let tab = "mine";
  let shownPart = null;
  let notice = null; // {tone, text()} above the tabs.
  let readyNotice = null;
  let scanText = "share.scanHint";
  let scanServer = "";
  let texts = new Map(); // The items of my texts, by number.
  const SLEPT_MS = 10000; // A page that was hidden this long may have lost its line without knowing.
  let hiddenSince = 0;
  // How often a connection broke off before both had said yes, since the person last asked for a code.
  // It stays when the page is loaded again, for as long as this tab is open.
  const TRIES = "clipcascade.share.tries";
  const tries = {
    known: 0,
    get count() {
      try {
        this.known = Number(window.sessionStorage.getItem(TRIES)) || 0;
      } catch (error) {
        // This browser keeps nothing. Then it counts until the page is closed.
      }
      return this.known;
    },
    set count(count) {
      this.known = count;
      try {
        window.sessionStorage.setItem(TRIES, String(count));
      } catch (error) {
        // As above.
      }
    },
  };

  const log = createShareLog({
    list: byId("share-log"), empty: byId("list-empty"),
    actions: { accept, decline: (number) => session.decline(number), cancel: (number) => session.cancel(number),
      fits: save.fits, hasOtherWay: save.hasOtherWay, folderAs: save.folderAs, largest: save.memoryLimit },
  });

  /* ---- Start ---- */
  function deviceName() {
    const agent = navigator.userAgent;
    const first = (pairs) => pairs.find(([pattern]) => pattern.test(agent))?.[1];
    const browser = first([[/Edg/, "Edge"], [/OPR|Opera/, "Opera"], [/SamsungBrowser/, "Samsung Internet"], [/Firefox|FxiOS/, "Firefox"], [/Chrome|CriOS/, "Chrome"], [/Safari/, "Safari"]]);
    const system = first([[/Android/, "Android"], [/iPhone/, "iPhone"], [/iPad/, "iPad"], [/Windows/, "Windows"], [/CrOS/, "ChromeOS"], [/Mac OS X/, "Mac"], [/Linux/, "Linux"]]);
    return [browser, system === "Mac" && window.ClipCascadeApple ? "iPad" : system].filter(Boolean).join(", ");
  }

  function begin(newRole, join) {
    const before = session;
    session = null; // Nothing it still says counts.
    before?.leave();
    role = newRole;
    texts = new Map();
    readyNotice = null;
    const own = new share.Session({
      role, join, tries, askServer, device: { name: deviceName(), kind: "browser" }, crypto: share.webCrypto(window.crypto),
      openSocket: () => new WebSocket(`${server.replace(/^http/, "ws")}/sharing`),
      createPeer: () => (typeof RTCPeerConnection === "function" ? new RTCPeerConnection({ iceServers: stunUrl ? [{ urls: stunUrl }] : [] }) : null),
      listener: (event) => { if (session === own) onEvent(event); },
    });
    session = own;
    own.start();
  }
  const host = () => begin("host");
  function join(target) {
    notice = null;
    begin("guest", target);
  }

  /** The link in the address of this page. It is taken out at once, so that it is not kept or used twice. */
  function takeLink() {
    const { hash, pathname } = window.location;
    if (!hash) return null;
    window.history.replaceState(null, "", pathname);
    const link = share.readLink(hash);
    if (!link) notice = { tone: "warn", text: () => t("share.badLink") };
    return link;
  }

  const askServer = async () => (await fetch("/share-info", { cache: "no-store" })).json();

  async function start() {
    if (!window.isSecureContext || !window.crypto?.subtle) {
      show("insecure");
      return;
    }
    // Not waited for: some systems take long to answer.
    scanner.isAvailable().then((available) => {
      byId("tab-scan").hidden = !available;
      byId("apple-scan").hidden = available;
    });
    try {
      stunUrl = (await askServer()).stunUrl || "";
    } catch (error) {
      console.warn("Could not ask the server about sharing:", error); // The socket will say so too.
    }
    const link = takeLink();
    if (link) join(link);
    else host();
  }

  /* ---- What the session says ---- */
  function onEvent(event) {
    switch (event.type) {
      case "state": onState(event.state); break;
      case "text":
        log.addText(false, event.text);
        say(t("share.saidText", { text: event.text.slice(0, 200) }));
        break;
      case "seen": case "unseen":
        if (texts.has(event.id)) log.setTextState(texts.get(event.id), event.type === "seen" ? "seen" : "lost");
        texts.delete(event.id);
        break;
      default: onTransfer(event.transfer);
    }
  }

  let wasBroken = false;
  function onState({ phase, notice: why, ending, tries: count, isAway, isBroken }) {
    if (isBroken !== wasBroken) {
      wasBroken = isBroken;
      if (isBroken) say(t("share.waitsForNetwork"));
      else if (phase === "ready") say(t("share.goesOn"));
    }
    watchMoving();
    if (phase === "waiting" && why) {
      const key = { left: "share.noticeLeft", silent: "share.noticeSilent", broken: "share.noticeBroken", replaced: "share.noticeReplaced", late: "share.noticeLate" }[why];
      const isOwn = why === "replaced" || why === "late"; // Nothing the other device did.
      notice = { tone: "info", text: () => (count > 0 && !isOwn ? tn("share.noticeTries", count) : t(key)) };
    }
    if (isAway && phase !== "ready") say(phase === "connecting" || phase === "greeting" ? `${t("share.awayHeading")}. ${t("share.awayBody")}` : t("share.numberAway"));
    if (phase === "ended") {
      if (ending.error) console.warn("The connection was stopped:", ending.error);
      const failure = startProblem(ending);
      if (failure && role === "guest") { // Nobody was reached, so the person can simply try again.
        notice = { tone: "danger", text: failure };
        host();
        return;
      }
      if (ending.reason === "self" && !wasReady()) {
        host();
        return;
      }
    }
    render();
  }
  const wasReady = () => session.way !== null;

  /** The sentence for an end before anybody was reached, or null. */
  function startProblem({ reason, minutes, why }) {
    switch (reason) {
      case "noRoom": return () => t("share.noRoom");
      case "away": return () => t("share.stillAway");
      case "tooMany": {
        const key = { wrong: "share.tooMany", joins: "share.tooManyJoins", paused: "share.digitsPaused", traffic: "share.tooManyTraffic" }[why];
        return () => tn(key, minutes);
      }
      case "full": return () => t("share.full");
      case "crowded": return () => t("share.crowded");
      case "unreachable": return () => t("share.unreachable");
      case "expired": return () => t("share.expired");
      case "lost": return role === "host" && !session.other ? () => t("share.waitLost") : null;
      default: return null;
    }
  }

  function onTransfer(transfer) {
    const { direction, status } = transfer;
    log.showTransfer({ ...transfer, session });
    watchMoving();
    if (direction === "in" && status === "offered") {
      say(t("share.saidOffer", { name: otherName(), what: describe(transfer) }));
    }
    if (status !== "moving") renderReady();
  }
  const watchMoving = () => keepAwake(session.state.phase === "ready"
    && [session.sending, session.receiving].some((one) => ["moving", "finishing"].includes(one?.status)));
  function say(text) {
    byId("share-spoken").textContent = text;
  }
  const otherName = () => session.state.other?.name || t("share.someone");

  /* ---- Showing one part at a time ---- */
  function show(part) {
    if (part === shownPart) return;
    const first = shownPart === null;
    shownPart = part;
    for (const section of document.querySelectorAll("[data-share-state]")) section.hidden = section.dataset.shareState !== part;
    if (part !== "start") scanner.stop(byId("share-video"));
    // The heading and not a button, so that nobody agrees by pressing Enter without looking.
    if (!first) {
      document.querySelector(`[data-share-state="${part}"] h1`).focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }
  function text(id, value) {
    if (byId(id).textContent !== value) byId(id).textContent = value;
  }

  function render() {
    const { phase, number, ending, isAway } = session.state;
    if (phase === "asking" || phase === "confirming") {
      renderNumber(session.state);
      text("share-number", number);
      show("number");
    } else if (phase === "linking" || (phase === "greeting" && role === "host") || (role === "guest" && ["connecting", "greeting"].includes(phase))) {
      const [heading, body] = phase === "linking" ? ["share.linkingHeading", "share.linkingBody"]
        : role === "host" ? ["share.comingHeading", "share.comingBody"]
          : isAway ? ["share.awayHeading", "share.awayBody"] : ["share.callingHeading", "share.callingBody"];
      text("wait-heading", t(heading));
      text("wait-body", phase === "linking" && lineText(session.state) || t(body));
      byId("wait-cancel").hidden = role === "host" && phase === "greeting";
      show("wait");
    } else if (phase === "ready") {
      renderReady();
      // Not every time, because moving it takes the focus away from a button in it.
      if (byId("list-empty").nextElementSibling !== byId("share-log")) byId("list-empty").after(byId("share-log"));
      show("ready");
    } else if (phase === "ended" && !startProblem(ending)) {
      renderEnd(ending);
      show("ended");
    } else {
      renderStart();
      show("start");
    }
  }

  /** What to say while one of the two devices has no line and the other one waits for it. */
  const lineText = ({ isOffline, isAway }) => (isOffline ? t("share.numberOffline") : isAway ? t("share.numberAway") : "");

  /** Whoever has a question to answer gets two buttons, everybody else only a way out. */
  function renderNumber({ phase, asks, isTyped, ...state }) {
    const isHost = phase === "asking";
    const name = otherName();
    const [heading, body] = isHost ? (asks ? ["share.askHeading", "share.askBody"] : ["share.awaitGuestHeading", "share.awaitGuestBody"])
      : asks ? ["share.checkHeading", "share.checkBody"] : isTyped ? ["share.awaitHostHeading", "share.awaitHostBody"] : ["share.compareHeading", "share.compareBody"];
    text("number-heading", t(heading, { name }));
    text("number-body", t(body, { name }));
    text("number-line", lineText(state));
    byId("number-line").hidden = !lineText(state);
    const hadFocus = byId("number-host").contains(document.activeElement) || byId("number-guest").contains(document.activeElement);
    byId("number-host").hidden = !(isHost && asks);
    byId("number-guest").hidden = isHost || !asks;
    byId("number-cancel").hidden = asks;
    if (hadFocus && !asks) byId("number-heading").focus({ preventScroll: true });
  }

  /* ---- My code, scan, enter code ---- */
  const tabs = ["mine", "scan", "enter"];
  function chooseTab(name, focus = false) {
    tab = name;
    for (const one of tabs) {
      const selected = one === name;
      byId(`tab-${one}`).setAttribute("aria-selected", String(selected));
      byId(`tab-${one}`).tabIndex = selected ? 0 : -1;
      byId(`panel-${one}`).hidden = !selected;
    }
    if (focus) byId(`tab-${name}`).focus();
    if (name === "scan") scan();
    else scanner.stop(byId("share-video"));
  }

  let drawnLink = "";
  function renderStart() {
    if (notice) showNotice(byId("share-notice"), notice.text(), notice.tone);
    else hideNotice(byId("share-notice"));
    const { phase, room, ending } = session.state;
    const waiting = phase === "waiting";
    byId("mine-code").hidden = !waiting;
    byId("mine-wait").hidden = waiting;
    byId("mine-again").hidden = phase !== "ended";
    if (!waiting) {
      drawnLink = "";
      text("mine-text", phase === "ended" ? startProblem(ending)() : t("share.gettingCode"));
      return;
    }
    const link = share.makeLink(server, room.id, room.secret);
    if (link !== drawnLink) {
      drawnLink = link;
      drawCode(link);
      text("share-digits", `${room.code.slice(0, 3)} ${room.code.slice(3)}`);
      byId("share-until").dataset.at = Date.now() + room.expiresInSeconds * 1000;
    }
    const time = new Intl.DateTimeFormat(window.ClipCascadeI18n.locale, { hour: "2-digit", minute: "2-digit" }).format(Number(byId("share-until").dataset.at));
    text("share-until", session.state.isOffline ? t("share.reconnecting") : t("share.until", { time }));
  }

  /** Dark on white in both themes, because many cameras do not read it the other way round. */
  function drawCode(link) {
    const rows = window.ClipCascadeQr.encode(new TextEncoder().encode(link));
    const quiet = 4;
    const path = rows.flatMap((row, y) => row.map((dark, x) => (dark ? `M${x + quiet} ${y + quiet}h1v1h-1z` : ""))).join("");
    const svg = document.createElementNS(svgNamespace, "svg");
    const side = rows.length + 2 * quiet;
    svg.setAttribute("viewBox", `0 0 ${side} ${side}`);
    svg.setAttribute("shape-rendering", "crispEdges");
    const shape = document.createElementNS(svgNamespace, "path");
    shape.setAttribute("d", path);
    svg.append(shape);
    byId("share-qr").replaceChildren(svg);
  }

  async function sendLink() {
    if (!drawnLink) return;
    if (navigator.share) {
      try {
        await navigator.share({ title: "ClipCascade", url: drawnLink });
        return;
      } catch (error) {
        if (error.name === "AbortError" || error.name === "InvalidStateError") return; // Closed again, or open already.
      }
    }
    await copyText(drawnLink);
  }

  function showScanText(key, otherServer = "") {
    scanText = key;
    scanServer = otherServer;
    text("scan-text", t(key, { server: otherServer }));
  }
  async function scan() {
    showScanText("share.scanStarting");
    try {
      if (await scanner.start(byId("share-video"), onScanned)) showScanText("share.scanHint");
    } catch (error) {
      console.warn("The camera could not be opened:", error);
      scanner.stop(byId("share-video"));
      showScanText("share.scanDenied");
    }
  }
  function onScanned(code) {
    const link = share.readLink(code);
    if (!link || !link.server) showScanText("share.scanWrong");
    else if (link.server !== server) showScanText("share.scanOther", link.server);
    else {
      chooseTab("mine");
      join(link);
    }
  }

  function enterCode(event) {
    event.preventDefault();
    const input = byId("share-code");
    const code = share.readCode(input.value);
    setFieldError(input, code ? "" : t("share.enterWrong"));
    if (!code) {
      input.focus();
      return;
    }
    input.value = "";
    join({ code });
  }

  /* ---- Connected ---- */
  function renderReady() {
    if (session.state.phase !== "ready") return;
    const { way, relayLeft, isBroken } = session.state;
    text("other-name", otherName());
    text("other-way", isBroken ? t("share.waitsForNetwork") : way === "direct" ? t("share.wayDirect") : relayLeft === null ? t("share.wayRelay") : t("share.wayRelayLeft", { left: formatSize(relayLeft) }));
    const { sending, receiving } = session;
    const isBusy = counting || (sending !== null && ["offered", "moving", "finishing"].includes(sending.status));
    for (const id of ["share-pick", "share-pick-folder"]) byId(id).disabled = isBusy;
    // One blue button at a time: whoever is asked something should answer that first.
    byId("share-text-send").classList.toggle("btn-primary", receiving?.status !== "offered");
    if (readyNotice) showNotice(byId("ready-notice"), readyNotice(), "warn");
    else hideNotice(byId("ready-notice"));
  }
  function warn(describe) {
    readyNotice = describe;
    renderReady();
  }

  /** The sentence for something that could not be sent. */
  function problemWith(error) {
    if (!(error instanceof share.ShareProblem)) throw error;
    switch (error.reason) {
      case "tooManyFiles": return () => t("share.tooManyFiles", { max: share.MAX_FILES });
      case "folderTooLarge": return () => t("share.folderTooLarge", { max: share.MAX_FOLDER_FILES });
      case "badPaths": return () => t("share.badPaths");
      case "noFolders": return () => t("share.noFolders", { name: otherName() });
      case "busy": return () => t("share.busy");
      case "overLimit": return () => t("share.overLimit", { left: formatSize(error.detail.left) });
      case "tooLong": return () => t("share.textTooLong", { max: share.MAX_TEXT });
      default: return () => t("share.failed");
    }
  }

  function sendText(event) {
    event.preventDefault();
    const input = byId("share-text");
    const content = input.value;
    if (!content.trim()) {
      input.focus();
      return;
    }
    try {
      const id = session.sendText(content);
      texts.set(id, log.addText(true, content));
      input.value = "";
      warn(null);
    } catch (error) {
      warn(problemWith(error));
    }
    input.focus();
  }

  function sendFiles(files) {
    if (!files.length) return;
    try {
      session.offer(files.map(save.sourceOf));
      warn(null);
    } catch (error) {
      warn(problemWith(error));
    }
  }

  /* ---- Whole folders ---- */
  let counting = false;
  /** found: a promise of {files: [{file, path}], folders, name, unreadable}, see share-save.js. */
  async function sendFolders(find) {
    const own = session;
    if (!own.state.takesFolders) {
      warn(() => t("share.noFolders", { name: otherName() }));
      return;
    }
    counting = true;
    let shown = 0;
    const count = (number) => {
      if (number - shown < 50 && number !== 1) return;
      shown = number;
      warn(() => tn("share.counting", number));
    };
    warn(() => t("share.countingFirst"));
    try {
      const { files, folders, name, unreadable } = await find(count);
      if (session !== own) return;
      counting = false;
      if (!files.length) {
        warn(() => (unreadable ? tn("share.folderUnreadable", unreadable) : t("share.folderEmpty")));
        return;
      }
      own.offer(files.map(({ file, path }) => save.sourceOf(file, path)), { name, folders });
      warn(unreadable ? () => tn("share.folderUnreadable", unreadable) : null);
    } catch (error) {
      counting = false;
      if (session === own) warn(problemWith(error));
    } finally {
      counting = false;
      renderReady();
    }
  }

  /** The window for choosing a place belongs to the browser. It can stay open, unseen, for as long as it likes, so the page says what it waits for. */
  async function accept(number, asDownload) {
    const own = session;
    const transfer = { ...own.receiving, session: own };
    const attempt = log.setSaving(transfer, save.canPick(transfer) && !asDownload ? "asking" : null);
    let sink = null;
    try {
      sink = await save.open(transfer, (files) => {
        if (!files) return;
        log.keep(transfer, files, save.memoryLimit);
        saveAtOnce(files);
      }, asDownload);
    } catch (error) {
      console.warn("Could not prepare to save:", error);
      log.setSaving(transfer, "noWindow", attempt);
      return;
    }
    if (!sink) {
      log.setSaving(transfer, "closed", attempt);
      return;
    }
    // While the person was choosing a place the other side may have changed its mind, or it became a download.
    if (!own.accept(number, sink)) sink.abort();
    else if (sink.keepsPart) log.keepsPart(transfer);
  }

  function watchDrops() {
    const area = byId("share-drop");
    const hasFiles = (event) => [...(event.dataTransfer?.types ?? [])].includes("Files");
    // Over the whole page, or a file dropped beside the area would open and end everything.
    for (const name of ["dragenter", "dragover"]) {
      window.addEventListener(name, (event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        area.classList.toggle("is-over", shownPart === "ready");
      });
    }
    window.addEventListener("dragleave", (event) => { if (!event.relatedTarget) area.classList.remove("is-over"); });
    window.addEventListener("drop", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      area.classList.remove("is-over");
      if (shownPart !== "ready") return;
      // Both only exist until this function is done.
      const entries = [...event.dataTransfer.items].map((item) => item.webkitGetAsEntry?.()).filter(Boolean);
      const files = [...event.dataTransfer.files];
      if (entries.some(({ isDirectory }) => isDirectory)) sendFolders((count) => save.readDropped(entries, share.MAX_FOLDER_FILES, count));
      else sendFiles(files);
    });
  }

  async function end() {
    const own = session;
    if (log.isBusy && !await confirmDialog({ title: t("share.leaveHeading"), body: t("share.leaveBody"), action: t("share.leaveAction"), danger: true })) return;
    if (session === own) own.leave();
  }

  /* ---- The end ---- */
  const endings = {
    self: ["share.endSelfHeading", "share.endSelfBody"], left: ["share.endLeftHeading", "share.endLeftBody"],
    rejected: ["share.endRejectedHeading", "share.endRejectedBody"], lost: ["share.endLostHeading", "share.endLostBody"],
    noRoute: ["share.endNoRouteHeading", "share.endNoRouteBody"], relayUsed: ["share.endUsedHeading", "share.endUsedBody"],
    lostOwn: ["share.endLostHeading", "share.endLostOwnBody"], triesOwn: ["share.endTriesOwnHeading", "share.endTriesOwnBody"],
    tries: ["share.endTriesHeading", "share.endTriesBody"], triesGuest: ["share.endTriesGuestHeading", "share.endTriesGuestBody"],
    unverified: ["share.endUnverifiedHeading", "share.endUnverifiedBody"], broken: ["share.endBrokenHeading", "share.endBrokenBody"],
  };
  function renderEnd({ reason, usedUp, own }) {
    const which = own ? `${reason}Own` : reason === "tries" && role === "guest" ? "triesGuest" : reason;
    const [heading, body] = endings[which] ?? endings[reason] ?? endings.broken;
    text("end-heading", t(heading));
    text("end-body", t({ day: "share.endDayBody", month: "share.endMonthBody" }[usedUp] ?? body));
    text("end-again", t(reason === "tries" ? "share.newCode" : "share.again"));
    byId("end-list").hidden = log.isEmpty;
    byId("end-list").append(byId("share-log"));
  }
  function again() {
    log.clear();
    notice = null;
    if (session.state.ending?.reason === "tries") tries.count = 0; // The person has read it and wants to go on.
    chooseTab("mine");
    host();
  }

  /* ---- Buttons ---- */
  for (const name of tabs) byId(`tab-${name}`).addEventListener("click", () => chooseTab(name));
  document.querySelector(".share-tabs").addEventListener("keydown", (event) => {
    const shown = tabs.filter((name) => !byId(`tab-${name}`).hidden);
    const index = shown.indexOf(tab);
    const next = { ArrowRight: shown[(index + 1) % shown.length], ArrowLeft: shown[(index + shown.length - 1) % shown.length], Home: shown[0], End: shown[shown.length - 1] }[event.key];
    if (!next) return;
    event.preventDefault();
    chooseTab(next, true);
  });
  byId("share-link").addEventListener("click", sendLink);
  byId("mine-again").addEventListener("click", () => { notice = null; host(); });
  byId("panel-enter").noValidate = true;
  byId("panel-enter").addEventListener("submit", enterCode);
  byId("wait-cancel").addEventListener("click", () => session.leave());
  byId("number-cancel").addEventListener("click", () => {
    notice = null;
    if (role === "host") session.reject();
    else session.leave();
  });
  byId("guest-no").addEventListener("click", () => session.reject());
  byId("guest-yes").addEventListener("click", () => session.approve());
  byId("number-no").addEventListener("click", () => { notice = null; session.reject(); });
  byId("number-yes").addEventListener("click", () => { notice = null; session.approve(); });
  byId("share-leave").addEventListener("click", end);
  byId("end-again").addEventListener("click", again);
  byId("share-text-form").addEventListener("submit", sendText);
  byId("share-text").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) sendText(event);
  });
  byId("share-pick").addEventListener("click", () => byId("share-files").click());
  byId("share-files").addEventListener("change", ({ target }) => {
    sendFiles([...target.files]);
    target.value = ""; // So that the same file can be chosen again.
  });
  // Not every phone can choose a folder in the browser.
  byId("share-pick-folder").hidden = !("webkitdirectory" in byId("share-folder"));
  byId("share-pick-folder").addEventListener("click", () => {
    if (session.state.takesFolders) byId("share-folder").click();
    else warn(() => t("share.noFolders", { name: otherName() }));
  });
  byId("share-folder").addEventListener("change", ({ target }) => {
    const files = [...target.files];
    target.value = "";
    sendFolders(async () => save.readChosen(files)); // Also without files: an empty folder looks like that.
  });
  watchDrops();

  document.addEventListener("clipcascade:language", () => {
    if (!session) return;
    log.redrawAll();
    showScanText(scanText, scanServer);
    render();
  });
  // Someone who passes the link on in another app comes back to a page whose line may be gone.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) hiddenSince = Date.now();
    else if (session?.state.isOffline || session?.state.isBroken || Date.now() - hiddenSince >= SLEPT_MS) session?.refresh();
  });
  window.addEventListener("online", () => session?.refresh());
  document.addEventListener("visibilitychange", () => {
    if (shownPart !== "start" || tab !== "scan") return;
    if (document.hidden) scanner.stop(byId("share-video"));
    else scan();
  });
  window.addEventListener("hashchange", () => {
    if (!window.location.hash || shownPart === "insecure") return;
    const busy = ["asking", "linking", "ready", "confirming"].includes(session?.state.phase);
    const link = takeLink();
    if (busy) return;
    if (link) join(link);
    else render();
  });
  window.addEventListener("beforeunload", (event) => {
    if (!log.isBusy) return;
    event.preventDefault();
    event.returnValue = true; // For older browsers.
  });
  window.addEventListener("pagehide", () => {
    const own = session;
    session = null; // Or the page would ask for a new code while it closes.
    own?.leave(true);
    scanner.stop(byId("share-video"));
  });
  // Brought back by the "back" button with a connection that has ended.
  window.addEventListener("pageshow", (event) => { if (event.persisted) window.location.reload(); });

  start();
})();
