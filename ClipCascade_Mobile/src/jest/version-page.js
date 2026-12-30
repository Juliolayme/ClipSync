// The page that says which version is the newest one, for Jest: what
// UpdateChecker.js uses of XMLHttpRequest, as React Native does it on Android.
// Tests set `answer`, or leave it null for a phone without a network.
const ADDRESS = 'https://raw.githubusercontent.com/Juliolayme/ClipSync/main/version.json';

const page = {ADDRESS, answer: null, asked: [], aborted: 0, parts: 0};

class Request {
  readyState = 0;
  status = 0;
  headers = [];
  open(method, url) { this.question = {method, url}; }
  setRequestHeader(...header) { this.headers.push(header); }
  getResponseHeader(name) { return this.readyState < 2 ? null : (page.answer?.headers ?? {})[name] ?? null; }
  abort() {
    if (this.over) return;
    this.over = true;
    page.aborted += 1;
  }
  async send(body) {
    page.asked.push({...this.question, body, headers: this.headers, cookies: this.withCredentials !== false});
    const {status = 200, url = ADDRESS, body: text = '', parts = [text], wait} = page.answer ?? {status: 0};
    await wait;
    await Promise.resolve();
    if (this.over) return;
    if (!page.answer) {
      this.over = true;
      this.onerror?.();
      return;
    }
    // In React Native's order: the address is not known yet at the first event.
    Object.assign(this, {readyState: 2, status, responseText: ''});
    this.onreadystatechange?.();
    this.responseURL = url;
    for (const part of parts) {
      await Promise.resolve();
      if (this.over) return;
      page.parts += 1;
      this.responseText += part;
      this.readyState = 3;
      this.onreadystatechange?.();
      this.onprogress?.({loaded: -1, total: -1}); // It counts nothing on Android.
    }
    if (this.over) return;
    this.over = true;
    this.readyState = 4;
    this.onreadystatechange?.();
    this.onload?.();
  }
}

module.exports = Object.assign(page, {
  Request,
  reset() { Object.assign(page, {answer: null, asked: [], aborted: 0, parts: 0}); },
  says(version, more = {}) { page.answer = {body: JSON.stringify({android: version, ...more})}; },
});
