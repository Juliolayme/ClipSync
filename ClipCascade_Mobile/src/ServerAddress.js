// Turns what people type into the address the app connects to. CommonJS so the
// plain `node --test` suite can load it without a build step.

// Addresses inside a home or office network normally have no certificate.
const isLocalHost = host =>
  host === 'localhost' ||
  !host.includes('.') ||
  /^(?:10|127)\.\d+\.\d+\.\d+$/.test(host) ||
  /^192\.168\.\d+\.\d+$/.test(host) ||
  /^172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+$/.test(host) ||
  /^\d+\.\d+\.\d+\.\d+$/.test(host) ||
  /\.(?:local|lan|home|internal)$/.test(host);

// Returns '' when the text cannot be a server address.
function normalizeServerAddress(text) {
  let value = String(text ?? '').trim();
  if (!value || /\s/.test(value)) return '';
  const scheme = /^([a-z][a-z0-9+.-]*):\/\//i.exec(value);
  if (scheme && !/^https?$/i.test(scheme[1])) return '';
  let rest = scheme ? value.slice(scheme[0].length) : value;
  // Links copied from the browser often end with the sign-in page.
  rest = rest.replace(/[?#].*$/, '').replace(/\/+$/, '')
    .replace(/\/(?:login|logout|signup|clipsocket|p2psignaling)$/i, '').replace(/\/+$/, '');
  const match = /^(\[[0-9a-f:.]+\]|[^\s:/@]+)(?::(\d{1,5}))?(\/.*)?$/i.exec(rest);
  if (!match) return '';
  const [, host, port, path = ''] = match;
  if (port && (Number(port) < 1 || Number(port) > 65535)) return '';
  const name = host.toLowerCase();
  const protocol = scheme
    ? scheme[1].toLowerCase()
    : name.startsWith('[') || isLocalHost(name) || (port && port !== '443') ? 'http' : 'https';
  return `${protocol}://${name}${port ? `:${port}` : ''}${path}`;
}

module.exports = {normalizeServerAddress};
