(function () {
  "use strict";
  const { validate } = window.ClipCascadeUI;
  const form = document.getElementById("loginForm");
  const password = document.getElementById("password");

  // Our own messages replace the browser's, so they are in the chosen language.
  form.noValidate = true;
  form.addEventListener("submit", (event) => {
    if (!validate(form)) event.preventDefault();
  });
  form.addEventListener("formdata", (event) => {
    // Keep the entered password available to password managers while
    // preserving the server's SHA3-512 password protocol on submission.
    event.formData.set("password", sha3_512(password.value));
  });
})();
