// What goes into the file for reporting a fault, docs/v1/GROUP5.md, section 4. Everything in it is
// built from lists in this file: a name, a number or a word that is not on one of them cannot get
// in, whatever it is. So nothing that was copied, no name of a file, account or device, no address,
// no key, also when one of them stands where nobody expected it.
// Pure and CommonJS so the plain `node --test` suite can load it.
const {syncState} = require('./SyncStatus');

/* The switches */

const SWITCHES = {
  send_clipboard: 'true', receive_clipboard: 'true', enable_image_sharing: 'true', enable_file_sharing: 'true',
  receive_files: 'true', history_enabled: 'true', sync_pins: 'true', cipher_enabled: 'true', save_password: 'false',
  relaunch_on_boot: 'false', enable_periodic_checks: 'true', enable_websocket_status_notification: 'false',
  download_notifications: 'true', update_notifications: 'true',
};
const SENSITIVE = ['hide', 'skip', 'normal'];
const PERMISSIONS = ['notifications', 'battery', 'overlay', 'readLogs', 'camera', 'storage'];
const MODES = ['P2S', 'P2P'];

const oneOf = (list, value, other = '?') => (list.includes(value) ? value : other);
const number = value => (Number.isInteger(value) && value >= 0 && value < 1000 ? String(value) : '?');
// Digits and dots, as in 3.14.0 or 8.1.0.
const dotted = value => (/^\d{1,3}(\.\d{1,3}){0,2}$/.test(value) ? value : '?');

// Who made the phone, since some of them stop apps in the background. Not the model: that is what other
// devices call this phone unless it has a name of its own.
const MAKERS = ['asus', 'fairphone', 'google', 'honor', 'huawei', 'infinix', 'itel', 'lenovo', 'lge', 'meizu', 'motorola',
  'nokia', 'nothing', 'oneplus', 'oppo', 'realme', 'samsung', 'sharp', 'sony', 'tcl', 'tecno', 'vivo', 'vsmart', 'xiaomi', 'zte'];

/* The server: never where it is, only what kind of address it has */

function describeServer(url) {
  const match = /^(https?):\/\/(?:[^/@]*@)?(\[[^\]]*\]|[^:/?#]*)(?::(\d+))?/i.exec(url ?? '');
  if (!match) return ['?', '?', '?'];
  const host = match[2].toLowerCase();
  const isHome = /^(localhost$|127\.|10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.|\[(::1|f[cde]))/.test(host)
    || /\.(local|lan|home\.arpa)$/.test(host) || !/[.:]/.test(host);
  return [match[1].toLowerCase(), isHome ? 'home' : 'internet', !match[3] || ['80', '443', '8080'].includes(match[3]) ? 'usual' : 'another'];
}

const MB = 1024 * 1024;
const ROOM = [[100 * MB, '< 100 MB'], [1024 * MB, '100 MB - 1 GB'], [10 * 1024 * MB, '1 - 10 GB']];
const room = bytes => (!(bytes >= 0) ? '?' : ROOM.find(([limit]) => bytes < limit)?.[1] ?? '> 10 GB');

/* The log: only messages that the app itself is known to write, and of these only the fixed words */

// #: a number. What follows such a beginning is left out, except for the kind of an error.
const MESSAGES = [
  // JavaScript
  'Could not add an item to the copy history', 'Could not shorten the copy history', 'Could not tidy up the copy history',
  'Could not finish deleting from the copy history', 'Could not keep the text of a picture', 'Could not forget the text of a picture', 'A pinned item could not be read', 'A pinned item was damaged on its way',
  'Pinned items could not be compared', 'Could not count what came during the pause', 'Could not end the pause',
  'Could not change the notification', 'Could not check foreground service flags', 'Could not show download notification',
  'Could not read initial download notification', 'Could not show a file notification', 'Could not show a notification about sharing',
  'Could not show a notice about a link', 'Failed to display skipped-files notification:', 'Could not start',
  'Could not tell about a new version:', 'Sharing was stopped:', 'Error in Headless JS Task:', 'P2P operation failed for peer',
  'P2P: data channel did not open within 90s; scheduling recovery', '# direct connections have no name and get nothing',
  'A packet was left out', 'Skipped # unsafe file', 'Possible Unhandled Promise Rejection',
  'Running "ClipCascade"', '[xmldom warning]', 'The app is running using the Legacy Architecture',
  // Kotlin
  'Not saved:', 'Another network', 'No network', 'The camera did not close cleanly:', 'The camera cannot be used:',
  'JavaScript is not ready for a language change', 'Error setting values', 'Error setting value for key', 'Signed out',
  'No connection for files yet', 'Share buffered until JavaScript initializes', 'The network cannot be watched', 'Connected',
  'The link waits until the screen has started', 'No connection', 'A message was left out', 'The links cannot be opened',
  'Not allowed to start after', 'Error connecting to database', 'A key from a password took # ms', 'Error disconnecting from database',
  'Database is not connected.', 'Could not delete cipher temporary file', 'Could not start', 'Failed to read clipboard',
  'Error scheduling job', 'Error retrieving value for key', 'Error running worker', 'Cipher cache cleanup failed',
  'Android gives no tile', 'asked for the tile again', 'Glass blurs what is behind it', 'Glass is a plain pane', 'The blur did not work',
].map(text => new RegExp(`^'?(${text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replaceAll('#', '\\d{1,5}')})`))
  .sort((a, b) => b.source.length - a.source.length);

const TAGS = ['ReactNativeJS', 'ClipCascade', 'FileSharing', 'Share', 'BootReceiver', 'ScheduleService', 'AsyncStorageBridge',
  'AccountKey', 'ClipboardPreparation', 'ClipLook', 'ClipTile'];
const ERRORS = ['Error', 'TypeError', 'RangeError', 'ReferenceError', 'SyntaxError', 'AbortError', 'InvariantViolation',
  'IOException', 'EOFException', 'FileNotFoundException', 'SocketException', 'SocketTimeoutException', 'ConnectException',
  'UnknownHostException', 'SSLException', 'SSLHandshakeException', 'SSLPeerUnverifiedException', 'CertificateException',
  'ProtocolException', 'SecurityException', 'IllegalStateException', 'IllegalArgumentException', 'NullPointerException',
  'IndexOutOfBoundsException', 'UnsupportedOperationException', 'RuntimeException', 'DeadObjectException', 'RemoteException',
  'TransactionTooLargeException', 'OutOfMemoryError', 'ForegroundServiceStartNotAllowedException', 'SQLiteException',
  'SQLiteFullException', 'JSONException', 'GeneralSecurityException', 'AEADBadTagException', 'KeyPermanentlyInvalidatedException',
  'CameraAccessException', 'InterruptedException', 'CancellationException', 'TimeoutException', 'ActivityNotFoundException'];
const LINE = /^(\d\d-\d\d \d\d:\d\d:\d\d)\.\d+ +\d+ +\d+ ([VDIWEF]) ([\w ]+?) *: (.*)$/;
const FRAME = /^\s*at ((?:com\.clipcascade|com\.facebook\.react|android|androidx|java|javax|kotlin|okhttp3)\.[\w$.<>]{1,120}\([\w$]{1,40}\.(?:kt|java):\d{1,5}\))$/;
const MAX_LINES = 200;

const errorsIn = text => [...new Set(text.match(/[A-Za-z]+/g) ?? [])].filter(word => ERRORS.includes(word));

function cleanLine(line) {
  const [, time, level, tag, message] = LINE.exec(line) ?? [];
  if (!TAGS.includes(tag)) return null;
  const start = `${time} ${level} ${tag}: `;
  const frame = FRAME.exec(message);
  if (frame) return `${start}  at ${frame[1]}`;
  const known = MESSAGES.map(pattern => pattern.exec(message)).find(Boolean)?.[1];
  const errors = errorsIn(known ? message.slice(known.length) : message);
  if (!known && !errors.length) return `${start}[...]`;
  return start + [known ?? '[...]', errors.length && `(${errors.join(', ')})`].filter(Boolean).join(' ');
}

// One line for the same thing many times in a row.
function cleanLog(lines) {
  const result = [];
  let same = 0;
  const end = () => { if (same > 1) result.push(`  x ${Math.min(same, 9999)}`); };
  let before = null;
  for (const line of lines) {
    const clean = cleanLine(line);
    if (clean === null) continue;
    const words = clean.slice(15);
    if (words === before) {
      same += 1;
      continue;
    }
    end();
    result.push(clean);
    before = words;
    same = 1;
  }
  end();
  return result.slice(-MAX_LINES);
}

/* The last kinds of error */

// Why a sign-in failed, as the screen says it (login.error in Strings.js), and what else can end one with a
// code from the computer (link.error). A form that was not filled in is no fault.
const SIGN_IN = ['address', 'credentials', 'maybeLocked', 'locked', 'tooMany', 'offline', 'unknownHost', 'refused', 'timeout', 'unreachable',
  'tlsUntrusted', 'tlsHostname', 'tlsExpired', 'tlsNotSupported', 'tlsOther', 'notSecure', 'signedOut', 'signInLost', 'notClipCascade',
  'serverError', 'rejected', 'unverified', 'encryptionKey', 'limit', 'stranger', 'unknown', 'accountChanged', 'movedElsewhere', 'wait', 'askedTooOften'];
const CODE = ['incomplete', 'taken', 'expired', 'interrupted', 'unreadable', 'olderCode', 'replacedKey', 'unreachableAtHome'];

// As in SyncStatus.js. 'loading…' is none.
const FAULTS = [...SIGN_IN.map(reason => `signIn.${reason}`), ...[...SIGN_IN, ...CODE].map(reason => `code.${reason}`),
  'accountChanged', 'olderServer', 'encryption', 'tooLargeToSend', 'tooLargeToReceive', 'tooLargeForAndroid',
  'receiveFailed', 'sendFailed', 'signInExpired', 'busy', 'stranger', 'cannotReach', 'unknown'];
const MAX_FAULTS = 10;

// The list with one more. The same one again within an hour is counted instead.
function addFault(faults, kind, now) {
  if (!FAULTS.includes(kind)) return faults;
  const last = faults.at(-1);
  if (last?.kind === kind && Math.abs(now - last.at) < 60 * 60 * 1000) return [...faults.slice(0, -1), {kind, at: now, count: last.count + 1}];
  return [...faults, {kind, at: now, count: 1}].slice(-MAX_FAULTS);
}

const readFaults = value => (Array.isArray(value) ? value : []).filter(fault =>
  fault && FAULTS.includes(fault.kind) && Number.isFinite(fault.at) && Number.isInteger(fault.count)).slice(-MAX_FAULTS);

/* All together, in the order of the specification */

const two = value => String(value).padStart(2, '0');
const clock = at => {
  const date = new Date(at);
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())} ${two(date.getHours())}:${two(date.getMinutes())}`;
};
const zone = at => {
  const minutes = -new Date(at).getTimezoneOffset();
  return `UTC${minutes < 0 ? '-' : '+'}${two(Math.floor(Math.abs(minutes) / 60))}:${two(Math.abs(minutes) % 60)}`;
};

// phone: see AndroidReportModule.kt. saved: what is stored, by name. log: lines, or null when it could not be read.
// The parts and their order are those of the desktop app.
function buildReport({t, now, version, phone, language, override, saved, faults, log}) {
  const on = value => (value === 'true' ? t('report.on') : value === 'false' ? t('report.off') : '?');
  const given = value => (value === true ? t('report.given') : value === false ? t('report.notGiven') : '?');
  const [scheme, place, port] = describeServer(saved.server_url);
  const status = {running: saved.wsIsRunning, connection: saved.wsConnected, message: String(saved.wsStatusMessage ?? '')};
  const errors = readFaults(faults);
  const lines = log && cleanLog(log);
  const none = [t('report.none')];
  const parts = {
    version: [`ClipCascade ${dotted(version)}`, `${clock(now)} ${zone(now)}`],
    system: [`Android ${dotted(phone.release)}, API ${number(phone.api)}, ${oneOf(MAKERS, String(phone.maker ?? '').toLowerCase())}`],
    language: [`${oneOf(['vi', 'en'], language)} (${oneOf(['system', 'vi', 'en'], override)})`],
    settings: [
      ...Object.entries(SWITCHES).map(([name, usual]) => `${name}: ${on(saved[name] ?? usual)}`),
      `sensitive_content: ${oneOf(SENSITIVE, saved.sensitive_content ?? 'hide')}`,
      `pause: ${typeof phone.paused === 'boolean' ? on(String(phone.paused)) : '?'}`,
    ],
    connection: [
      t(`sync.${syncState({...status, changing: false})}`),
      `mode: ${oneOf(MODES, saved.server_mode)}`,
      `key: ${saved.accountKeyId ? 'account' : 'password'}`,
      ...(scheme === '?' ? [] : [t('report.server', {scheme, place: t(`report.place.${place}`), port: t(`report.port.${port}`)})]),
    ],
    errors: errors.length ? errors.map(({kind, at, count}) => `${clock(at)} ${kind}${count > 1 ? ` (x${Math.min(count, 9999)})` : ''}`) : none,
    permissions: PERMISSIONS.filter(name => name !== 'storage' || phone.permissions?.storage !== undefined)
      .map(name => `${t(`report.permission.${name}`)}: ${given(phone.permissions?.[name])}`),
    room: [room(phone.freeBytes)],
    log: !lines ? [t('report.noLog')] : lines.length ? lines : none,
  };
  return `${Object.entries(parts).map(([name, text]) => [`== ${t(`report.part.${name}`)}`, ...text].join('\n')).join('\n\n')}\n`;
}

module.exports = {SWITCHES, MESSAGES, TAGS, FAULTS, describeServer, room, cleanLine, cleanLog, addFault, readFaults, buildReport};
