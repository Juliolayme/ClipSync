// Turns what people type into the address the app connects to. CommonJS so the
// plain `node --test` suite can load it without a build step.
//
// What the app sends when signing in is enough to sign in again, so it goes
// over plain http:// by itself only to addresses that cannot be on the public
// internet. Anywhere else a person has to agree first.

const OCTET = '(?:25[0-5]|2[0-4]\\d|1?\\d?\\d)';
const PRIVATE_IPV4 = new RegExp(`^(?:${[
  `(?:10|127)(?:\\.${OCTET}){3}`,
  `192\\.168(?:\\.${OCTET}){2}`,
  `172\\.(?:1[6-9]|2\\d|3[01])(?:\\.${OCTET}){2}`,
  `169\\.254(?:\\.${OCTET}){2}`, // chosen by the device itself
  `100\\.(?:6[4-9]|[7-9]\\d|1[01]\\d|12[0-7])(?:\\.${OCTET}){2}`, // Tailscale and similar
].join('|')})$`);
// ::1, fc00::/7 and fe80::/10
const PRIVATE_IPV6 = /^\[(?:::1|f[cd][0-9a-f]{2}:[0-9a-f:.]*|fe[89ab][0-9a-f]:[0-9a-f:.]*)\]$/;

const isLocalHost = host =>
  PRIVATE_IPV4.test(host) ||
  PRIVATE_IPV6.test(host) ||
  // One word is a computer on the same network. A number alone is not a word:
  // 134744072 is another way to write 8.8.8.8.
  /^(?!\d+$|0x)[^.[\]]+$/.test(host) ||
  // None of these endings exists on the public internet.
  /\.(?:local|lan|home|internal|home\.arpa)$/.test(host);

// null when the text cannot be a server address, otherwise
//   url    the address to try first
//   plain  '' or an unprotected http:// address on the public internet, which
//          needs a yes. The same as `url` when http:// was typed; otherwise
//          what is left when the server has no secure connection.
function parseServerAddress(text) {
  const value = String(text ?? '').trim();
  if (!value || /\s/.test(value)) return null;
  const scheme = /^([a-z][a-z0-9+.-]*):\/\//i.exec(value);
  if (scheme && !/^https?$/i.test(scheme[1])) return null;
  let rest = scheme ? value.slice(scheme[0].length) : value;
  // Links copied from the browser often end with the sign-in page.
  rest = rest.replace(/[?#].*$/, '').replace(/\/+$/, '')
    .replace(/\/(?:login|logout|signup|clipsocket|p2psignaling)$/i, '').replace(/\/+$/, '');
  const match = /^(\[[0-9a-f:.]+\]|[^\s:/@]+)(?::(\d{1,5}))?(\/.*)?$/i.exec(rest);
  if (!match) return null;
  const [, host, port, path = ''] = match;
  if (port && (Number(port) < 1 || Number(port) > 65535)) return null;
  const name = host.toLowerCase();
  const address = `${name}${port ? `:${port}` : ''}${path}`;
  const typed = scheme && scheme[1].toLowerCase();
  if (typed === 'https') return {url: `https://${address}`, plain: ''};
  if (isLocalHost(name)) return {url: `http://${address}`, plain: ''};
  const plain = `http://${address}`;
  if (typed === 'http') return {url: plain, plain};
  return {url: `https://${address}`, plain: port === '443' ? '' : plain};
}

// After https:// failed: could the same address still work without it? A bad
// certificate is never a reason to give up on protection.
const mayBePlain = (plain, probe) =>
  probe === 'tlsNotSupported' ||
  // Without a port, http:// is a different door of the same computer.
  (!/^http:\/\/(?:\[[^\]]*\]|[^:/]+):\d/.test(plain) && ['refused', 'timeout'].includes(probe));

module.exports = {parseServerAddress, mayBePlain};
