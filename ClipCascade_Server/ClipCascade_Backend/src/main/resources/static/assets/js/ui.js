/* Small shared building blocks: icons, notices, dialogs, form checks. Everything sets text, never HTML. */
(function () {
  "use strict";
  const { t, apply } = window.ClipCascadeI18n;
  const svgNamespace = "http://www.w3.org/2000/svg";
  const apple = window.ClipCascadeApple; // Only set on an iPhone or iPad, see theme.js.

  function icon(name) {
    const svg = document.createElementNS(svgNamespace, "svg");
    svg.setAttribute("class", "icon");
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(svgNamespace, "use");
    use.setAttribute("href", `/assets/images/icons.svg#${name}`);
    svg.append(use);
    return svg;
  }
  const setIcon = (svg, name) => svg.querySelector("use").setAttribute("href", `/assets/images/icons.svg#${name}`);

  /** el("button", {class: "btn", onclick: fn}, "text", node). Strings become text nodes. */
  function el(tag, attributes = {}, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes)) {
      if (value === null || value === undefined || value === false) continue;
      if (typeof value === "function") node.addEventListener(name.slice(2), value);
      else node.setAttribute(name, value === true ? "" : value);
    }
    node.append(...children.filter((child) => child !== null && child !== undefined));
    return node;
  }

  /* ---- Toasts ---- */
  // In the page from the start, because screen readers only hear what comes into a place that they know.
  const toastHolder = el("div", { class: "toasts", role: "status", "aria-live": "polite" });
  function toast(message, tone = "ok") {
    if (!toastHolder.isConnected) document.body.append(toastHolder);
    const item = el("div", { class: `toast toast-${tone}` }, icon(tone === "danger" ? "alert" : "check"), el("span", {}, message));
    toastHolder.replaceChildren(item);
    setTimeout(() => item.remove(), tone === "danger" ? 9000 : 5000);
  }

  /* ---- Notice boxes inside a page or dialog ---- */
  /** retry adds a "Try again" button that runs it. */
  function showNotice(box, message, tone = "danger", retry = null) {
    if (!box) return;
    box.className = `notice notice-${tone}`;
    box.replaceChildren(icon(tone === "ok" ? "check" : tone === "info" ? "info" : "alert"), el("div", {}, message),
      retry ? el("button", { type: "button", class: "btn btn-sm", "data-i18n": "common.retry", onclick: () => retry() }, t("common.retry")) : "");
    box.hidden = false;
  }
  function hideNotice(box) {
    box.hidden = true;
    box.replaceChildren();
  }

  /* ---- Dialogs ---- */
  /** After a dialog the browser focuses what opened it. When that is gone or hidden, focus the page's heading. */
  function keepFocusInPage() {
    const active = document.activeElement;
    if (active && active !== document.body) return;
    [...document.querySelectorAll("main h1")].find((heading) => heading.offsetParent)?.focus({ preventScroll: true });
  }
  /** Asks a yes/no question. Resolves to true only when the action button is pressed. */
  function confirmDialog({ title, body, action, danger = false }) {
    return new Promise((resolve) => {
      let confirmed = false;
      const titleNode = el("h2", { id: "confirm-title" }, title);
      const bodyNode = el("p", { id: "confirm-body" }, body);
      const cancel = el("button", { type: "button", class: "btn", autofocus: true, onclick: () => dialog.close() }, t("common.cancel"));
      const accept = el("button", {
        type: "button",
        class: danger ? "btn btn-danger-fill" : "btn btn-primary",
        onclick: () => { confirmed = true; dialog.close(); },
      }, action);
      const dialog = el("dialog", { role: "alertdialog", "aria-labelledby": "confirm-title", "aria-describedby": "confirm-body" },
        titleNode, bodyNode, el("div", { class: "actions actions-end" }, cancel, accept));
      dialog.addEventListener("close", () => { dialog.remove(); keepFocusInPage(); resolve(confirmed); });
      document.body.append(dialog);
      dialog.showModal();
    });
  }

  /**
   * Opens a form dialog that is already in the page. onSubmit may throw an Error whose
   * message is shown in the dialog; otherwise the dialog closes.
   */
  function openFormDialog(dialog, onSubmit) {
    const form = dialog.querySelector("form");
    const error = dialog.querySelector("[data-form-error]");
    const reset = () => {
      form.reset();
      clearErrors(form);
      hideNotice(error);
      for (const input of form.querySelectorAll("[data-revealed]")) hidePassword(input);
    };
    reset();
    dialog.querySelector("[data-close]").onclick = () => dialog.close();
    // Passwords must not stay in the page after the dialog is closed, by any route.
    dialog.onclose = () => { reset(); keepFocusInPage(); };
    handleSubmit(form, async () => {
      hideNotice(error);
      try {
        // For what takes a while: says so in the dialog, until it is over.
        await onSubmit(new FormData(form), (message) => showNotice(error, message, "info"));
        dialog.close();
      } catch (failure) {
        if (!(failure instanceof UserMessage)) console.warn("Form failed:", failure);
        showNotice(error, failure instanceof UserMessage ? failure.message : t("form.failed"));
      }
    });
    dialog.showModal();
  }
  /** An error whose text is already translated and safe to show. */
  class UserMessage extends Error {}

  /* ---- Forms: messages in the chosen language, tied to their field ---- */
  const REFUSALS = {
    characters: "form.passwordCharacters", short: "form.passwordShort", long: "form.passwordLong", common: "form.passwordCommon",
  };
  function fieldError(input) {
    const value = input.value;
    if (input.validity.valueMissing) return t("form.required");
    if (value && input.dataset.rule === "username" && value !== value.trim()) return t("form.usernameSpaces");
    if (value && input.dataset.rule === "password") {
      const refusal = window.ClipCascadeKeys.refusal(value);
      if (refusal) return t(REFUSALS[refusal]);
      const present = document.getElementById(input.dataset.notLike)?.value;
      if (present && present.normalize("NFC") === value.normalize("NFC")) return t("form.passwordSame");
    }
    if (value && input.minLength > 0 && value.length < input.minLength) return t("form.tooShort", { min: input.minLength });
    if (input.dataset.match && value !== document.getElementById(input.dataset.match).value) return t("form.passwordMismatch");
    return "";
  }
  function setFieldError(input, message) {
    const field = input.closest(".field");
    let note = field.querySelector(".field-error");
    if (!note) {
      note = el("p", { class: "field-error", id: `${input.id}-error` });
      let place = input; // Right below the box, also where a button or a sentence follows it.
      while (place.parentElement !== field) place = place.parentElement;
      place.after(note);
      const described = input.getAttribute("aria-describedby");
      input.setAttribute("aria-describedby", described ? `${described} ${note.id}` : note.id);
    }
    note.textContent = message;
    note.hidden = !message;
    if (message) input.setAttribute("aria-invalid", "true");
    else input.removeAttribute("aria-invalid");
  }
  function clearErrors(form) {
    for (const input of form.querySelectorAll('[aria-invalid="true"]')) setFieldError(input, "");
  }
  function validate(form) {
    let first = null;
    for (const input of form.querySelectorAll(".field input, .field textarea")) {
      const message = fieldError(input);
      if (message || input.hasAttribute("aria-invalid")) setFieldError(input, message);
      if (message && !first) first = input;
    }
    if (first) first.focus();
    return !first;
  }
  /** Runs an async handler once per submit, with the form's buttons locked meanwhile. */
  function handleSubmit(form, handler) {
    form.noValidate = true;
    form.onsubmit = async (event) => {
      event.preventDefault();
      if (form.dataset.busy || !validate(form)) return;
      form.dataset.busy = "true";
      const submit = form.querySelector('[type="submit"]');
      submit.disabled = true;
      try {
        await handler();
      } finally {
        delete form.dataset.busy;
        submit.disabled = false;
      }
    };
  }

  /* ---- Show or hide a password ---- */
  function showPassword(input) {
    const button = input.parentElement.querySelector("button");
    input.type = "text";
    input.dataset.revealed = "true";
    button.dataset.i18nAttr = "aria-label:controls.hidePassword;title:controls.hidePassword";
    setIcon(button.firstElementChild, "eye-off");
    apply(button.parentElement);
  }
  function hidePassword(input) {
    input.type = "password";
    delete input.dataset.revealed;
    const button = input.parentElement.querySelector("button");
    button.dataset.i18nAttr = "aria-label:controls.showPassword;title:controls.showPassword";
    setIcon(button.firstElementChild, "eye");
    apply(button.parentElement);
  }
  function addRevealButtons(scope = document) {
    for (const input of scope.querySelectorAll('input[type="password"]')) {
      const holder = el("div", { class: "reveal" });
      input.replaceWith(holder);
      const button = el("button", { type: "button", "aria-controls": input.id }, icon("eye"));
      holder.append(input, button);
      hidePassword(input);
      button.addEventListener("click", () => (input.dataset.revealed ? hidePassword(input) : showPassword(input)));
    }
  }

  /* ---- Copy and download ---- */
  async function copyText(text) {
    try {
      // The Clipboard API only exists on https and localhost. Home servers often use plain http.
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
      else copyWithSelection(text);
      toast(t("common.copied"));
    } catch (error) {
      toast(t("common.copyFailed"), "danger");
    }
  }
  function copyWithSelection(text) {
    const previous = document.activeElement;
    const area = el("textarea", { readonly: true, class: "visually-hidden", "aria-hidden": "true" });
    area.value = text;
    document.body.append(area);
    area.select();
    area.setSelectionRange(0, text.length); // For iPhones, where select() can leave nothing selected.
    const copied = document.execCommand("copy");
    area.remove();
    if (previous) previous.focus();
    if (!copied) throw new Error("Copy was refused");
  }
  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = el("a", { href: url, download: filename });
    document.body.append(link);
    link.click();
    link.remove();
    // An iPhone asks first, and only reads the file after the answer.
    setTimeout(() => URL.revokeObjectURL(url), apple ? 300000 : 60000);
  }

  /* ---- Files that are only in the page: [{name, blob}]. The blob is null when it had to make room ---- */
  /**
   * An iPhone asks about each download, and of several that begin together some are lost. Opened from the home
   * screen or inside another app it may have no downloads, or leave the page for one. Then a press has to do it.
   */
  const downloadsAtOnce = (files) => !apple || (apple === "safari" && files.length === 1);
  function saveAtOnce(files) {
    if (downloadsAtOnce(files)) for (const { blob, name } of files) downloadBlob(blob, name);
  }
  /** The sentence for files that have arrived. */
  function savedText(files) {
    if (!apple) return "share.doneMemory";
    if (files.every(({ blob }) => !blob)) return "apple.dropped";
    return downloadsAtOnce(files) ? "apple.doneAsked" : "apple.doneWaiting";
  }

  /** The window of the system that saves to Files or Photos, all at once. */
  const asData = (files) => ({ files: files.map(({ blob, name }) => new File([blob], name, { type: blob.type })) });
  const canHandOver = (files) => Boolean(apple && files.length && navigator.canShare?.(asData(files)));
  async function handOver(files) {
    try {
      await navigator.share(asData(files));
    } catch (error) {
      if (error.name === "AbortError" || error.name === "InvalidStateError") return; // Closed again, or open already.
      console.warn("The window for saving did not open:", error);
      if (files.length === 1) downloadBlob(files[0].blob, files[0].name);
      else toast(t("apple.saveFailed"), "danger");
    }
  }
  function saveButtons(files, look = "btn") {
    const kept = files.filter(({ blob }) => blob);
    const isHandedOver = canHandOver(kept);
    const button = (label, save) => el("button", { type: "button", class: look, onclick: save }, icon("download"), el("span", {}, label));
    const each = (file) => button(t("share.save", { name: file.name }), () => (isHandedOver && apple !== "safari" ? handOver([file]) : downloadBlob(file.blob, file.name)));
    return [
      ...(isHandedOver ? [button(t("apple.chooseWhere"), () => handOver(kept))] : []),
      ...(isHandedOver && apple !== "safari" && kept.length === 1 ? [] : kept.map(each)),
    ];
  }

  /* ---- The screen stays on while files move, because a phone that locks stops the page ---- */
  let staysAwake = false;
  let wakeLock = null;
  let asksForLock = false;
  async function renewWakeLock() {
    if (!navigator.wakeLock || asksForLock) return;
    if (staysAwake && !document.hidden && (!wakeLock || wakeLock.released)) {
      asksForLock = true;
      try {
        wakeLock = await navigator.wakeLock.request("screen");
      } catch (error) {
        // The battery is low, for example. Then the page asks people to keep the screen on.
      }
      asksForLock = false;
    }
    if (!staysAwake && wakeLock) {
      const own = wakeLock;
      wakeLock = null;
      own.release().catch(() => {});
    }
  }
  function keepAwake(isNeeded) {
    if (isNeeded === staysAwake) return;
    staysAwake = isNeeded;
    renewWakeLock();
  }
  document.addEventListener("visibilitychange", renewWakeLock); // The browser takes the lock back when the page is hidden.

  document.addEventListener("DOMContentLoaded", () => {
    addRevealButtons();
    document.body.append(toastHolder);
    // Messages already on screen would otherwise stay in the old language.
    document.addEventListener("clipcascade:language", () => {
      for (const form of document.querySelectorAll("form")) clearErrors(form);
      for (const box of document.querySelectorAll("[data-form-error]")) hideNotice(box);
    });
  });

  window.ClipCascadeUI = {
    icon, setIcon, el, toast, showNotice, hideNotice, confirmDialog, openFormDialog, UserMessage,
    setFieldError, validate, handleSubmit, addRevealButtons, showPassword, copyText, downloadBlob,
    saveAtOnce, savedText, saveButtons, keepAwake,
  };
})();
