// Signs in with a code from the computer (docs/v1/LINK.md), after the person
// has agreed to it. Everything it needs from the app comes in as an argument.
// Answers with {address, account}, where account.id is the name of the key for the module AccountKey when the
// account has its own (content v 2), or with {reason, address, mayBeSignedIn}:
// `reason` is what LinkScreen.js turns into a sentence, and mayBeSignedIn says
// that the server may have a session for this phone which nobody uses.
import {parseServerAddress} from './ServerAddress';

const PING_MS = 4000;
const HEAD_START_MS = 400; // for the main address, when another one is faster
const REQUEST_MS = 5000;
const EVERY_MS = 1000;
const CLAIM_TRIES = 4;
const APPROVED_MS = 60000; // how long the server waits after a yes on the computer
// What ServerTls.probe() finds and the sign-in screen can already explain.
const EXPLAINED = new Set(['offline', 'tlsUntrusted', 'tlsHostname', 'tlsExpired', 'tlsOther']);

class Ended extends Error {
  constructor(reason) {
    super(reason);
    this.reason = reason;
  }
}

const isAtHome = ({url}) => parseServerAddress(url.replace(/^https/, 'http'))?.plain === '';

export async function signInWithLink({
  code, name, signal, crypto, tls, certificate, fetchRequest = fetch, clearCookies, agreesToPlain, onNumber, forgetKey = () => {},
}) {
  let address = '';
  let mayBeSignedIn = false;
  let ticket = ''; // from the moment on that the server may have this phone waiting
  const unreachable = () => (code.addresses.some(isAtHome) ? 'unreachableAtHome' : 'unreachable');
  const stopIfCancelled = () => { if (signal.aborted) throw new Ended('cancelled'); };

  const sleep = ms => new Promise(resolve => {
    const done = () => {
      clearTimeout(timer);
      signal.removeEventListener('abort', done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal.addEventListener('abort', done);
  });

  // [status, text], or null when no answer came.
  const request = async (url, init, limit = REQUEST_MS, stop = signal) => {
    const controller = new AbortController();
    const abort = () => controller.abort();
    stop.addEventListener('abort', abort);
    if (stop.aborted) abort();
    const timer = setTimeout(abort, limit);
    try {
      const response = await fetchRequest(url, {...init, signal: controller.signal});
      return [response.status, await response.text()];
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
      stop.removeEventListener('abort', abort);
    }
  };

  const send = (step, body, credentials, stop) => request(`${address}/device-links/${code.id}/${step}`, {
    method: 'POST',
    credentials,
    headers: {'Content-Type': 'application/json', 'X-ClipCascade-Link': '1'},
    body: JSON.stringify(body),
  }, REQUEST_MS, stop);

  const tell = async (step, body) => {
    const answer = await send(step, body, 'include', signal);
    stopIfCancelled();
    return answer;
  };

  const askAboutPlain = async server => {
    if (server.plain === server.url && !(await agreesToPlain(server.url))) throw new Ended('cancelled');
    stopIfCancelled();
  };

  // The first address that answers like a ClipCascade server.
  const findServer = async () => {
    const [main] = code.addresses;
    const search = new AbortController();
    const stopSearch = () => search.abort();
    signal.addEventListener('abort', stopSearch);
    let strange = false;
    const ping = async server => {
      const answer = await request(`${server.url}/ping`, {method: 'GET', headers: {'Cache-Control': 'no-cache'}}, PING_MS, search.signal);
      if (answer && /^\s*"?pong"?\s*$/.test(answer[1])) return server;
      strange = strange || answer !== null;
      throw new Ended('silent');
    };
    try {
      const first = ping(main);
      const found = await Promise.any([
        first,
        ...code.addresses.slice(1).map(async server => {
          const other = await ping(server);
          return Promise.race([first.catch(() => other), sleep(HEAD_START_MS).then(() => other)]);
        }),
      ]).catch(() => null);
      stopIfCancelled();
      if (found) return found;
    } finally {
      stopSearch();
      signal.removeEventListener('abort', stopSearch);
    }
    if (strange) throw new Ended('notClipCascade');
    const probe = await tls.probe(main.url);
    stopIfCancelled();
    if (EXPLAINED.has(probe)) throw new Ended(probe);
    throw new Ended(unreachable());
  };

  const claim = async keys => {
    let ill = false;
    for (let attempt = 1; attempt <= CLAIM_TRIES; attempt++) {
      // The same ticket again gets the same answer, so a lost one can be asked for again.
      const answer = await tell('claim', {claimKey: keys.claimKey, ticket: keys.ticket, name, kind: 'android', publicKey: keys.publicKey});
      ill = answer !== null && answer[0] >= 500;
      if (answer && !ill) {
        const [status, text] = answer;
        if (status === 429) throw new Ended('tooMany');
        if (status === 409) throw new Ended('taken');
        if (status === 410) throw new Ended('expired');
        if (status === 403) throw new Ended('unreadable');
        const claimed = status === 200 && readObject(text);
        if (!claimed || !/^\d{4}$/.test(claimed.number)) throw new Ended('notClipCascade');
        const seconds = claimed.expiresInSeconds;
        return {number: claimed.number, waitMs: (seconds > 0 && seconds <= 600 ? seconds : 60) * 1000};
      }
      await sleep(EVERY_MS);
      stopIfCancelled();
    }
    throw new Ended(ill ? 'serverError' : unreachable());
  };

  const waitForYes = async (ticket, waitMs) => {
    const started = Date.now();
    let lost = false;
    for (;;) {
      await sleep(EVERY_MS);
      stopIfCancelled();
      mayBeSignedIn = true; // until an answer says otherwise
      const answer = await tell('finish', {ticket});
      const waited = Date.now() - started;
      if (answer) {
        const [status, text] = answer;
        if (status === 200) {
          const approved = readObject(text);
          if (!approved) throw new Ended('unreadable');
          return approved;
        }
        // The server says yes only once. Without that answer nobody knows
        // whether somebody pressed no, and its session may be here already.
        mayBeSignedIn = lost && status === 410;
        if (status === 410) throw new Ended(waited >= waitMs ? 'expired' : lost ? 'interrupted' : 'refused');
        if (status !== 202 && status !== 429 && status < 500) throw new Ended('notClipCascade');
      }
      // Another web server in front of this one answers in its place while it is away.
      lost = answer === null || answer[0] >= 500;
      if (waited >= waitMs + APPROVED_MS) throw new Ended(lost ? 'interrupted' : 'expired');
    }
  };

  try {
    const [main] = code.addresses;
    await askAboutPlain(main);
    // Nothing of an earlier sign-in goes to this server.
    await clearCookies();
    await tls.configure(main.url, certificate);
    const server = await findServer();
    if (server !== main) await askAboutPlain(server);
    await tls.configure(server.url, certificate);
    address = server.url;
    const keys = JSON.parse(await crypto.start(code.secret));
    ticket = keys.ticket;
    const claimed = await claim(keys);
    onNumber(claimed.number);
    const approved = await waitForYes(keys.ticket, claimed.waitMs);
    let account;
    try {
      account = JSON.parse(approved.publicKey === undefined ? await crypto.openBox(code.secret, approved.box)
        : await crypto.openAccountBox(code.secret, keys.ticket, approved.publicKey, approved.box));
    } catch {
      throw new Ended('unreadable');
    }
    if (account.username !== approved.username) {
      if (account.id) forgetKey(account.id);
      throw new Ended('unreadable');
    }
    stopIfCancelled();
    return {address, account};
  } catch (error) {
    const reason = signal.aborted ? 'cancelled' : error instanceof Ended ? error.reason : 'unknown';
    // The computer still asks whether to let this phone in. Nobody has to wait for the answer: an
    // older server does not know this, and then the question on the computer runs out by itself.
    if (signal.aborted && ticket) send('leave', {ticket}, 'omit', new AbortController().signal);
    return {address, reason, mayBeSignedIn};
  }
}

const readObject = text => {
  try {
    const value = JSON.parse(text);
    return value && typeof value === 'object' ? value : null;
  } catch {
    return null;
  }
};
