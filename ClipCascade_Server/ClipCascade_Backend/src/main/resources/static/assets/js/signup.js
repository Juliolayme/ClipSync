(function () {
  "use strict";
  const { t } = window.ClipCascadeI18n;
  const { handleSubmit, setFieldError, showNotice, hideNotice, UserMessage } = window.ClipCascadeUI;
  const { parametersOfNewAccount, showNewAccountNote } = window.ClipCascadePasswords;
  const form = document.getElementById("signupForm");
  const captchaInput = document.getElementById("captchaInput");
  const errorBox = document.getElementById("errorDiv");

  function refreshCaptcha() {
    captchaInput.value = "";
    document.getElementById("captchaImage").src = `/captcha?${Date.now()}`;
  }
  document.getElementById("captcha-reload").addEventListener("click", () => {
    refreshCaptcha();
    captchaInput.focus();
  });

  // Only said early here. What counts is the answer at the moment of making the account.
  let parameters = { v: 1 };
  const showNote = () => showNewAccountNote(document.getElementById("new-account-note"), parameters);
  parametersOfNewAccount().then((answer) => {
    parameters = answer;
    showNote();
  }).catch(() => {});
  document.addEventListener("clipcascade:language", showNote);

  handleSubmit(form, async () => {
    hideNotice(errorBox);
    const data = new FormData(form);
    data.delete("confirmPassword");
    try {
      parameters = await parametersOfNewAccount();
      showNote();
      if (parameters.v === 2) showNotice(errorBox, t("form.working"), "info");
      const { newPassword, ...settings } = await window.ClipCascadeKeys.newPasswordFields(document.getElementById("password").value, parameters.v);
      data.set("password", newPassword);
      for (const [name, value] of Object.entries(settings)) data.set(name, value);
      const response = await fetch(form.action, { method: "POST", body: data });
      if (response.ok) {
        window.location.href = "/login?registered";
        return;
      }
      const reason = (await response.text()).toLowerCase();
      hideNotice(errorBox);
      refreshCaptcha(); // Each picture can be used once.
      if (reason.includes("captcha")) {
        setFieldError(captchaInput, t("signup.errorCaptcha"));
        captchaInput.focus();
      } else if (reason.includes("reloadpage")) {
        showNotice(errorBox, t("form.reloadPage"));
      } else if (reason.includes("signup is disabled")) {
        showNotice(errorBox, t("signup.errorDisabled"));
      } else if (reason.includes("invalid user")) {
        showNotice(errorBox, t("signup.errorUser"));
      } else {
        showNotice(errorBox, t("signup.errorOther"));
      }
    } catch (error) {
      if (!(error instanceof UserMessage)) console.warn("Sign up failed:", error);
      showNotice(errorBox, error instanceof UserMessage ? error.message : t("signup.errorOther"));
    }
  });
})();
