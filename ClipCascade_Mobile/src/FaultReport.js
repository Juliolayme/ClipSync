// The file for reporting a fault: collects what FaultRules.js may use of it. Nothing is sent
// anywhere; the person reads the text first and then shares or saves it.
import {NativeModules} from 'react-native';
import {saveDocuments} from '@react-native-documents/picker';
import {getDataFromAsyncStorage, setDataInAsyncStorage} from './AsyncStorageManagement';
import {APP_VERSION} from './AppVersion';
import {SWITCHES, addFault, buildReport, readFaults} from './FaultRules';
import {isPaused} from './Pause';
import {directStatus, syncDetail} from './SyncStatus';

const FILE_NAME = 'ClipCascade-report.txt';

/* Which kinds of error there were, without their words */

let faults = null;
let queue = Promise.resolve();
let shown = ''; // The same status is written many times while the app keeps trying.

const read = async () => { faults ??= readFaults(await getDataFromAsyncStorage('last_faults')); return faults; };

// Each status of the sync service comes by here.
export const noteStatus = (key, message) => {
  if (key !== 'wsStatusMessage' && key !== 'p2pStatusMessage') return;
  const text = key === 'wsStatusMessage' ? message : directStatus(message)?.problem;
  const kind = syncDetail(text || '')?.kind ?? '';
  if (!kind) shown = '';
  if (!kind || `${key} ${text}` === shown) return;
  shown = `${key} ${text}`;
  note(kind);
};
// Why somebody could not sign in, also with a code.
export const noteSignIn = (reason, withCode = false) => note(`${withCode ? 'code' : 'signIn'}.${reason}`);

const note = kind => {
  queue = queue.then(async () => {
    const next = addFault(await read(), kind, Date.now());
    if (next === faults) return;
    faults = next;
    await setDataInAsyncStorage('last_faults', faults);
  }).catch(() => {}); // Only for a report.
};

/* The text */

const NAMES = [...Object.keys(SWITCHES), 'sensitive_content', 'server_url', 'server_mode', 'accountKeyId', 'wsIsRunning', 'wsConnected', 'wsStatusMessage'];

// `server`: the address in the sign-in form. Only what kind of address it is gets into the file.
export const makeReport = async (t, {language, override, server}) => {
  const saved = {};
  for (const name of NAMES) saved[name] = (await getDataFromAsyncStorage(name).catch(() => null)) ?? undefined;
  if (server) saved.server_url = server;
  await queue;
  const [phone, log] = await Promise.all([
    NativeModules.FaultReport.readPhone().then(JSON.parse, () => ({})),
    NativeModules.FaultReport.readLog().catch(() => null),
  ]);
  return buildReport({
    t, now: Date.now(), version: APP_VERSION, phone: {...phone, paused: isPaused()}, language, override, saved,
    faults: await read().catch(() => []), log,
  });
};

export const shareReport = async (text, title) => NativeModules.FaultReport.share(await NativeModules.FaultReport.put(FILE_NAME, text), title);

// Where the person chooses. Throws when they change their mind, as the picker does.
export const saveReport = async text => {
  const [saved] = await saveDocuments({
    sourceUris: [await NativeModules.FaultReport.put(FILE_NAME, text)], mimeType: 'text/plain', fileName: FILE_NAME,
  });
  if (saved?.error) throw new Error('Not saved');
};
