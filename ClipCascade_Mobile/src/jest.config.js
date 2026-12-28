module.exports = {
  preset: 'react-native',
  setupFiles: ['<rootDir>/jest/setup.js'],
  // The first test also loads the whole app, which is slow on a busy build machine.
  testTimeout: 30000,
};
