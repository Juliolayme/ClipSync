import {NativeModules} from 'react-native';
import {pickDirectory} from '@react-native-documents/picker';
import {
  getDataFromAsyncStorage,
  setDataInAsyncStorage,
} from './AsyncStorageManagement';
import {t} from './I18n';

const PREFERENCE_KEY = 'preferred_download_directory';

export const getDownloadDirectory = () => getDataFromAsyncStorage(PREFERENCE_KEY);

export const clearDownloadDirectory = () => setDataInAsyncStorage(PREFERENCE_KEY, '');

export const isDownloadDirectoryAvailable = uri =>
  NativeModules.NativeBridgeModule.isDownloadDirectoryAvailable(uri);

export const chooseDownloadDirectory = async () => {
  const result = await pickDirectory({requestLongTermAccess: true});
  if (result.bookmarkStatus !== 'success') {
    throw Object.assign(new Error('No write access to the folder'), {code: 'FOLDER_NO_ACCESS'});
  }
  if (!(await isDownloadDirectoryAvailable(result.uri))) {
    throw Object.assign(new Error('No write access to the folder'), {code: 'FOLDER_NO_ACCESS'});
  }
  await setDataInAsyncStorage(PREFERENCE_KEY, result.uri);
  return result.uri;
};

export const resolveDownloadDirectory = async () => {
  const uri = await getDownloadDirectory();
  if (!uri) {
    // A one-time destination must not silently become the default after Clear.
    return (await pickDirectory({requestLongTermAccess: false})).uri;
  }
  return (await isDownloadDirectoryAvailable(uri))
    ? uri
    : chooseDownloadDirectory();
};

export const downloadDirectoryLabel = uri => {
  if (!uri) {
    return t('settings.folderAsk');
  }
  try {
    const documentId = decodeURIComponent(uri.split('/tree/')[1]?.split('/document/')[0] || uri);
    if (uri.startsWith('content://com.android.externalstorage.documents/tree/')) {
      const separator = documentId.indexOf(':');
      if (separator !== -1) {
        const volume = documentId.slice(0, separator);
        const path = documentId.slice(separator + 1);
        const root = volume === 'primary'
          ? t('settings.folderInternal') : t('settings.folderCard', {name: volume});
        return path ? `${root}/${path}` : root;
      }
    }
    // The list of downloads names a folder by its path, by a number, or not at all.
    const [, inside] = /^raw:\/storage\/emulated\/\d+\/(.+)$/.exec(documentId) || [];
    if (inside) return `${t('settings.folderInternal')}/${inside}`;
    return /^\w+:\d+$/.test(documentId) ? t('settings.folderChosen') : documentId;
  } catch {
    return uri;
  }
};
