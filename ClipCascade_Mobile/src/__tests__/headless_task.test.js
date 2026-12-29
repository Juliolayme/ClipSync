/** @format What happens without a screen, after an update or a start of the phone. */
const phone = require('../jest/phone');

const mockStart = jest.fn(async () => [true, '']);
jest.mock('../StartForegroundService', () => ({__esModule: true, default: () => mockStart()}));
const task = require('../HeadlessTask');

beforeEach(() => { phone.storage.clear(); mockStart.mockClear(); });

test.each([
  ['APP_UPDATED', 'true', 'false', 1],
  ['APP_UPDATED', 'false', 'true', 0],
  ['BOOT_COMPLETED', 'true', 'true', 1],
  ['BOOT_COMPLETED', 'true', 'false', 0],
  ['BOOT_COMPLETED', 'false', 'true', 0],
])('%s with sync on: %s and starting with the phone: %s', async (event, requested, atBoot, starts) => {
  phone.write('sync_requested', requested);
  phone.write('relaunch_on_boot', atBoot);
  await task({event});
  expect(mockStart).toHaveBeenCalledTimes(starts);
});
