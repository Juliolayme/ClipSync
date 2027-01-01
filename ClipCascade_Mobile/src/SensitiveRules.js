// Whether a copied text may be a one-time code, a card number or a key. The rules are in
// docs/v1/sensitive_rules.json, shared with the desktop app, and how they are used is written there;
// assets/sensitive_rules.json is a copy, because the app can only pack its own folder. They miss
// things, and now and then they are wrong, so there is always a way out. Nothing here asks the net.
// Pure and CommonJS so the plain `node --test` suite can load it.
const RULES = require('./assets/sensitive_rules.json');

let patterns = null; // Made when the first text is looked at.
const prepare = ({fold, key, card, otp}) => {
  const one = source => new RegExp(source, 'u');
  const all = source => new RegExp(source, 'gu');
  const filled = source => Object.entries(otp).reduce(
    (text, [name, value]) => (typeof value === 'string' ? text.replaceAll(`{${name}}`, () => value) : text), source);
  return {
    marks: all(fold.marks), spaces: all(fold.spaces),
    keys: key.map(one),
    numbers: card.numbers.map(all),
    kinds: card.kinds.map(({digits, alone}) => [one(`^(?:${digits})$`), alone]),
    cardWords: one(card.words), noCard: one(card.not), otherNumber: one(card.other), near: card.near,
    never: one(otp.never), blank: otp.blank.map(source => all(filled(source))), found: otp.found.map(source => one(filled(source))),
  };
};

// Luhn's check, which finds mistyped card numbers. One number in ten passes it by chance.
const hasRightSum = digits => [...digits].reverse().reduce((sum, digit, place) => {
  const value = Number(digit) * (place % 2 + 1);
  return sum + (value > 9 ? value - 9 : value);
}, 0) % 10 === 0;

const hasCard = text => {
  const {numbers, kinds, cardWords, noCard, otherNumber, near} = patterns;
  for (const pattern of numbers) {
    for (const match of text.matchAll(pattern)) {
      const number = match[1];
      const end = match.index + match[0].length; // The number is the end of what was found.
      const start = end - number.length;
      const digits = number.replace(/[^0-9]/g, '');
      const kind = kinds.find(([form]) => form.test(digits));
      if (!kind || !hasRightSum(digits)) continue;
      const around = [text.slice(Math.max(0, start - near), start), text.slice(end, end + near)];
      if (around.some(part => noCard.test(part))) continue;
      if (around.some(part => cardWords.test(part))) return true;
      const lineEnd = text.indexOf('\n', end);
      const line = text.slice(text.lastIndexOf('\n', start - 1) + 1, lineEnd < 0 ? text.length : lineEnd).trim();
      if (kind[1] && !around.some(part => otherNumber.test(part)) && 2 * number.length >= line.length) return true;
    }
  }
  return false;
};

const hasCode = folded => {
  const text = folded.replace(patterns.spaces, ' ');
  if (patterns.never.test(text)) return false;
  const rest = patterns.blank.reduce((left, pattern) => left.replace(pattern, '; '), text);
  return patterns.found.some(pattern => pattern.test(rest));
};

// 'key' | 'card' | 'otp', or null for a text that looks like any other.
function findSensitive(text) {
  if (text.length > 2 * RULES.max_chars || [...text].length > RULES.max_chars) return null;
  patterns ??= prepare(RULES);
  if (patterns.keys.some(pattern => pattern.test(text))) return 'key';
  const folded = text.toLowerCase().normalize('NFD').replace(patterns.marks, '').replaceAll('đ', 'd');
  return hasCard(folded) ? 'card' : hasCode(folded) ? 'otp' : null;
}

// What was read on a picture. Nothing is deleted or hidden for it, its text is only not kept, so a long one is
// looked at as well: in parts, cut where a line or a word ends, and each with the end of the one before.
const OVERLAP = 400;
function findSensitiveOnPicture(text) {
  for (let start = 0; ;) {
    const rest = text.slice(start, start + RULES.max_chars);
    const isLast = start + rest.length >= text.length;
    const cut = Math.max(rest.lastIndexOf('\n'), rest.lastIndexOf(' '));
    const part = isLast || cut < 2 * OVERLAP ? rest : rest.slice(0, cut);
    const kind = findSensitive(part);
    if (kind || isLast) return kind;
    const end = start + part.length;
    const next = text.slice(end - OVERLAP, end).search(/\s/);
    start = end - OVERLAP + Math.max(0, next);
  }
}

module.exports = {findSensitive, findSensitiveOnPicture};
