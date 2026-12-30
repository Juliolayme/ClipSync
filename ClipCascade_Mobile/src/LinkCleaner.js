// Takes out of a web address what only serves to follow people around. The
// rules are in docs/v1/link_cleaner.json, shared with the desktop app;
// assets/link_cleaner.json is a copy, because the app can only pack its own
// folder. Nothing here changes any other character, and nothing asks the net.
// Pure and CommonJS so the plain `node --test` suite can load it.
const RULES = require('./assets/link_cleaner.json');

//                scheme      user, host, port     path               query              fragment
const LINK = /^https?:\/\/([^\s<>"/?#]+)(?:\/[^\s<>"?#]*)?(?:\?([^\s<>"#]*))?(?:#([^\s<>"]*))?$/i;

const matches = (names, name) => names.some(rule => {
  const wanted = rule.toLowerCase();
  return wanted.endsWith('*') ? name.startsWith(wanted.slice(0, -1)) : name === wanted;
});

const decoded = name => {
  try {
    return decodeURIComponent(name);
  } catch {
    return name;
  }
};

const isLink = text => LINK.test(text.trim());

// What would be left of a link. `result` is
// 'clean': `after` is the shorter link and `removed` what goes, as it was written;
// 'nothing': no part of it is known to be for tracking;
// 'signed': it carries a signature or a key, so any change could break it;
// 'none': the text is not one web address.
function cleanLink(text, rules = RULES) {
  const before = text.trim();
  const match = LINK.exec(before);
  if (!match) return {result: 'none', before, after: before, removed: []};
  const unchanged = result => ({result, before, after: before, removed: []});
  const query = match[2];
  if (!query) return unchanged('nothing');

  const host = match[1].replace(/:\d*$/, '').replace(/\.$/, '').toLowerCase();
  const names = [...rules.everywhere];
  for (const [site, more] of Object.entries(rules.sites)) {
    if (host === site || host.endsWith(`.${site}`)) names.push(...more);
  }
  const parts = query.split('&');
  const nameOf = part => part.split('=')[0].toLowerCase();
  // Some sites put a key behind the # instead, or a password before the host.
  const behind = match[3]?.includes('=') ? match[3].split('&') : [];
  const isKey = part => matches(rules.leave_alone, decoded(nameOf(part)).toLowerCase());
  if (match[1].includes('@') || [...parts, ...behind].some(isKey)) return unchanged('signed');

  const goes = part => matches(names, nameOf(part));
  const removed = parts.filter(goes);
  if (!removed.length) return unchanged('nothing');
  const kept = parts.filter(part => !goes(part)).join('&');
  const start = before.indexOf('?');
  return {
    result: 'clean',
    before,
    after: before.slice(0, start) + (/[^&]/.test(kept) ? `?${kept}` : '') + before.slice(start + 1 + query.length),
    removed,
  };
}

module.exports = {isLink, cleanLink};
