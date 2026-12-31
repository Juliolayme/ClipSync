// The server's part of docs/v1/KEYS.md, section 4, as an app asks for it.
// CommonJS so the plain `node --test` suite can load it.
//
// `request` is AndroidAccountKeyModule.kt's: it follows no redirect, because it
// matters here where an answer came from.
const PATIENCE_MS = 30000;

// `reason` is a word of the server, or
//   network        no answer came
//   page           something answered that is no answer to this question, `status`
//   session        the sign-in has ended
//   askedTooOften  for the public question
class AccountError extends Error {
  constructor(reason, {status, minutes} = {}) {
    super(reason);
    Object.assign(this, {reason, status, minutes});
  }
}

const isRedirect = status => [301, 302, 303, 307, 308].includes(status);

const parse = text => {
  try {
    const value = JSON.parse(text);
    return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
  } catch {
    return null;
  }
};

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
// Whether this is exactly so many bytes in base64url, written in the one right way.
function isBytes(value, length) {
  if (typeof value !== 'string' || !/^[A-Za-z0-9_-]+$/.test(value) || value.length !== Math.ceil(length * 4 / 3)) return false;
  const left = value.length * 6 - length * 8;
  return LETTERS.indexOf(value[value.length - 1]) % (1 << left) === 0;
}
const isKeyId = value => isBytes(value, 8);
const areSettings = ({salt, rounds}) => isBytes(salt, 16) && Number.isInteger(rounds) && rounds >= 1000000 && rounds <= 2000000;

// {scheme, host, port, path} of an address, null for something else.
function place(url) {
  const match = /^(https?):\/\/(\[[^\]]*\]|[^/:?#@]+)(?::(\d+))?(\/[^?#;]*)?(?:[?#;].*)?$/i.exec(url);
  if (!match) return null;
  const [, scheme, host, port, path = '/'] = match;
  const secure = scheme.toLowerCase() === 'https';
  return {secure, host: host.toLowerCase(), port: port ? Number(port) : secure ? 443 : 80, path};
}

// Where the server's sign-in form leads: does this page have it?
const isSignInPage = html => /<input\b[^>]*\bname\s*=\s*["']?_csrf\b/i.test(html);

class AccountServer {
  constructor(base, request) {
    this.base = base.replace(/\/+$/, '');
    this.request = request;
  }

  async ask(method, path, headers = {}, body = null) {
    try {
      return await this.request(method, this.base + path, {'Cache-Control': 'no-cache', ...headers}, body, PATIENCE_MS);
    } catch {
      throw new AccountError('network');
    }
  }

  // 'form' for this server's own sign-in page, an address when the same one is wanted with https://, else null.
  leadsTo({status, location}, asked) {
    if (!isRedirect(status) || !location) return null;
    const here = place(this.base);
    const target = place(location.startsWith('/') && !location.startsWith('//') ? this.base.replace(/^(https?:\/\/[^/]+).*$/i, '$1') + location : location);
    if (!here || !target || target.host !== here.host) return null;
    const root = here.path === '/' ? '' : here.path;
    // A server can be wrong about the https:// or the port in front of it. Before a password is sent only https:// may
    // be missing. Nothing is ever asked at the address that it says.
    if (!asked || (here.secure && !target.secure) || (target.secure === here.secure && target.port === here.port)) return target.path === `${root}/login` ? 'form' : null;
    const samePort = target.port === here.port || (target.port === 443 && here.port === 80);
    if (here.secure || !target.secure || !samePort || target.path !== root + asked) return null;
    return `https://${here.host}${target.port === 443 ? '' : `:${target.port}`}${root}`;
  }

  // {v: 1}, {v: 2, salt, rounds}, or {address} when the server is to be asked there.
  async parameters(username) {
    const answer = await this.ask('GET', `/sign-in-parameters?username=${encodeURIComponent(username)}`);
    if (answer.status === 200) {
      const said = parse(answer.body);
      if (said?.v === 1) return {v: 1};
      if (said?.v === 2 && areSettings(said)) return {v: 2, salt: said.salt, rounds: said.rounds};
    }
    if (answer.status === 429) throw new AccountError('askedTooOften');
    const target = this.leadsTo(answer, '/sign-in-parameters');
    if (target === 'form') {
      const page = await this.ask('GET', '/login');
      // An older server, which sends everybody there.
      if (page.status === 200 && isSignInPage(page.body)) return {v: 1};
    } else if (target) {
      return {address: target};
    }
    throw new AccountError('page', {status: answer.status});
  }

  // {v, keyId}, or 'older', 'signedOut' or 'unknown'.
  async protection() {
    let answer;
    try {
      answer = await this.ask('GET', '/account-protection');
      if (answer.status === 200) {
        const said = parse(answer.body);
        return [1, 2].includes(said?.v) && (said.keyId == null || isKeyId(said.keyId)) ? {v: said.v, keyId: said.keyId ?? null} : 'unknown';
      }
      if (answer.status === 404) return 'older';
      if (this.leadsTo(answer) !== 'form') return 'unknown';
      const mode = await this.ask('GET', '/server-mode');
      if (mode.status === 200 && parse(mode.body)?.mode) return 'older';
      return this.leadsTo(mode) === 'form' ? 'signedOut' : 'unknown';
    } catch {
      return 'unknown';
    }
  }

  isOver(answer) {
    return answer.status === 401 || answer.status === 403 || this.leadsTo(answer) === 'form';
  }

  async token() {
    const answer = await this.ask('GET', '/csrf-token');
    if (this.isOver(answer)) throw new AccountError('session');
    const token = answer.status === 200 && parse(answer.body)?.token;
    if (typeof token !== 'string' || !token) throw new AccountError('page', {status: answer.status});
    return token;
  }

  // What the server answered, or an AccountError with its reason.
  async tell(method, path, body) {
    for (let attempt = 1; ; attempt++) {
      const answer = await this.ask(method, path, {'X-CSRF-TOKEN': await this.token()}, JSON.stringify(body));
      if (answer.status >= 200 && answer.status < 300) return answer.status === 204 ? {} : parse(answer.body) ?? {};
      const said = answer.status >= 400 && answer.status < 500 && parse(answer.body);
      if (said && typeof said.reason === 'string') {
        throw new AccountError(said.reason, {status: answer.status, minutes: Number.isInteger(said.minutes) ? said.minutes : 1});
      }
      // Without a reason this says nothing about the password.
      if (!this.isOver(answer)) throw new AccountError('page', {status: answer.status});
      if (attempt === 2) throw new AccountError('session');
    }
  }

  async open(proof) {
    const {keyId, wrapped} = await this.tell('POST', '/account-key/open', {proof});
    if (keyId === null) return {keyId: null};
    if (!isKeyId(keyId) || typeof wrapped !== 'string') throw new AccountError('page', {status: 200});
    return {keyId, wrapped};
  }

  putKey(proof, replaces, {keyId, wrapped}) {
    return this.tell('POST', '/account-key', {proof, replaces, keyId, wrapped});
  }

  move(currentPassword, {salt, rounds, proof}, {keyId, wrapped}) {
    return this.tell('POST', '/account-key/move', {currentPassword, salt, rounds, proof, keyId, wrapped});
  }

  changePassword(currentProof, {salt, rounds, proof}) {
    return this.tell('PUT', '/update-password', {currentPassword: currentProof, salt, rounds, newPassword: proof});
  }
}

// What an answer of protection() means for the login that this phone has:
// 'go', 'changed' (T9), 'olderServer' (T15), 'signedOut' or 'unknown'.
function verdict(keyId, answer) {
  if (typeof answer === 'string') return answer === 'older' ? (keyId ? 'olderServer' : 'go') : answer;
  if (answer.v === 1) return keyId ? 'changed' : 'go';
  return keyId && answer.keyId === keyId ? 'go' : 'changed';
}

module.exports = {AccountError, AccountServer, areSettings, isKeyId, verdict};
