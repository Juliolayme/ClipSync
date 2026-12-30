// The devices that are signed in to the account, and signing single ones out
// (ClipCascade_Server/API.md, "/my-devices"). The screen is DevicesScreen.js.
// Pure and CommonJS so the plain `node --test` suite can load it.
//
// device: {id, name, kind, system, signedInAt, lastUsedAt, connected, current},
//         the times as this phone counts them, or null

const MAX_NAME = 64;
// Whatever could turn a text around, hide it or start a new line.
const NOT_SHOWN = /[\u0000-\u001f\u007f-\u009f\u00ad\u061c\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/g;

// Names of their own, the same in both languages.
const SYSTEMS = new Map([
  ['windows', 'Windows'], ['mac', 'Mac'], ['linux', 'Linux'], ['android', 'Android'],
  ['iphone', 'iPhone'], ['ipad', 'iPad'], ['chromeos', 'ChromeOS'],
]);
const KINDS = ['windows', 'mac', 'linux', 'android', 'computer'];

const textOf = value => (typeof value === 'string' ? value : '');
const timeFrom = (value, ahead) => (Number.isSafeInteger(value) && value > 0 ? value + ahead : null);

// Null when this is not such a list. Names come from the devices themselves.
const readDevices = (answer, now) => {
  if (answer?.version !== 1 || !Number.isSafeInteger(answer.now) || !Array.isArray(answer.devices)) return null;
  const ahead = now - answer.now;
  return answer.devices.filter(device => textOf(device?.id)).map(device => ({
    id: device.id,
    name: [...textOf(device.name).replace(NOT_SHOWN, '').trim()].slice(0, MAX_NAME).join(''),
    kind: textOf(device.kind),
    system: textOf(device.system),
    signedInAt: timeFrom(device.signedInAt, ahead),
    lastUsedAt: timeFrom(device.lastUsedAt, ahead),
    connected: device.connected === true,
    current: device.current === true,
  }));
};

/* Words */

// What a person would call it.
const deviceName = ({name, kind, system}, t) => {
  if (kind === 'browser') {
    const browser = name || t('devices.browser');
    return SYSTEMS.has(system) ? t('devices.browserOn', {browser, system: SYSTEMS.get(system)}) : browser;
  }
  return name || t(`devices.unnamed.${KINDS.includes(kind) ? kind : 'unknown'}`);
};

const two = number => String(number).padStart(2, '0');

const timeOf = (at, t, now) => {
  const date = new Date(at);
  const time = `${two(date.getHours())}:${two(date.getMinutes())}`;
  const midnight = value => new Date(value).setHours(0, 0, 0, 0);
  const days = Math.round((midnight(now) - midnight(at)) / 86400000);
  if (days <= 0) return t('devices.today', {time});
  if (days === 1) return t('devices.yesterday', {time});
  return t('devices.onDay', {time, day: `${two(date.getDate())}/${two(date.getMonth() + 1)}/${date.getFullYear()}`});
};

// Two lines: what it is and whether it is there, and since when it is signed in.
const deviceDetails = (device, t, now) => {
  const kind = device.name && KINDS.includes(device.kind) ? t(`devices.kind.${device.kind}`) : '';
  let used = '';
  if (!device.current) {
    if (device.connected) used = t('devices.connected');
    else if (device.lastUsedAt) used = t('devices.lastUsed', {time: timeOf(device.lastUsedAt, t, now)});
  }
  return [
    [kind, used].filter(Boolean).join(' · '),
    device.signedInAt ? t('devices.signedIn', {time: timeOf(device.signedInAt, t, now)}) : '',
  ].filter(Boolean);
};

/* Asking the server. A problem is 'connection' | 'server' | 'needsUpdate' | 'signIn'. */

class Problem extends Error {}

const ask = async (fetchRequest, url, init) => {
  let response;
  try {
    response = await fetchRequest(url, init);
  } catch {
    throw new Problem('connection');
  }
  if ([502, 503, 504].includes(response.status)) throw new Problem('connection');
  if (response.status >= 500) throw new Problem('server');
  return response;
};

const json = async response => {
  try {
    return response.ok ? await response.json() : null;
  } catch {
    return null; // The sign-in page, or that of something on the way.
  }
};

// The answer was no list. Is the phone signed out, or does the server not know the address?
const explain = async (fetchRequest, server, otherwise) => {
  const response = await ask(fetchRequest, `${server}/validate-session`, {method: 'GET'});
  const valid = response.ok && (await response.text()) === 'OK';
  return new Problem(valid ? otherwise : 'signIn');
};

const attempt = async work => {
  try {
    return await work();
  } catch (error) {
    if (error instanceof Problem) return {problem: error.message};
    return {problem: 'server'};
  }
};

// {devices} or {problem}
const listDevices = (fetchRequest, server) => attempt(async () => {
  const answer = await json(await ask(fetchRequest, `${server}/my-devices`, {method: 'GET', headers: {Accept: 'application/json'}}));
  const devices = readDevices(answer, Date.now());
  if (!devices) throw await explain(fetchRequest, server, 'needsUpdate');
  return {devices};
});

// One device, or without an id all but this phone. {} or {problem}. It is no problem when it was signed out already.
const signOutDevice = (fetchRequest, server, id) => attempt(async () => {
  const token = (await json(await ask(fetchRequest, `${server}/csrf-token`, {method: 'GET'})))?.token;
  if (!token) throw await explain(fetchRequest, server, 'server');
  const path = id === undefined ? '/my-devices' : `/my-devices/${encodeURIComponent(id)}`;
  const response = await ask(fetchRequest, server + path, {method: 'DELETE', headers: {'X-CSRF-TOKEN': token}});
  if (response.status !== 204 && !(response.status === 404 && id !== undefined)) {
    throw await explain(fetchRequest, server, 'server');
  }
  return {};
});

module.exports = {readDevices, deviceName, timeOf, deviceDetails, listDevices, signOutDevice};
