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

// `current`: all that still go on and the newest one, which stays in its place
// when it ends. `earlier`: the others.
const splitTransfers = transfers => {
  const isCurrent = (transfer, index) => !isOver(transfer) || index === transfers.length - 1;
  return {current: transfers.filter(isCurrent), earlier: transfers.filter((...item) => !isCurrent(...item))};
};

// The home screen has room for what is going on and the last few that ended.
const recentTransfers = transfers => transfers.filter((transfer, index) => !isOver(transfer) || index >= transfers.length - 3);

const percent = transfer =>
  transfer.total > 0 ? Math.min(100, Math.floor((transfer.moved / transfer.total) * 100)) : transfer.outcome === 'done' ? 100 : 0;

const deviceName = (transfer, t) => transfer.device || t('share.unnamed');

const transferTitle = (transfer, t) =>
  t(transfer.outgoing ? 'share.titleTo' : 'share.titleFrom', {device: deviceName(transfer, t)});

const fileNames = (transfer, t) =>
  transfer.files > 1 ? `${transfer.name} ${t('share.more', {count: transfer.files - 1})}` : transfer.name;

// One line: what is going on, or how it ended and what to do.
const transferStatus = (transfer, t, language, folderLabel) => {
  if (!isOver(transfer)) {
    if (!isMoving(transfer)) return t(`share.phase.${transfer.phase}`);
    const progress = t('share.progress', {
      moved: formatBytes(transfer.moved, language), total: formatBytes(transfer.total, language),
    });
    return transfer.speed > 0 ? `${progress} · ${formatBytes(transfer.speed, language)}/s` : progress;
  }
  if (transfer.outcome === 'done') {
    return transfer.outgoing
      ? t('share.sent', {count: transfer.files})
      : t('files.saved', {count: transfer.files, folder: folderLabel(transfer.folder)});
  }
  const reason = t(`share.end.${transfer.outcome}`);
  // Finished files stay on the other device, or here.
  return transfer.finishedFiles > 0
    ? `${reason} ${t('share.partly', {count: transfer.finishedFiles, total: transfer.files})}` : reason;
};

const transferTone = transfer =>
  !isOver(transfer) ? 'muted'
    : transfer.outcome === 'done' ? 'ok'
      : ['cancelled', 'cancelledThere', 'stopped'].includes(transfer.outcome) ? 'muted' : 'danger';

// 'sync': there is no connection yet. 'alone': nobody else is there.
const devicesState = state => (!state.connected ? 'sync' : state.devices.length ? 'ready' : 'alone');

module.exports = {
  formatBytes, isOver, isMoving, splitTransfers, recentTransfers, percent, transferTitle, fileNames, transferStatus, transferTone, devicesState,
};
