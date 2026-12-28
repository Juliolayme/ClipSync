(function () {
  "use strict";
  const { t } = window.ClipCascadeI18n;
  const { handleSubmit, setFieldError, showNotice, hideNotice } = window.ClipCascadeUI;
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

  handleSubmit(form, async () => {
    hideNotice(errorBox);
    const data = new FormData(form);
    data.set("password", sha3_512(document.getElementById("password").value));
    data.delete("confirmPassword");
    try {
      const response = await fetch(form.action, { method: "POST", body: data });
      if (response.ok) {
        window.location.href = "/login?registered";
        return;
      }
      const reason = (await response.text()).toLowerCase();
      refreshCaptcha(); // Each picture can be used once.
      if (reason.includes("captcha")) {
        setFieldError(captchaInput, t("signup.errorCaptcha"));
        captchaInput.focus();
      } else if (reason.includes("signup is disabled")) {
        showNotice(errorBox, t("signup.errorDisabled"));
      } else if (reason.includes("invalid user")) {
        showNotice(errorBox, t("signup.errorUser"));
      } else {
        showNotice(errorBox, t("signup.errorOther"));
      }
    } catch (error) {
      console.warn("Sign up failed:", error);
      showNotice(errorBox, t("signup.errorOther"));
    }
  });
})();
