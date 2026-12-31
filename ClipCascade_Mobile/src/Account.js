// The login of this phone, whichever kind of account it is for, and what the
// phone remembers about it afterwards. docs/v1/KEYS.md, section 6.
import {NativeModules} from 'react-native';
import {getDataFromAsyncStorage, setDataInAsyncStorage} from './AsyncStorageManagement';
import {noteOf, noted} from './AccountNotes';
import {AccountServer, verdict} from './AccountServer';

const NOTES = 'accountNotes';

export const accountServer = address => new AccountServer(address, (...args) => NativeModules.AccountKey.request(...args));

// The name of the key, '' for an account that has not moved. It stays when the
// key is gone because the login has ended.
export const savedKeyId = async () => (await getDataFromAsyncStorage('accountKeyId')) || '';

export const readNote = async username => noteOf(await getDataFromAsyncStorage(NOTES), username);

// The screens and the sync service both write, so one after the other.
let writing = Promise.resolve();
const note = values => {
  const mine = writing.then(async () => {
    const before = await getDataFromAsyncStorage(NOTES);
    const known = noteOf(before, values.username);
    if (known && known.v >= values.v && (!values.keyId || known.keys.get(values.address) === values.keyId)) return;
    await setDataInAsyncStorage(NOTES, noted(before, values));
  });
  writing = mine.catch(() => {});
  return mine;
};

// After each sign-in, and again when the server was found at another address.
export const noteLogin = (username, address, keyId = '') =>
  note({username, address, v: keyId ? 2 : 1, keyId: keyId || undefined});

// A sign-in from before this version counts as one of the older way.
export const noteOlderLogin = async () => {
  const username = await getDataFromAsyncStorage('username');
  const session = await getDataFromAsyncStorage('csrf_token');
  if (username && session && !(await savedKeyId()) && !(await readNote(username))) await noteLogin(username, '');
};

// Before each connection. `says` is 'go', 'changed', 'olderServer', 'signedOut' or
// 'unknown', and `canMove` whether this account can change to a key of its own.
export const checkLogin = async address => {
  const keyId = await savedKeyId();
  const answer = await accountServer(address).protection();
  const says = verdict(keyId, answer);
  // The login ended before, and only a new one brings the key back.
  if (says === 'go' && keyId && !(await NativeModules.AccountKey.hasKey())) return {says: 'changed', canMove: false};
  return {says, canMove: !keyId && answer.v === 1};
};
