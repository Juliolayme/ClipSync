(function () {
  "use strict";
  const { t } = window.ClipCascadeI18n;
  const { el, handleSubmit, showNotice, hideNotice, UserMessage } = window.ClipCascadeUI;
  const form = document.getElementById("loginForm");
  const password = document.getElementById("password");
  // Not in the page as it is served, where the apps look for what went wrong.
  const problem = el("div", { class: "notice", role: "alert", "data-form-error": true, hidden: true });
  form.querySelector(".field").before(problem);
  const username = document.getElementById("username");
  // After a mistake the name stands there again. Only this tab keeps it, and only until the next page is here, see main.js.
  const TRIED = "clipcascade.login.tried";
  try {
    const tried = window.sessionStorage.getItem(TRIED);
    window.sessionStorage.removeItem(TRIED);
    if (tried && !username.value && new URLSearchParams(window.location.search).has("error")) {
      username.value = tried;
      // After ui.js has put the button for showing it beside the box, which takes the focus away.
      document.addEventListener("DOMContentLoaded", () => password.focus());
    }
  } catch (error) {
    // This browser keeps nothing.
  }
  let shape = null; // What the server compares. The password itself never leaves this page.

  handleSubmit(form, async () => {
    hideNotice(problem);
    try {
      const parameters = await window.ClipCascadePasswords.parametersOf(username.value);
      if (parameters.v === 2) showNotice(problem, t("form.working"), "info");
      shape = await window.ClipCascadeKeys.signInForm(password.value, parameters);
    } catch (error) {
      if (!(error instanceof UserMessage)) console.warn("Could not make the sign-in form:", error);
      showNotice(problem, error instanceof UserMessage ? error.message : t("form.failed"));
      return;
    }
    try {
      window.sessionStorage.setItem(TRIED, username.value);
    } catch (error) {
      // As above.
    }
    form.submit(); // The page that comes says how it went.
  });
  form.addEventListener("formdata", (event) => {
    // Keep the entered password available to password managers.
    event.formData.set("password", shape || "");
  });
  // Coming back to this page with the browser's own button.
  window.addEventListener("pageshow", (event) => {
    if (!event.persisted) return;
    shape = null;
    hideNotice(problem);
  });
})();
