// What the screens and notifications say about sending files between two
// devices. The state comes from files/FileEngine.kt.
// Pure and CommonJS so the plain `node --test` suite can load it.

const UNITS = ['KB', 'MB', 'GB', 'TB'];

// Like Android's own file list, a kilobyte has 1000 bytes here.
const formatBytes = (bytes, language) => {
  let value = Math.max(0, bytes) / 1000;
  let unit = 0;
  while (value >= 999.5 && unit < UNITS.length - 1) {
    value /= 1000;
    unit += 1;
  }
  const digits = unit > 0 && value < 99.95 ? 1 : 0;
  const text = (unit === 0 ? Math.ceil(value) : value).toFixed(digits);
  return `${language === 'vi' ? text.replace('.', ',') : text} ${UNITS[unit]}`;
};

const isOver = transfer => !!transfer.outcome;

const isMoving = transfer => !isOver(transfer) && transfer.phase === 'moving';

// The line broke. Everything is kept, and it goes on by itself.
const isWaiting = transfer => !isOver(transfer) && transfer.phase === 'paused';

// `current`: all that still go on, and those that ended in front of the person,
// which stay in their place. `earlier`: the others.
const splitTransfers = transfers => {
  const isCurrent = transfer => !isOver(transfer) || !!transfer.justEnded;
  return {current: transfers.filter(isCurrent), earlier: transfers.filter(transfer => !isCurrent(transfer))};
};

// The home screen has room for what is going on and the last few that ended.
const recentTransfers = transfers => transfers.filter((transfer, index) => !isOver(transfer) || index >= transfers.length - 3);

const percent = transfer =>
  transfer.total > 0 ? Math.min(100, Math.floor((transfer.moved / transfer.total) * 100)) : transfer.outcome === 'done' ? 100 : 0;

// It lies on the server for a while, because the other device is, or was, off.
const isHeld = transfer => transfer.way === 'held';

// It goes to whoever has a link, or came through a receive link: LinkRules.js.
const isLink = transfer => transfer.kind === 'link';
const isFromLink = transfer => transfer.kind === 'inbox';

const deviceName = (transfer, t) => transfer.device || t('share.unnamed');

const transferTitle = (transfer, t) => {
  if (isLink(transfer)) return t('links.rowTitle');
  if (isFromLink(transfer)) return transfer.device ? t('links.fromVisitor', {name: transfer.device}) : t('links.fromNobody');
  return t(transfer.outgoing ? 'share.titleTo' : 'share.titleFrom', {device: deviceName(transfer, t)});
};

// A long name loses its middle, because the end says what kind of file it is.
// Android itself does that only for text in one line.
const MOST_LETTERS = 60;
const shortName = name => {
  const letters = Array.from(name);
  return letters.length <= MOST_LETTERS ? name : `${letters.slice(0, 35).join('')}…${letters.slice(-24).join('')}`;
};

// A folder goes by its name. How many files it has shows with the progress.
const fileNames = (transfer, t) => {
  if (!transfer.name) return t('share.heldUnnamed'); // sent before a restart, and the key is another one since
  const name = shortName(transfer.name);
  return transfer.files > 1 && !transfer.folders ? `${name} ${t('share.more', {count: transfer.files - 1})}` : name;
};

// Where there is no device, some ends need other words.
const LINK_ENDS = {link: ['heldLost', 'heldOff', 'heldTooLarge'], inbox: ['heldGone', 'damaged', 'heldNoSpace', 'heldNotSaved']};
const endKey = ({kind, outcome}) => (LINK_ENDS[kind]?.includes(outcome) ? `links.outcome.${kind}.${outcome}` : `share.end.${outcome}`);

// One line: what is going on, or how it ended and what to do.
const transferStatus = (transfer, t, language, folderLabel) => {
  if (!isOver(transfer)) {
    const phase = transfer.phase === 'held' && transfer.isThere ? 'heldThere' : transfer.phase;
    if (!isMoving(transfer)) return t(`share.phase.${phase}`, {device: deviceName(transfer, t), hours: transfer.hoursLeft});
    const bytes = t('share.progress', {
      moved: formatBytes(transfer.moved, language), total: formatBytes(transfer.total, language),
    });
    const progress = transfer.folders > 0
      ? `${t('share.fileCount', {done: transfer.finishedFiles, total: transfer.files})} · ${bytes}` : bytes;
    return transfer.speed > 0 ? `${progress} · ${formatBytes(transfer.speed, language)}/s` : progress;
  }
  if (transfer.outcome === 'done') {
    if (isLink(transfer)) return t('links.ready');
    if (transfer.outgoing && isHeld(transfer)) return t('share.heldTaken', {device: deviceName(transfer, t)});
    return transfer.outgoing
      ? t('share.sent', {count: transfer.files})
      : t('files.saved', {count: transfer.files, folder: folderLabel(transfer.folder)});
  }
  const reason = t(endKey(transfer), {
    device: deviceName(transfer, t), used: formatBytes(transfer.used ?? 0, language), limit: formatBytes(transfer.limit ?? 0, language),
  });
  // Finished files stay on the other device, or here.
  return transfer.finishedFiles > 0
    ? `${reason} ${t('share.partly', {count: transfer.finishedFiles, total: transfer.files})}` : reason;
};

// How it goes, or went, when that is not the usual way. Empty when there is nothing to say.
const transferWay = (transfer, t) => {
  if (isFromLink(transfer)) return '';
  if (isHeld(transfer)) return !transfer.outgoing ? t('share.heldWhileOff') : isMoving(transfer) ? t('share.heldSending') : '';
  return isMoving(transfer) && transfer.way === 'relay' ? t('share.viaServer') : '';
};

// How long a transfer without a network still waits. Empty when it does not wait, or as long as it takes.
const waitingTime = (transfer, t) => {
  if (!isWaiting(transfer) || transfer.secondsLeft === undefined) return '';
  const seconds = transfer.secondsLeft;
  return seconds >= 60 ? t('share.waitMinutes', {count: Math.ceil(seconds / 60)}) : t('share.waitSeconds', {count: seconds});
};

const transferTone = transfer =>
  !isOver(transfer) ? (isWaiting(transfer) ? 'warn' : 'muted')
    : transfer.outcome === 'done' ? 'ok'
      : ['cancelled', 'cancelledThere', 'stopped'].includes(transfer.outcome) ? 'muted' : 'danger';

// The devices that are off, and why the server cannot keep anything for them.
const devicesOff = state => state.held ?? {problem: null, devices: []};
const canWait = (state, device) => !devicesOff(state).problem && device.held;

// Without the logins from before the same machine signed in again. They never come back.
const likelyOff = state => devicesOff(state).devices.filter(device => !device.old);

// 'sync': there is no connection yet. 'alone': nobody can get anything.
const devicesState = state => {
  if (!state.connected) return 'sync';
  return state.devices.length || likelyOff(state).some(device => canWait(state, device)) ? 'ready' : 'alone';
};

// Why a folder cannot go to this device: 'server', 'device' or null. The server
// tells the phone about its own words too, unless it is too old to pass any on.
const folderProblem = (state, device) => (!state.words ? 'server' : device.folders ? null : 'device');

module.exports = {
  isLink, isFromLink, folderProblem, waitingTime, transferWay, devicesOff, likelyOff, canWait, isWaiting, formatBytes, isOver, isMoving, splitTransfers, recentTransfers, percent, transferTitle, shortName, fileNames, transferStatus, transferTone, devicesState,
};
