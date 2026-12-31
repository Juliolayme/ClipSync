/*
 * Calls to this server. Adds the CSRF token and notices when the session has ended: the page is
 * told once, through whenSessionEnds, and the call never settles. So no caller can blame the
 * connection while the sign-in page is on its way. A call with throwWhenEnded gets an ApiError.
 */
(function () {
  "use strict";
  let csrf = null;
  let sessionEnded = null;

  class ApiError extends Error {
    constructor(status, text, sessionEnded = false) {
      super(`HTTP ${status}`);
      this.status = status;
      this.text = text || "";
      this.sessionEnded = sessionEnded;
      this.reason = null; // The server's own word for it, see docs/v1/KEYS.md, section 4.
      try {
        Object.assign(this, (({ reason = null, minutes }) => ({ reason, minutes }))(JSON.parse(this.text)));
      } catch {
        // An answer in words.
      }
    }
  }

  async function request(url, { throwWhenEnded = false, ...options } = {}) {
    try {
      return await call(url, options);
    } catch (error) {
      if (error.sessionEnded !== true || throwWhenEnded || !sessionEnded) throw error;
      sessionEnded();
      return new Promise(() => {});
    }
  }

  async function call(url, { method = "GET", json, parse, timeout = 15000 }) {
    const headers = {};
    if (json !== undefined) headers["Content-Type"] = "application/json";
    if (method !== "GET") {
      if (!csrf) csrf = await call("/csrf-token", { parse: true });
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
      if (!parse) return response;
      try {
        return await response.json();
      } catch (error) {
        // A sign-in page of something in front of this server, answered with HTTP 200.
        if (error instanceof SyntaxError) throw new ApiError(401, "", true);
        throw error;
      }
    } finally {
      clearTimeout(timer);
    }
  }

  const getJson = (url, options) => request(url, { ...options, parse: true });
  async function getPage(url, params) {
    return getJson(`${url}?${new URLSearchParams(params)}`);
  }
  const send = (method, url, json, options) => request(url, { ...options, method, json });

  window.ClipCascadeApi = { request, getJson, getPage, send, ApiError, whenSessionEnds(handler) { sessionEnded = handler; } };
})();
