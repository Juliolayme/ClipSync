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
    cardWords: one(card.words), noCard: one(card.not), otherNumber: one(card.other),
    otherLabel: one(card.label), near: card.near,
    never: one(otp.never), blank: otp.blank.map(source => all(filled(source))), codes: all(otp.codes),
    direct: otp.direct.map(source => one(filled(source))), found: otp.found.map(source => one(filled(source))),
  };
};

// Luhn's check, which finds mistyped card numbers. One number in ten passes it by chance.
const hasRightSum = digits => [...digits].reverse().reduce((sum, digit, place) => {
  const value = Number(digit) * (place % 2 + 1);
  return sum + (value > 9 ? value - 9 : value);
}, 0) % 10 === 0;

const digitsOf = number => number.replace(/[^0-9]/g, '');

const isCard = (text, start, end, alone) => {
  const {cardWords, noCard, otherNumber, otherLabel, near} = patterns;
  const before = text.slice(Math.max(0, start - near), start);
  const after = text.slice(end, end + near);
  if (noCard.test(before) || noCard.test(after) || otherLabel.test(before)) return false;
  if (cardWords.test(before) || cardWords.test(after)) return true;
  if (!alone || otherNumber.test(before) || otherNumber.test(after)) return false;
  const lineEnd = text.indexOf('\n', end);
  const line = text.slice(start ? text.lastIndexOf('\n', start - 1) + 1 : 0, lineEnd < 0 ? text.length : lineEnd).trim();
  return 2 * (end - start) >= line.length;
};

const hasCard = text => {
  const right = new Map(); // start: [end, whether it is a card even without a word for it]
  const wrong = new Set();
  const others = new Set();
  for (const pattern of patterns.numbers) {
    for (const match of text.matchAll(pattern)) {
      const end = match.index + match[0].length; // The number is the end of what was found.
      const start = end - match[1].length;
      const digits = digitsOf(match[1]);
      const kind = patterns.kinds.find(([form]) => form.test(digits));
      if (!kind) others.add(start);
      else if (!hasRightSum(digits)) wrong.add(start);
      else if (!right.has(start)) right.set(start, [end, kind[1]]);
    }
  }
  const isRight = start => right.has(start);
  // A list of other numbers, where one in ten has a right sum by chance.
  if (![...wrong].every(isRight)) return false;
  const onlyCards = [...others].every(isRight);
  return [...right].some(([start, [end, alone]]) => isCard(text, start, end, alone && onlyCards));
};

const hasCode = folded => {
  const text = folded.replace(patterns.spaces, ' ');
  if (patterns.never.test(text)) return false;
  const rest = patterns.blank.reduce((left, pattern) => left.replace(pattern, '; '), text);
  if (patterns.direct.some(pattern => pattern.test(rest))) return true;
  const numbers = new Set([...rest.matchAll(patterns.codes)].map(match => digitsOf(match[1])));
  return numbers.size < 2 && patterns.found.some(pattern => pattern.test(rest));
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
