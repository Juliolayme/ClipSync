// Signing in to an account of either kind, a new password in place of a key
// that came back from a backup, and moving an account to a key of its own:
// docs/v1/KEYS.md, sections 6 to 8. CommonJS so the plain `node --test` suite
// can load it. The caller gives everything that belongs to the phone:
//   native      AndroidAccountKeyModule.kt. M and the key stay there; here they only have a name, `id`.
//   questions   what only a person can decide, see App.js
const {Buffer} = require('buffer');
const {AccountError} = require('./AccountServer');

const HALF_A_PAIR = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?:^|[^\uD800-\uDBFF])[\uDC00-\uDFFF]/;
const TIMES = 5; // for beginning again, when the account changes meanwhile

const base64 = text => Buffer.from(text, 'utf8').toString('base64');

// What was worked out from the passwords of one sign-in or one move. It takes
// long, so it is kept for another try, and forgotten when it is over.
class Secrets {
  constructor(native, onLong = () => {}) {
    this.native = native;
    this.onLong = onLong;
    this.kept = new Map();
  }

  // Without settings it is a new password, which gets its own.
  async of(password, settings = null) {
    const name = JSON.stringify([password, settings?.salt ?? null, settings?.rounds ?? null]);
    if (!this.kept.has(name)) {
      const timer = setTimeout(() => this.onLong(true), 1000);
      try {
        const made = JSON.parse(await this.native.stretch(base64(password), settings?.salt ?? null, settings?.rounds ?? 0));
        this.kept.set(name, made);
        // The server gives these settings back later, for the same M.
        this.kept.set(JSON.stringify([password, made.salt, made.rounds]), made);
      } finally {
        clearTimeout(timer);
        this.onLong(false);
      }
    }
    return this.kept.get(name);
  }

  forget() {
    for (const {id} of this.kept.values()) this.native.forget(id);
    this.kept.clear();
  }
}

// Why these fields cannot be used, as {field, error}, or null. `error` is a
// text of Strings.js below 'newKey.error.'. Without `current` it was typed before.
async function checkFields({current, next, repeated}, native, old = current) {
  if (current === '') return {field: 'current', error: 'missing'};
  const refused = HALF_A_PAIR.test(next) ? 'characters' : JSON.parse(await native.check(base64(next))).refused;
  if (refused) return {field: 'next', error: refused};
  if (next === old || next.normalize('NFC') === String(old).normalize('NFC')) return {field: 'next', error: 'same'};
  if (next !== repeated) return {field: 'repeated', error: 'different'};
  return null;
}
const isEasyToMistype = async (password, native) =>
  password !== '' && !HALF_A_PAIR.test(password) && JSON.parse(await native.check(base64(password))).warned;

const failed = error => {
  if (!(error instanceof AccountError)) throw error;
  return {failure: {reason: error.reason === 'session' ? 'unverified' : error.reason, status: error.status, minutes: error.minutes}};
};
const isAgain = error => error instanceof AccountError && ['wrongPassword', 'notMoved'].includes(error.reason);

const isReadableByOthers = address => /^http:\/\/(?!localhost(?:[:/]|$)|127(?:\.\d+){3}(?:[:/]|$)|\[::1\])/i.test(address);

// After an answer that is not clear: 'done' when the server has the settings
// that were sent, 'other', 'older' for an account that has not moved, 'unknown'.
async function whatHappened(server, username, salt) {
  try {
    const now = await server.parameters(username);
    if (now.v === 1) return 'older';
    return now.v !== 2 ? 'unknown' : now.salt === salt ? 'done' : 'other';
  } catch {
    return 'unknown';
  }
}

// The account's key after the server has let this phone in with `secret`.
// {keyId, id}, {again: true, password}, {cancelled: true}, or it throws.
async function openKey({server, username, password, secret, note, native, questions}) {
  for (let times = 0; times < TIMES; times++) {
    try {
      const box = await server.open(secret.proof);
      let replaces = null;
      if (box.keyId !== null) {
        if (note?.replaced.includes(box.keyId)) {
          const next = await questions.newPassword(password, new Replacement({server, username, secret}));
          return next === null ? {cancelled: true} : {again: true, password: next};
        }
        if (await native.openBox(secret.id, box.keyId, box.wrapped)) return {keyId: box.keyId, id: secret.id};
        if (!(await questions.newKey())) return {cancelled: true};
        replaces = box.keyId;
      }
      const made = JSON.parse(await native.makeKey(secret.id));
      await server.putKey(secret.proof, replaces, made);
      return {keyId: made.keyId, id: secret.id};
    } catch (error) {
      if (isAgain(error)) return {again: true, password};
      // Another device was first, so its key is there now.
      if (error.reason !== 'replaced') throw error;
    }
  }
  throw new AccountError('page');
}

// Signs in at one address, from the first question to the account's key.
//   signIn(form)   the sign-in itself, with what goes into the form as password: {ok} or why not
//   fastForm(password)   what an account that has not moved sends
//   hasMoved       this phone has just moved the account, so nothing is sent in the older way whatever the server says
//   note           what this phone remembers of this name, see AccountNotes.js
//   answers        what the person said already in this sign-in, for another try
// Answers with
//   {v: 1}               signed in as before
//   {v: 2, keyId, id}    signed in, and the key is there to be kept
//   {address}            nothing was sent; the server wants to be asked there
//   {cancelled: true} or {failure}, with `signedIn` when the server has let this phone in
async function signInToAccount({server, username, password, rememberedForm = '', hasMoved = false, note, answers, secrets, native, signIn, fastForm, questions}) {
  let signedIn = false;
  try {
    for (let times = 0; times < TIMES; times++) {
      const settings = await server.parameters(username);
      if (settings.address) return settings;
      if (settings.v === 1) {
        if (hasMoved) return {failure: {reason: 'network'}, signedIn};
        const question = note?.v === 2 ? 'older' : !note && isReadableByOthers(server.base) ? 'unprotected' : null;
        if (question && !answers[question]) {
          answers[question] = await questions[question]();
          if (!answers[question]) return {cancelled: true, signedIn};
        }
        const answer = await signIn(password ? fastForm(password) : rememberedForm);
        return answer.ok ? {v: 1} : {failure: answer, signedIn};
      }
      // What was remembered is of no use for an account that has moved.
      if (!password) return {failure: {reason: 'accountChanged'}, signedIn};
      const secret = await secrets.of(password, settings);
      const answer = await signIn(secret.proof);
      if (!answer.ok) return {failure: answer, signedIn};
      signedIn = true;
      const key = await openKey({server, username, password, secret, note, native, questions});
      if (key.cancelled) return {cancelled: true, signedIn};
      if (!key.again) return {v: 2, keyId: key.keyId, id: key.id};
      password = key.password;
    }
    return {failure: {reason: 'page'}, signedIn};
  } catch (error) {
    return {...failed(error), signedIn};
  }
}

// What the server says to a form with a new password. {done: true},
// {field, error}, {failure}, {unknown: true} or {other: true}.
const toForm = error => {
  switch (error.reason) {
    case 'wrongPassword': return {field: 'current', error: 'wrong'};
    case 'defaultPassword': return {field: 'next', error: 'common'};
    default: return failed(error);
  }
};
const isClear = error => ['wrongPassword', 'defaultPassword', 'wait', 'badSettings', 'reloadPage'].includes(error.reason);

// The form for a new password during a sign-in, because the key came back from a backup.
class Replacement {
  constructor(values) {
    Object.assign(this, values, {sent: null});
  }

  async submit(next, secrets) {
    try {
      const made = await secrets.of(next);
      if (this.sent !== made.salt || !(await this.isDone(made))) {
        this.sent = made.salt;
        try {
          await this.server.changePassword(this.secret.proof, made);
        } catch (error) {
          if (!(error instanceof AccountError) || isClear(error)) throw error;
          const now = await whatHappened(this.server, this.username, made.salt);
          if (now === 'unknown') return {unknown: true};
          if (now !== 'done') throw error;
        }
      }
      return {done: true};
    } catch (error) {
      if (!(error instanceof AccountError)) throw error;
      // Somebody has changed it meanwhile. The sign-in begins again and finds out.
      return isAgain(error) ? {done: true, otherPassword: true} : toForm(error);
    }
  }

  async isDone(made) {
    return (await whatHappened(this.server, this.username, made.salt)) === 'done';
  }
}

// Section 8. One of these for each time the form is opened: another try goes
// on with the same salt, key and M.
class Move {
  // finish(password): the sign-in with the new password, when the answer to the move was lost
  constructor({server, username, native, secrets, fastForm, finish}) {
    Object.assign(this, {server, username, native, secrets, fastForm, finish, made: null, unclear: false});
  }

  // {id, keyId} of the key to keep, or an answer for the form as above.
  async submit(current, next) {
    try {
      if (this.made?.password !== next) {
        if (this.unclear) { // What was sent before may have worked, with the password typed before.
          const now = await whatHappened(this.server, this.username, this.made.secret.salt);
          if (now === 'done' || now === 'other') return {other: true};
          if (now === 'unknown') return {unknown: true};
        }
        const secret = await this.secrets.of(next);
        this.made = {password: next, secret, key: JSON.parse(await this.native.makeKey(secret.id))};
        this.unclear = false;
      }
      const {secret, key} = this.made;
      if (this.unclear) {
        const answer = await this.settle(secret);
        if (answer) return answer;
      }
      try {
        await this.server.move(this.fastForm(current), secret, key);
        return {id: secret.id, keyId: key.keyId};
      } catch (error) {
        if (!(error instanceof AccountError) || isClear(error)) throw error;
        this.unclear = true;
        const answer = await this.settle(secret);
        if (answer) return answer;
        throw new AccountError('network');
      }
    } catch (error) {
      if (!(error instanceof AccountError)) throw error;
      return toForm(error);
    }
  }

  // null when the account has not moved, so that it can be tried once more.
  async settle(secret) {
    const now = await whatHappened(this.server, this.username, secret.salt);
    if (now === 'older') return null;
    if (now === 'unknown') return {unknown: true};
    if (now === 'other') return {other: true};
    const result = await this.finish(this.made.password);
    return result.v === 2 ? {id: result.id, keyId: result.keyId} : result.failure ? {failure: result.failure} : {other: true};
  }
}

module.exports = {Move, Secrets, checkFields, isEasyToMistype, isReadableByOthers, signInToAccount};
