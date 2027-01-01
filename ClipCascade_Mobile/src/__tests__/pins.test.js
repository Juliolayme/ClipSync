// Pinned items on two phones: the real history and the real exchange on both, with a
// stand-in for what lies between (docs/v1/PINS.md). Each phone has its own modules.
jest.setTimeout(20000);

let hub;
beforeEach(() => {
  hub = {there: [], line: Promise.resolve(), messages: [], change: body => body};
  jest.spyOn(console, 'warn').mockImplementation(() => {});
});

const settled = async (rounds = 40) => {
  for (let round = 0; round < rounds; round += 1) await new Promise(resolve => setImmediate(resolve));
};
const until = async (condition, what) => {
  for (let round = 0; round < 400; round += 1) {
    if (condition()) return;
    await new Promise(resolve => setTimeout(resolve, 5));
  }
  throw new Error(`Timed out: ${what}`);
};

class Device {
  constructor(name, settings = {}) {
    this.name = name;
    jest.isolateModules(() => {
      this.phone = require('../jest/phone');
      const {DeviceEventEmitter, NativeModules} = require('react-native');
      this.emit = (event, value) => DeviceEventEmitter.emit(event, value);
      Object.entries({username: 'lan', ...settings}).forEach(([key, value]) => this.phone.write(key, value));
      NativeModules.FileSharing.sendPins = async (to, body) => {
        const target = hub.there.find(device => device.id === to);
        if (!target || !hub.there.includes(this)) return false;
        const {id} = this;
        hub.messages.push({from: this.name, body: JSON.parse(body)});
        const changed = hub.change(JSON.parse(body), this, target);
        if (changed) hub.line = hub.line.then(() => { if (target.id === to) target.emit('PINS', {from: id, body: JSON.stringify(changed)}); });
        return true;
      };
      this.native = NativeModules.ClipboardHistory;
      this.history = require('../ClipboardHistory');
      this.preferences = require('../DevicePreferences');
      require('../PinSync').startPinSync();
    });
  }

  connect() {
    this.id = `${this.name}-${Math.random()}`;
    hub.there.push(this);
    announce();
    return this;
  }

  leave() {
    hub.there = hub.there.filter(device => device !== this);
    this.emit('FILE_SHARING', JSON.stringify({support: 'yes', connected: false, transfers: [], devices: []}));
    announce();
  }

  get entries() { return JSON.parse(this.phone.history.index ?? '{"entries":[]}').entries; }
  get all() { return this.entries.map(entry => entry.text || entry.type); }
  get pinned() { return this.entries.filter(entry => entry.pinned).map(entry => entry.text || entry.type).sort(); }
  row(text) { return this.entries.find(entry => entry.text === text).id; }
  async add(text, pinned = true) {
    await this.history.recordHistory({type: 'text', content: text, source: 'local'});
    if (pinned) return this.history.togglePinned(this.row(text.slice(0, 1000)));
    return undefined;
  }
}

const announce = () => hub.there.forEach(device => device.emit('FILE_SHARING', JSON.stringify({
  support: 'yes', connected: true, seals: true, self: device.id, transfers: [],
  devices: hub.there.filter(other => other !== device).map(({id, name, older}) => ({id, name, pins: !older})),
})));

const two = () => [new Device('one').connect(), new Device('two').connect()];

test('pins and unpins go both ways, and deleting only unpins', async () => {
  const [one, two_] = two();
  await one.add('số tài khoản');
  await until(() => two_.pinned.length, 'the pin');
  expect(two_.entries[0]).toMatchObject({text: 'số tài khoản', source: 'remote', pinned: true});
  await two_.history.togglePinned(two_.row('số tài khoản'));
  await until(() => !one.pinned.length, 'the unpin');
  expect(one.all).toEqual(['số tài khoản']);
  await two_.add('khác');
  await until(() => one.pinned.includes('khác'), 'the way back');
  await one.history.deleteFromHistory(one.row('khác'));
  await settled();
  expect(two_.pinned).toEqual(['khác']); // Only when it cannot be taken back any more.
  await one.history.finishDeleted();
  await until(() => !two_.pinned.length, 'deleting unpins');
  expect(two_.all).toContain('khác');
  expect(one.all).not.toContain('khác');
});

test('changes on both while apart, and what was pinned before the update', async () => {
  const one = new Device('one');
  const other = new Device('two');
  await one.add('a');
  await other.add('b');
  one.connect();
  other.connect();
  await until(() => one.pinned.length === 2 && other.pinned.length === 2, 'both');
  one.leave();
  other.leave();
  await one.history.togglePinned(one.row('a'));
  await other.history.togglePinned(other.row('a'));
  await other.history.togglePinned(other.row('a'));
  await other.history.togglePinned(other.row('b'));
  one.connect();
  other.connect();
  await until(() => String(one.pinned) === 'a' && String(other.pinned) === 'a', 'the last word on both');
});

test('long texts and pictures arrive whole', async () => {
  const [one, other] = two();
  const long = 'dòng rất dài '.repeat(40000);
  await one.add(long);
  const picture = Buffer.from(Array.from({length: 250000}, (_, at) => (at * 7 + (at >> 8)) & 255));
  await one.history.recordHistory({type: 'image', content: picture.toString('base64'), source: 'local'});
  await one.history.togglePinned(one.entries.find(entry => entry.type === 'image').id);
  await until(() => other.pinned.length === 2, 'both');
  const [text, image] = ['text', 'image'].map(type => other.entries.find(entry => entry.type === type));
  expect(await other.history.readEntry(text)).toBe(long);
  expect(other.phone.history.images[image.id].equals(picture)).toBe(true);
  expect(text.text.length).toBe(1000);
});

test('one that is too large stays here and says so', async () => {
  const one = new Device('one').connect();
  await settled();
  expect(await one.add('ă'.repeat(600000))).toBe('tooLarge'); // Two bytes each.
  expect(await one.add('kích thước vừa')).toBe(null);
  expect(Object.keys(JSON.parse(one.phone.history.index).pins.lan)).toHaveLength(1);
});

test('a content that was damaged is asked for again from another device', async () => {
  const [one, other] = two();
  hub.change = (body, from) => (body.part && from === one ? {...body, data: Buffer.from('x'.repeat(body.size)).toString('base64')} : body);
  await one.add('một');
  await settled();
  expect(other.all).toEqual([]);
  const third = new Device('three').connect();
  hub.change = body => body;
  await until(() => third.pinned.length === 1 && other.pinned.length === 1, 'the news that another one has it');
});

test('something that is no picture is not asked for again', async () => {
  const [one, other] = two();
  await one.history.recordHistory({type: 'image', content: Buffer.from('fine').toString('base64'), source: 'local'});
  one.phone.history.images[one.entries[0].id] = Buffer.from('broken');
  await one.history.togglePinned(one.entries[0].id);
  await until(() => hub.messages.some(({body}) => body.part), 'the content');
  await settled();
  other.leave();
  hub.messages = [];
  other.connect();
  await settled();
  expect(hub.messages.some(({body}) => body.get)).toBe(false);
  expect(other.all).toEqual([]);
});

test('no answer: the next content is asked for', async () => {
  const [one, other] = two();
  await settled();
  jest.useFakeTimers({doNotFake: ['setImmediate', 'performance']});
  try {
    hub.change = body => (body.get && !hub.lost ? void (hub.lost = body.get) : body);
    await one.add('một');
    await settled();
    await one.add('hai');
    await settled();
    expect(other.pinned).toEqual([]);
    jest.advanceTimersByTime(20001);
    await settled();
    expect(other.pinned).toEqual(['hai']);
  } finally {
    jest.useRealTimers();
  }
});

test('paused, switched off, or without history nothing goes out or comes in', async () => {
  const [one, other] = two();
  await settled();
  const stops = {
    pause: [() => { other.phone.pause.end = Infinity; }, () => { other.phone.pause.end = 0; }],
    sync_pins: ['false', 'true'], history_enabled: ['false', 'true'],
  };
  for (const [name, [off, on]] of Object.entries(stops)) {
    const change = value => (typeof value === 'string' ? other.preferences.saveDevicePreference(name, value) : value());
    await change(off);
    other.emit('SYNC_PAUSE');
    await one.add(name);
    await settled();
    expect(other.pinned).not.toContain(name);
    await change(on);
    other.emit('SYNC_PAUSE');
    await until(() => other.pinned.includes(name), name);
  }
});

test('sending or receiving switched off', async () => {
  const quiet = new Device('quiet', {send_clipboard: 'false'}).connect();
  const deaf = new Device('deaf', {receive_clipboard: 'false'}).connect();
  await quiet.add('từ máy chỉ nhận');
  await deaf.add('từ máy chỉ gửi');
  await until(() => quiet.pinned.length === 2, 'what the other one says');
  await settled();
  expect(deaf.pinned).toEqual(['từ máy chỉ gửi']);
});

test('a new pin meets an old unpin: neither saw the other, so it stays', async () => {
  const [one, other] = [new Device('one'), new Device('two')];
  await one.add('một');
  await one.history.togglePinned(one.row('một'));
  await other.add('một');
  one.connect();
  other.connect();
  await until(() => one.pinned.length && other.pinned.length, 'the pin on both');
  await settled();
  expect([one.pinned, other.pinned]).toEqual([['một'], ['một']]);
  await one.history.togglePinned(one.row('một')); // And now with everybody's knowledge.
  await until(() => !other.pinned.length, 'the unpin');
  await settled();
  expect(one.pinned).toEqual([]);
});

test('unpinning a pin that has just been made', async () => {
  const [one, other] = two();
  await settled();
  await one.add('một');
  await until(() => other.pinned.length, 'the pin');
  await other.history.togglePinned(other.row('một'));
  await until(() => !one.pinned.length, 'the unpin');
  await settled();
  expect([one.pinned, other.pinned]).toEqual([[], []]);
});

test('sending or receiving switched on again catches up', async () => {
  const [one, other] = two();
  await settled();
  for (const [name, from, to] of [['send_clipboard', other, one], ['receive_clipboard', one, other]]) {
    await other.preferences.saveDevicePreference(name, 'false');
    await from.add(name);
    await settled();
    expect(to.pinned).not.toContain(name);
    await other.preferences.saveDevicePreference(name, 'true');
    await until(() => to.pinned.includes(name), name);
  }
});

test('what is deleted before the first connection is unpinned elsewhere', async () => {
  const [one, other] = two();
  await one.add('một');
  await until(() => other.pinned.length, 'the pin');
  one.leave();
  const again = new Device('one', {}); // The app was closed and opened, without a network.
  again.phone.history.index = one.phone.history.index;
  await again.history.deleteFromHistory(again.row('một'));
  await again.history.finishDeleted();
  again.connect();
  await until(() => !other.pinned.length, 'the unpin');
  expect(other.all).toEqual(['một']);
});

test('a pin belongs to the account under which it was made, also with this switched off', async () => {
  const one = new Device('one', {sync_pins: 'false'});
  await one.add('của Lan');
  one.phone.write('username', 'binh');
  await one.preferences.saveDevicePreference('sync_pins', 'true');
  const binh = new Device('binh', {username: 'binh'}).connect();
  one.connect();
  await one.add('của Bình');
  await until(() => binh.pinned.length, 'the pin of the second account');
  await settled();
  expect(binh.all).toEqual(['của Bình']);
});

test('one that could not be read once is shared after the next connection', async () => {
  const [one, other] = two();
  await settled();
  const store = one.native;
  const real = store.readPiece;
  store.readPiece = async () => { throw new Error('busy'); };
  expect(await one.add('một')).toBe(null);
  store.readPiece = real;
  await settled();
  expect(other.pinned).toEqual([]);
  one.leave();
  one.connect();
  await until(() => other.pinned.length, 'the pin');
});

test('clearing here leaves the other alone, and nothing comes back by itself', async () => {
  const [one, other] = two();
  await one.add('một');
  await until(() => other.pinned.length, 'the pin');
  await other.history.clearHistory();
  await settled();
  other.leave();
  other.connect();
  await settled();
  expect([one.pinned, other.all]).toEqual([['một'], []]);
  await one.history.togglePinned(one.row('một'));
  await one.history.togglePinned(one.row('một'));
  await until(() => other.pinned.length, 'pinned anew');
});

test('the pins of one account do not go to another', async () => {
  const [one, other] = two();
  await one.add('của Lan');
  await until(() => other.pinned.length, 'the pin');
  other.leave();
  one.leave();
  other.phone.write('username', 'binh');
  const binh = new Device('binh', {username: 'binh'}).connect();
  other.connect();
  await other.add('của Bình');
  await until(() => binh.pinned.length, 'the pin of the second account');
  await settled();
  expect(binh.all).toEqual(['của Bình']);
});

test('a device with an older app hears nothing', async () => {
  const one = new Device('one').connect();
  hub.there.push({id: 'older', name: 'older', older: true, emit: () => {}});
  announce();
  await one.add('một');
  await settled();
  expect(hub.messages).toEqual([]);
});

test('an item that is unpinned from elsewhere stays for 30 more days', async () => {
  const {pruneEntries, setPinned, togglePin, MAX_AGE_MS} = require('../HistoryRules');
  const now = Date.now();
  const old = [{id: 'a', type: 'text', text: 'a', at: now - 2 * MAX_AGE_MS, pinned: true}];
  for (const list of [setPinned(old, 'a', false, now), togglePin(old, 'a', now)]) {
    expect(pruneEntries(list, now + MAX_AGE_MS - 1).entries).toHaveLength(1);
    expect(pruneEntries(list, now + MAX_AGE_MS + 1).entries).toHaveLength(0);
  }
});
