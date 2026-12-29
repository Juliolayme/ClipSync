/*
 * The page that a scanned code opens, see docs/v1/LINK.md. It hands the part of its address after
 * the # to the app, unchanged, and sends it nowhere else.
 */
(function () {
  "use strict";
  // Version, id, secret, and up to three more addresses of the same server.
  const completeCode = /^#1,[\w-]{22},[\w-]{43}(?:,\d{1,3}(?:\.\d{1,3}){3}){0,3}$/;
  // Tablets often call themselves a computer. A finger as the main pointer gives them away.
  const onPhone = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent) || window.matchMedia("(pointer: coarse)").matches;

  function show() {
    const { origin, pathname, hash } = window.location;
    const complete = completeCode.test(hash);
    const state = !complete ? "incomplete" : onPhone ? "phone" : "computer";
    for (const part of document.querySelectorAll("[data-link-state]")) part.hidden = part.dataset.linkState !== state;
    if (complete) {
      const server = origin + pathname.replace(/\/link$/, "");
      document.getElementById("open-app").href = `clipcascade://link?u=${encodeURIComponent(server)}${hash}`;
    }
  }

  // Another code opened in the same tab changes only the part after the #, without loading the page again.
  window.addEventListener("hashchange", show);
  show();
})();
