// Why files could not be saved, as a key of Strings.js. The native text of an
// error is English and technical, so people never see it.
// Pure and CommonJS so the plain `node --test` suite can load it.
const KEYS = {
  FILES_GONE: 'files.gone',
  FOLDER_NO_ACCESS: 'settings.folderNoAccess',
  STORAGE_FULL: 'files.storageFull',
  FILE_TOO_LARGE: 'files.tooLarge',
};

const fileErrorKey = error => KEYS[error?.code] || 'files.failedUnknown';

module.exports = {fileErrorKey};
