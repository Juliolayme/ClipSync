import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {translate} = require('../Strings.js');
const {transferStatus, transferTitle, transferWay} = require('../FileSharingRules.js');
const {
  inboxFacts, inboxName, linkFacts, linkName, linkProblem, newRequests, requestFacts, roomChoices, usualRoom,
} = require('../LinkRules.js');

const vi = (key, params) => translate('vi', key, params);
const en = (key, params) => translate('en', key, params);
const NOW = new Date(2027, 0, 1, 10, 0).getTime();
const HOUR = 3_600_000;
const LINK = {id: 'a', own: true, name: 'Ảnh Đà Lạt', files: 12, bytes: 81_234_567, until: NOW + 24 * HOUR, left: null, end: null};
const INBOX = {id: 'b', own: true, until: NOW + HOUR, open: true, used: 20_000_000, most: 1_000_000_000, waiting: 0, end: null};

test('why there can be no link', () => {
  const sharing = {support: 'yes', links: {problem: null}};
  assert.equal(linkProblem(sharing, true), null);
  assert.equal(linkProblem(sharing, false), 'sync');
  assert.equal(linkProblem({support: 'no', links: null}, true), 'server');
  assert.equal(linkProblem({support: 'yes', links: null}, true), 'wait');
  assert.equal(linkProblem({support: 'yes', links: {problem: 'plain'}}, true), 'plain');
});

test('a download link says what it holds and how long it lasts', () => {
  assert.equal(linkName({...LINK, name: 'a.pdf', files: 3}, vi), 'a.pdf và 2 tệp khác');
  assert.equal(linkName({...LINK, own: false, name: null}, vi), 'Link tạo trên máy khác');
  assert.deepEqual(linkFacts(LINK, vi, 'vi', NOW), ['12 tệp, 81,2 MB', 'Dùng được đến ngày mai lúc 10:00']);
  assert.deepEqual(linkFacts({...LINK, left: 4}, en, 'en', NOW), ['12 files, 81.2 MB', 'Works until tomorrow at 10:00 · 4 downloads left']);
  assert.deepEqual(linkFacts({...LINK, left: 1}, en, 'en', NOW).at(-1), 'Works until tomorrow at 10:00 · 1 download left');
  assert.deepEqual(linkFacts({...LINK, left: 0, until: NOW + 6 * HOUR}, vi, 'vi', NOW).at(-1), 'Dùng được đến hôm nay lúc 16:00 · Đã hết lượt tải');
  assert.deepEqual(linkFacts({...LINK, until: NOW + 7 * 24 * HOUR}, vi, 'vi', NOW).at(-1), 'Dùng được đến 10:00 ngày 08/01');
  assert.deepEqual(linkFacts({...LINK, own: false, files: null}, en, 'en', NOW)[0], '81.2 MB');
  assert.deepEqual(linkFacts({...LINK, end: 'usedUp'}, vi, 'vi', NOW).at(-1), 'Đã dừng: hết lượt tải.');
});

test('a receive link says how much has come and what waits', () => {
  assert.deepEqual(inboxFacts(INBOX, vi, 'vi', NOW), ['Dùng được đến hôm nay lúc 11:00', 'Đã dùng 20,0 MB trong 1,0 GB']);
  assert.deepEqual(inboxFacts({...INBOX, open: false, waiting: 2}, en, 'en', NOW),
    ['Expired. It takes no more files.', '20.0 MB of 1.0 GB used', '2 deliveries wait for your answer']);
  assert.equal(inboxFacts({...INBOX, own: false, waiting: 1}, en, 'en', NOW).at(-1), en('links.waitingElsewhere', {count: 1}));
  // Just made: the server has not listed it yet.
  assert.deepEqual(inboxFacts({...INBOX, used: null, most: null}, en, 'en', NOW), ['Works until today at 11:00']);
  assert.deepEqual(inboxFacts({...INBOX, end: 'gone'}, en, 'en', NOW), [en('links.ended.gone')]);
  assert.equal(inboxName({...INBOX, own: false}, vi), 'Link nhận tạo trên máy khác');
});

test('how much may come fits what the server takes, and little is chosen at first', () => {
  assert.deepEqual(roomChoices(2_147_483_648), [[100_000_000, false], [1_000_000_000, false], [2_147_483_648, true]]);
  assert.equal(usualRoom(2_147_483_648), 100_000_000);
  assert.deepEqual(roomChoices(50_000_000), [[50_000_000, true]]);
  assert.equal(usualRoom(50_000_000), 50_000_000);
});

test('each request is told once', () => {
  const [one, other] = [{id: '1'}, {id: '2'}];
  assert.deepEqual(newRequests([one], []), {fresh: [one], told: ['1']});
  assert.deepEqual(newRequests([one, other], ['1']), {fresh: [other], told: ['1', '2']});
  assert.deepEqual(newRequests([one], ['1', '2']), {fresh: [], told: ['1', '2']});
  assert.equal(newRequests([one], Array(500).fill('x')).told.length, 200);
});

test('files for a link and through one are transfers like any other, in their own words', () => {
  const link = {kind: 'link', way: 'held', outgoing: true, device: '', name: 'a', files: 1, finishedFiles: 0, total: 10, moved: 5, speed: 0, phase: 'moving', outcome: null};
  const status = transfer => transferStatus(transfer, vi, 'vi', () => 'Downloads/ClipCascade');
  assert.equal(transferTitle(link, vi), 'Link tải');
  assert.equal(transferWay(link, vi), 'Đang gửi lên máy chủ');
  assert.equal(status({...link, outcome: 'done'}), 'Link đã sẵn sàng.');
  assert.equal(status({...link, outcome: 'heldOff'}), vi('links.problem.links'));
  assert.equal(status({...link, outcome: 'heldLost'}), vi('links.outcome.link.heldLost'));
  assert.equal(status({...link, outcome: 'heldTooLarge', limit: 1_610_612_736}), 'Tệp quá lớn. Mỗi link trên máy chủ này chứa tối đa 1,6 GB.');
  assert.equal(status({...link, outcome: 'linkNotKept'}), vi('share.end.linkNotKept'));

  const inbox = {...link, kind: 'inbox', outgoing: false, device: 'Chị Hoa', folder: 'downloads'};
  assert.equal(transferTitle(inbox, vi), 'Qua link nhận của bạn: Chị Hoa');
  assert.equal(transferTitle({...inbox, device: ''}, vi), 'Qua link nhận của bạn');
  assert.equal(transferWay(inbox, vi), '');
  assert.equal(status({...inbox, outcome: 'done', finishedFiles: 1}), 'Đã lưu 1 tệp vào Downloads/ClipCascade.');
  for (const outcome of ['heldGone', 'damaged', 'heldNoSpace', 'heldNotSaved']) {
    assert.equal(status({...inbox, outcome}), vi(`links.outcome.inbox.${outcome}`));
  }
  assert.equal(requestFacts({files: 2, bytes: 1_500_000}, vi, 'vi'), '2 tệp, 1,5 MB');
});
