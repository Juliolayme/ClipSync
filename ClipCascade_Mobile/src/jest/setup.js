// Packages with a native half, replaced for Jest. See phone.js for our own.
jest.mock('@react-native-async-storage/async-storage', () => {
  const {storage} = require('./phone');
  return {
    __esModule: true,
    default: {
      getItem: async key => storage.get(key) ?? null,
      setItem: async (key, value) => { storage.set(key, value); },
      multiGet: async keys => keys.map(key => [key, storage.get(key) ?? null]),
      multiSet: async pairs => { pairs.forEach(([key, value]) => storage.set(key, value)); },
      clear: async () => storage.clear(),
    },
  };
});

jest.mock('@notifee/react-native', () => ({
  __esModule: true,
  default: {
    registerForegroundService: jest.fn(),
    displayNotification: jest.fn(async () => {}),
    createChannel: jest.fn(async ({id}) => id),
    cancelNotification: jest.fn(async () => {}),
    stopForegroundService: jest.fn(async () => {}),
    getInitialNotification: jest.fn(async () => null),
    getNotificationSettings: jest.fn(async () => ({authorizationStatus: 1})),
    getChannel: jest.fn(async () => ({blocked: false})),
  },
  AndroidImportance: {LOW: 2, DEFAULT: 3, HIGH: 4},
  AndroidStyle: {BIGPICTURE: 0, BIGTEXT: 1},
  EventType: {PRESS: 1, ACTION_PRESS: 2},
}));

jest.mock('@react-native-documents/picker', () => ({
  pick: jest.fn(),
  pickDirectory: jest.fn(),
  saveDocuments: jest.fn(async () => [{uri: 'content://saved', name: 'report', error: null}]),
  errorCodes: {OPERATION_CANCELED: 'OPERATION_CANCELED'},
  isErrorWithCode: error => !!error?.code,
}));

jest.mock('@react-native-module/pbkdf2', () => ({
  pbkdf2: (password, salt, rounds, length, digest, done) => done(null, Buffer.alloc(length, 1)),
}));
jest.mock('react-native-aes-gcm-crypto', () => ({__esModule: true, default: {}}));
jest.mock('react-native-webrtc', () => ({}));

jest.mock('@react-native-clipboard/clipboard', () => ({__esModule: true, default: {setString: jest.fn()}}));

// React Native's own stand-in answers `false`, and a notice would be gone after a millisecond.
require('react-native').AccessibilityInfo.getRecommendedTimeoutMillis.mockImplementation(async ms => ms);

require('./phone');
global.XMLHttpRequest = require('./version-page').Request;
