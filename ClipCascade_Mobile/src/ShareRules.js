// What the Share tab says and when, see docs/v1/SHARE.md. The protocol is in
// share/share-core.js, the same file as on the web page.
// Pure and CommonJS so the plain `node --test` suite can load it.
const core = require('./share/share-core');
const {ADDRESS, parseLinkCode} = require('./LinkCode');
const {parseServerAddress} = require('./ServerAddress');
const {formatBytes, shortName} = require('./FileSharingRules');

const MAX_ITEMS = 200;

// What a scanned code is, for someone who is signed in at `server`:
//   {kind: 'own' | 'other', server, join}   a code of a Share page
//   {kind: 'signIn'}                         one for signing in, see LinkCode.js
//   {kind: 'foreign'}                        anything else
const readScanned = (text, server) => {
  const link = core.readLink(text);
  // Plain letters only, so that the address shown is the address asked.
  const address = link && ADDRESS.test(link.server) ? parseServerAddress(link.server) : null;
  if (address) {
    return {kind: address.url === server ? 'own' : 'other', server: address.url, join: {id: link.id, secret: link.secret}};
  }
  return {kind: parseLinkCode(text) ? 'signIn' : 'foreign'};
};

// What an answer to /share-info says about this server: {support, stunUrl}, with
//   'yes'     it offers sharing
//   'off'     it is switched off there
//   'older'   the server does not know it yet, so it leads to its sign-in page or to nothing
//   'newer'   this app is too old for it
// or null when it says nothing, like the page of a hotel's Wi-Fi or a proxy in
// front of a server that is off.
const readShareInfo = ({status, url, text}, server) => {
  if (status === 404 || (url ?? '').split(/[?#]/)[0] === `${server}/login`) return {support: 'older', stunUrl: ''};
  try {
    const info = JSON.parse(text);
    if (status !== 200 || typeof info.enabled !== 'boolean') return null;
    if (!info.enabled) return {support: 'off', stunUrl: ''};
    return {support: info.version === core.VERSION ? 'yes' : 'newer', stunUrl: typeof info.stunUrl === 'string' ? info.stunUrl : ''};
  } catch {
    return null;
  }
};

// The host of a text that is nothing but a web address, or null. Addresses that
// could look like another one get no button.
const webHost = text => {
  const match = /^\s*https?:\/\/([a-z0-9.-]+(?::\d{1,5})?|\[[0-9a-f:.]+\](?::\d{1,5})?)(?:[/?#]\S*)?\s*$/i.exec(text);
  return match && !text.includes('\\') ? match[1].toLowerCase() : null;
};

const isOver = status => !['offered', 'moving', 'finishing'].includes(status);

const describeFiles = (files, t) => (files.length === 1 ? shortName(files[0].name) : t('pair.files', {count: files.length}));
const describeTransfer = ({files, list}, t) => (list ? shortName(list.name) : describeFiles(files, t));

// A received folder of its own lies in another one, see ShareFiles.kt: {parent, name}. For all
// others the name is null.
const splitFolder = folder => {
  const isDownloads = !!folder?.startsWith('downloads/');
  const end = isDownloads ? folder.indexOf('/') : folder?.indexOf('/document/') ?? -1;
  if (end < 0) return {parent: folder, name: null};
  const place = folder.slice(end).replace('/document/', '');
  return {parent: folder.slice(0, end), name: (isDownloads ? place : decodeURIComponent(place)).split(/[/:]/).pop()};
};

// The sentence for an end before anybody was reached, or null.
const startProblem = ({reason, minutes, why}, {role, other}) => {
  switch (reason) {
    case 'noRoom': case 'away': case 'full': case 'crowded': case 'unreachable': case 'expired': return {key: `pair.${reason}`};
    case 'tooMany':
      return {
        key: {joins: 'pair.tooManyJoins', paused: 'pair.digitsPaused', traffic: 'pair.tooManyTraffic'}[why] ?? 'pair.tooMany', params: {count: minutes},
      };
    case 'lost': return role === 'host' && !other ? {key: 'pair.waitLost'} : null;
    default: return null;
  }
};

const ENDS = new Set(['self', 'left', 'rejected', 'lost', 'noRoute', 'relayUsed', 'tries', 'unverified', 'broken']);
// part: 'Heading' or 'Body'
const endKey = ({reason, usedUp, own}, role, part) => {
  if (part === 'Body' && (usedUp === 'day' || usedUp === 'month')) return `pair.end.${usedUp}Body`;
  // Nobody else is to blame when it was the line of this phone.
  if (own && reason === 'tries') return `pair.end.triesOwn${part}`;
  if (own && reason === 'lost' && part === 'Body') return 'pair.end.lostOwnBody';
  if (reason === 'tries' && role === 'guest') return `pair.end.triesGuest${part}`;
  return `pair.end.${ENDS.has(reason) ? reason : 'broken'}${part}`;
};

// Why there is a new code. tries: how often somebody has begun and stopped before that.
const noticeOf = (why, tries) => {
  if (why === 'replaced') return {key: 'pair.noticeReplaced'};
  if (why === 'late') return {key: 'pair.noticeLate'};
  if (tries > 0) return {key: 'pair.noticeTries', params: {count: tries}};
  return {key: {left: 'pair.noticeLeft', silent: 'pair.noticeSilent', broken: 'pair.noticeBroken'}[why]};
};

// What is said above and below the number, see renderNumber() of the web page.
const numberKeys = ({phase, asks, isTyped}) => {
  const step = phase === 'asking' ? (asks ? 'ask' : 'awaitGuest') : asks ? 'check' : isTyped ? 'awaitHost' : 'compare';
  return {
    ask: {heading: 'pair.askHeading', body: 'pair.askBody'},
    awaitGuest: {heading: 'pair.awaitGuestHeading', body: 'pair.awaitGuestBody'},
    check: {heading: 'pair.checkHeading', body: 'pair.checkBody'},
    awaitHost: {heading: 'pair.awaitHostHeading', body: 'pair.awaitHostBody'},
    compare: {heading: 'pair.compareHeading', body: 'pair.compareBody'},
  }[step];
};

// While one of the two has no line and the other one waits for it, or null.
const lineKey = ({isOffline, isAway}) => (isOffline ? 'pair.numberOffline' : isAway ? 'pair.numberAway' : null);

// The sentence for something that could not be sent to `name`. Throws anything else on.
const problemWith = (error, name) => {
  if (!(error instanceof core.ShareProblem)) throw error;
  switch (error.reason) {
    case 'tooManyFiles': return {key: 'pair.tooManyFiles', params: {max: core.MAX_FILES}};
    case 'busy': return {key: 'pair.busy'};
    case 'overLimit': return {key: 'pair.overLimit', size: error.detail.left};
    case 'noFolders': return {key: 'pair.noFolders', params: {name}};
    case 'folderTooLarge': return {key: 'pair.folderTooLarge', params: {max: core.MAX_FOLDER_FILES}};
    case 'badPaths': return {key: 'pair.badPaths'};
    case 'tooLong': return {key: 'pair.textTooLong', params: {max: core.MAX_TEXT}};
    default: return {key: 'pair.failed'};
  }
};

// One line about files: what is going on, or how it ended.
const outcomeKey = ({direction, status, by, reason, kept}) => {
  const incoming = direction === 'in';
  switch (status) {
    case 'offered': return incoming ? 'pair.offerIn' : 'pair.offerOut';
    case 'moving': return null;
    case 'finishing': return incoming ? 'pair.finishingIn' : 'pair.finishingOut';
    case 'done': return incoming ? 'pair.doneIn' : kept ? 'pair.doneOut' : 'pair.doneOutReceived';
    case 'declined': return by === 'me' ? 'pair.declinedMe' : 'pair.declinedThem';
    case 'cancelled': return by === 'me' ? 'pair.stoppedMe' : 'pair.stoppedThem';
    default:
  }
  if (reason === 'interrupted') return 'pair.failedInterrupted';
  if (reason === 'ended') return 'pair.failedEnded';
  if (reason === 'overLimit') return 'pair.failedTooLarge';
  if (reason === 'changed') return 'pair.failedChanged';
  if (reason === 'space') return by === 'me' ? 'pair.failedSpaceMe' : 'pair.failedSpaceThem';
  return by === 'them' ? 'pair.failedThem' : incoming ? 'pair.failedSaveMe' : 'pair.failed';
};

const toneOf = ({status}) => (status === 'done' ? 'ok' : status === 'failed' ? 'danger' : 'muted');

const progressText = ({transfer: {moved, total, list, finished}, speed}, t, language) => [
  list && t('pair.folderCount', {count: list.count, finished}),
  t('pair.progress', {moved: formatBytes(moved, language), total: formatBytes(total, language)}),
  speed > 0 && `${formatBytes(speed, language)}/s`,
].filter(Boolean).join(' · ');

// Why nothing moves right now, or null.
const pauseKey = ({isPaused, isTooLarge}) => (isPaused ? (isTooLarge ? 'pair.waitsForDirect' : 'pair.waitsForNetwork') : null);

const percentOf = ({moved, total}) => (total > 0 ? Math.min(100, Math.floor((moved / total) * 100)) : 0);

const clockText = at => [new Date(at).getHours(), new Date(at).getMinutes()].map(value => String(value).padStart(2, '0')).join(':');

module.exports = {
  MAX_ITEMS, readScanned, readShareInfo, webHost, isOver, describeFiles, describeTransfer, splitFolder, startProblem, endKey, noticeOf, numberKeys, lineKey, problemWith, outcomeKey,
  toneOf, progressText, pauseKey, percentOf, clockText,
};
