// Why a sign-in failed, in terms a person can act on. Pure and CommonJS so the
// plain `node --test` suite can load it.
//
// What the server really sends (SecurityConfiguration.java, login.html):
// - a wrong name or password redirects to /login?error, which answers 200 with
//   the text "Bad credentials";
// - while a name is blocked after many wrong tries (BruteForceProtectionService),
//   the same page also carries data-lock-minutes, even for the right password
//   and for names that do not exist: 'locked';
// - older servers do not say so. For them the app counts refusals itself and
//   explains the lock after a few of them: 'maybeLocked';
// - only a reverse proxy in front of the server can answer 429.
const REFUSALS_BEFORE_LOCK_HINT = 5;

// `probe` is ServerTls.probe(): the native reason a connection failed.
const PROBE_REASONS = new Set([
  'unknownHost', 'refused', 'timeout', 'offline',
  'tlsUntrusted', 'tlsHostname', 'tlsExpired', 'tlsNotSupported', 'tlsOther',
]);

function loginFailureReason({reason, status, probe, refusals = 0}) {
  switch (reason) {
    case 'credentials':
      return refusals >= REFUSALS_BEFORE_LOCK_HINT ? 'maybeLocked' : 'credentials';
    case 'network':
      return PROBE_REASONS.has(probe) ? probe : 'unreachable';
    case 'page':
    case 'submit':
      if (status === 429) return 'tooMany';
      if (status >= 500) return 'serverError';
      if (reason === 'submit' && status === 403) return 'rejected';
      return 'notClipCascade';
    case 'address':
    case 'missing':
    case 'locked':
    case 'notClipCascade':
    case 'unverified':
    case 'encryptionKey':
    case 'limit':
    case 'signedOut':
    // An account with its own key, docs/v1/KEYS.md
    case 'askedTooOften':
    case 'wait':
    case 'accountChanged':
      return reason;
    default:
      return 'unknown';
  }
}

// Asking again cannot fix a refusal, and every refusal counts towards the
// server's lock. Only a connection that failed on the way is worth repeating.
const isWorthRetrying = ({reason}) => reason === 'network';

module.exports = {REFUSALS_BEFORE_LOCK_HINT, loginFailureReason, isWorthRetrying};
