/* Calls to this server. Adds the CSRF token and notices when the session has ended. */
(function () {
  "use strict";
  let csrf = null;

  class ApiError extends Error {
    constructor(status, text, sessionEnded = false) {
      super(`HTTP ${status}`);
      this.status = status;
      this.text = text || "";
      this.sessionEnded = sessionEnded;
    }
  }

  async function request(url, { method = "GET", json, timeout = 15000 } = {}) {
    const headers = {};
    if (json !== undefined) headers["Content-Type"] = "application/json";
    if (method !== "GET") {
      if (!csrf) csrf = await getJson("/csrf-token");
      headers[csrf.headerName || "X-CSRF-TOKEN"] = csrf.token;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    try {
      const response = await fetch(url, {
        method, headers, cache: "no-store", credentials: "same-origin", signal: controller.signal,
        body: json === undefined ? undefined : JSON.stringify(json),
      });
      // An ended session is answered with a redirect to the sign-in page, which arrives as HTTP 200.
      if (response.redirected && new URL(response.url).pathname === "/login") {
        throw new ApiError(401, "", true);
      }
      if (!response.ok) throw new ApiError(response.status, await response.text(), response.status === 401);
      return response;
    } finally {
      clearTimeout(timer);
    }
  }

  async function getJson(url, options) {
    const response = await request(url, options);
    return response.json();
  }
  async function getPage(url, params) {
    return getJson(`${url}?${new URLSearchParams(params)}`);
  }
  const send = (method, url, json) => request(url, { method, json: json === undefined ? undefined : json });

  window.ClipCascadeApi = { request, getJson, getPage, send, ApiError };
})();
