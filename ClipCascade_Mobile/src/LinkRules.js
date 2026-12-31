// Links for people without an account, docs/v1/HELD.md, section 6: what the
// screens say about them. The state comes from held/HeldLinks.kt.
// Pure and CommonJS so the plain `node --test` suite can load it.
//
// link    {id, own, name, files, bytes, until, left, end, removing}
// inbox   {id, own, until, open, used, most, waiting, end, removing}
// request {id, from, name, files, folders, bytes}
const {formatBytes, fileNames} = require('./FileSharingRules');

const HOUR = 3600;
const DAY = 24 * HOUR;
const TIMES = [[HOUR, 'links.hour'], [DAY, 'links.day'], [7 * DAY, 'links.week']];
const DOWNLOADS = [1, 5, 20, 0]; // 0 is as many as anybody wants

const NO_LINKS = {links: [], inboxes: [], requests: []};
const linksOf = sharing => sharing.links ?? NO_LINKS;

// Why nobody can make a link: the end of a key of Strings.js, 'wait' while the
// server has not answered yet, or null. `running`: whether sync is on.
const linkProblem = (sharing, running) => {
  if (!running) return 'sync';
  if (sharing.support === 'no') return 'server';
  return sharing.links ? sharing.links.problem : 'wait';
};

const MB = 1_000_000;
const GB = 1000 * MB;
const MOST_TOLD = 200;

// How much may come through a receive link: [[bytes, whether that is all the account has]]
const roomChoices = limit => [...[100 * MB, GB].filter(bytes => bytes < limit).map(bytes => [bytes, false]), [limit, true]];
const usualRoom = limit => Math.min(GB, limit);

const two = number => String(number).padStart(2, '0');

const timeOf = (at, t, now) => {
  const date = new Date(at);
  const time = `${two(date.getHours())}:${two(date.getMinutes())}`;
  const midnight = value => new Date(value).setHours(0, 0, 0, 0);
  const days = Math.round((midnight(at) - midnight(now)) / 86400000);
  if (days <= 0) return t('links.today', {time});
  if (days === 1) return t('links.tomorrow', {time});
  return t('links.onDay', {time, day: `${two(date.getDate())}/${two(date.getMonth() + 1)}`});
};

const untilText = (link, t, now) => t('links.until', {time: timeOf(link.until, t, now)});

const linkName = (link, t) => (link.own ? fileNames(link, t) : t('links.elsewhere'));
const inboxName = (inbox, t) => t(inbox.own ? 'links.receiveName' : 'links.receiveElsewhere');

const howMany = (link, t) => (link.left === 0 ? t('links.noneLeft') : link.left > 0 ? t('links.left', {count: link.left}) : '');

// The lines below the name.
const linkFacts = (link, t, language, now) => {
  const size = formatBytes(link.bytes, language);
  const what = link.own ? t('share.chosen', {count: link.files, size}) : size;
  if (link.end) return [what, t(`links.ended.${link.end}`)];
  return [what, [untilText(link, t, now), howMany(link, t)].filter(Boolean).join(' · ')];
};

const inboxFacts = (inbox, t, language, now) => {
  if (inbox.end) return [t(`links.ended.${inbox.end}`)];
  const waiting = inbox.waiting > 0 && t(inbox.own ? 'links.waiting' : 'links.waitingElsewhere', {count: inbox.waiting});
  const room = inbox.most > 0 && t('links.room', {used: formatBytes(inbox.used, language), most: formatBytes(inbox.most, language)});
  return [inbox.open ? untilText(inbox, t, now) : t('links.closed'), room, waiting].filter(Boolean);
};

const requestFacts = (request, t, language) => t('share.chosen', {count: request.files, size: formatBytes(request.bytes, language)});

// Those that nobody was told of yet, and the ids to remember from now on.
const newRequests = (requests, told) => {
  const fresh = requests.filter(({id}) => !told.includes(id));
  return {fresh, told: [...told, ...fresh.map(({id}) => id)].slice(-MOST_TOLD)};
};

module.exports = {
  TIMES, DAY, DOWNLOADS, linksOf, linkProblem, roomChoices, usualRoom, linkName, inboxName, linkFacts, inboxFacts, requestFacts, newRequests,
};
