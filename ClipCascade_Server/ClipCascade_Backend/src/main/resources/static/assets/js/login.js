(function () {
  "use strict";
  const { t } = window.ClipCascadeI18n;
  const { el, handleSubmit, showNotice, hideNotice, UserMessage } = window.ClipCascadeUI;
  const form = document.getElementById("loginForm");
  const password = document.getElementById("password");
  // Not in the page as it is served, where the apps look for what went wrong.
  const problem = el("div", { class: "notice", role: "alert", "data-form-error": true, hidden: true });
  form.querySelector(".field").before(problem);
  let shape = null; // What the server compares. The password itself never leaves this page.

  handleSubmit(form, async () => {
    hideNotice(problem);
    try {
      const parameters = await window.ClipCascadePasswords.parametersOf(document.getElementById("username").value);
      if (parameters.v === 2) showNotice(problem, t("form.working"), "info");
      shape = await window.ClipCascadeKeys.signInForm(password.value, parameters);
    } catch (error) {
      if (!(error instanceof UserMessage)) console.warn("Could not make the sign-in form:", error);
      showNotice(problem, error instanceof UserMessage ? error.message : t("form.failed"));
      return;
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
