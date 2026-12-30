/*
 * The fields for passwords, see docs/v1/KEYS.md, sections 9 and 10: the button that makes one, the warning
 * about letters that are easy to mistype, and the question how an account wants its password.
 */
(function () {
  "use strict";
  const { t, apply } = window.ClipCascadeI18n;
  const { el, showPassword, UserMessage } = window.ClipCascadeUI;
  const keys = window.ClipCascadeKeys;
  const TIMEOUT_MS = 30000;
  const FIRST_VERSION_WITH_KEYS = "3.13.0"; // The first apps that can use an account made here with a key of its own.

  /** Below each new password: "Make a password for me", and a line that changes with what is typed. */
  function addTools(input) {
    const field = input.closest(".field");
    const again = document.querySelector(`[data-match="${input.id}"]`);
    const note = el("p", { class: "hint", role: "status", hidden: true });
    const say = (key) => {
      note.hidden = !key;
      note.textContent = "";
      if (key) note.dataset.i18n = key;
      else delete note.dataset.i18n;
      apply(field);
    };
    const button = el("button", {
      type: "button", class: "btn btn-sm", "data-i18n": "form.makePassword",
      onclick: () => {
        const password = keys.generatePassword();
        for (const one of [input, again]) {
          one.value = password;
          one.dispatchEvent(new Event("input", { bubbles: true }));
          showPassword(one);
        }
        say("form.passwordMade");
      },
    });
    field.append(el("div", { class: "actions" }, button), note);
    input.addEventListener("input", () => say(input.value && keys.isRisky(input.value) ? "form.passwordRisky" : ""));
    input.form.addEventListener("reset", () => say(""));
    say("");
  }

  /** How the server wants a password: {v: 1}, or {v: 2, …}. Fails with a message that can be shown. */
  async function ask(address) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    try {
      const response = await fetch(address, { cache: "no-store", credentials: "same-origin", signal: controller.signal });
      if (response.status === 429) throw new UserMessage(t("form.askedTooOften"));
      const parameters = response.ok && !response.redirected ? await response.json() : null;
      if (parameters?.v !== 1 && parameters?.v !== 2) throw new Error(`No parameters, HTTP ${response.status}`);
      return parameters;
    } catch (error) {
      if (error instanceof UserMessage) throw error;
      console.warn("Could not ask how the password is wanted:", error);
      throw new UserMessage(t("form.failed"));
    } finally {
      clearTimeout(timer);
    }
  }
  /** For a name that does not exist too, so the answer says nothing about that. */
  const parametersOf = (username) => ask(`/sign-in-parameters?${new URLSearchParams({ username })}`);
  const parametersOfNewAccount = () => ask("/sign-in-parameters/new-account");

  /** Fills in what somebody with a new account has to know, or hides it. */
  function showNewAccountNote(node, { v }) {
    node.hidden = v !== 2;
    node.textContent = v === 2 ? t("form.needsVersion", { version: FIRST_VERSION_WITH_KEYS }) : "";
  }

  document.addEventListener("DOMContentLoaded", () => {
    for (const input of document.querySelectorAll('input[data-rule="password"]')) addTools(input);
  });

  window.ClipCascadePasswords = { parametersOf, parametersOfNewAccount, showNewAccountNote };
})();
