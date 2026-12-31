// Reads the QR code of docs/v1/LINK.md. Pure and CommonJS so the plain
// `node --test` suite can load it. Anybody can make such a code, so everything
// in it is checked here and only what is shown to the person is used later.
const {parseServerAddress} = require('./ServerAddress');

const MAX_LENGTH = 2048;
const MAX_HOSTS = 3;
// Plain letters only: no look-alikes, no backslash that one part of the phone
// reads as "/" and another does not, no user name in front of the host.
const ADDRESS = /^(https?):\/\/([A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\])(:\d{1,5})?((?:\/[A-Za-z0-9._~%-]+)*)\/?$/;
const IPV4 = /^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?!$)|$)){4}$/;

// 'clipcascade://link?u=<address>#…', which the server's page opens, or the
// text of the code itself, '<address>/link#…'.
function split(text) {
  const mark = text.indexOf('#');
  if (mark < 0) return null;
  const front = text.slice(0, mark);
  const fragment = text.slice(mark + 1);
  const opened = /^clipcascade:\/\/link\/?\?u=([^&]+)$/i.exec(front);
  if (opened) {
    try {
      return [decodeURIComponent(opened[1]), fragment];
    } catch {
      return null;
    }
  }
  const scanned = /^(https?:\/\/.+)\/link$/i.exec(front);
  return scanned && [scanned[1], fragment];
}

// null when the text is not a complete code, otherwise
//   addresses  where the server may answer, the main one first; each one as
//              parseServerAddress() gives it
//   id, secret
function parseLinkCode(text) {
  const value = String(text ?? '').trim();
  if (value.length > MAX_LENGTH) return null;
  const parts = split(value);
  if (!parts) return null;
  const address = ADDRESS.exec(parts[0]);
  const [version, id = '', secret = '', ...hosts] = parts[1].split(',');
  if (!address || version !== '1' || !/^[\w-]{22}$/.test(id) || !/^[\w-]{43}$/.test(secret)) return null;
  if (hosts.length > MAX_HOSTS || !hosts.every(host => IPV4.test(host))) return null;
  const [, scheme, , port = '', path] = address;
  const addresses = [parts[0], ...hosts.map(host => `${scheme}://${host}${port}${path}`)].map(parseServerAddress);
  if (addresses.includes(null)) return null;
  return {
    addresses: addresses.filter((one, index) => addresses.findIndex(other => other.url === one.url) === index),
    id,
    secret,
  };
}

// The sentence for each way a sign-in with a code can end. The sign-in form has
// words for the rest.
const ENDS = new Set(['incomplete', 'taken', 'expired', 'refused', 'interrupted', 'unreadable', 'unreachable',
  'unreachableAtHome', 'notClipCascade', 'olderCode', 'replacedKey']);
const linkEndKey = reason => `${ENDS.has(reason) ? 'link' : 'login'}.error.${reason}`;

module.exports = {ADDRESS, ENDS, linkEndKey, parseLinkCode};
