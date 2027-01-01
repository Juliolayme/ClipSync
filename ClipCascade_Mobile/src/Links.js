// Links with which people without an account get files from this phone, or send
// some to it. The work is done in android/…/held/HeldLinks.kt; here are the
// commands of the screens, and the notice that somebody has sent something.
import {DeviceEventEmitter, NativeModules} from 'react-native';
import notifee from '@notifee/react-native';
import {getDataFromAsyncStorage, setDataInAsyncStorage} from './AsyncStorageManagement';
import {copyNewText} from './ClipboardHistory';
import {onSharingChanged} from './FileSharing';
import {fileNames, formatBytes} from './FileSharingRules';
import {currentLanguage, t} from './I18n';
import {newRequests} from './LinkRules';

const native = NativeModules.FileSharing;

/* For the screens */

// Answers the id of the link. It is there once the transfer with that id is done.
export const makeLink = ({files, folder}, seconds, downloads) =>
  (folder ? native.linkFolder(folder.uri, seconds, downloads) : native.linkFiles(files, seconds, downloads));

// Answers the id. Fails with the server's reason as the code, or with 'offline'.
export const makeReceiveLink = (seconds, mostBytes) => native.makeReceiveLink(seconds, mostBytes);

// Whoever has this text can open the files, so it stays out of the state that the screens hear all the time.
export const linkAddress = id => native.linkAddress(id);

export const removeLink = id => native.removeLink(id);
export const removeAllLinks = () => native.removeAllLinks();
export const linksSeen = () => native.linksSeen();
export const answerRequest = (id, isWanted) => native.answerRequest(id, isWanted);

// Like everything that is copied in the app, it goes to the other devices of the
// person. But not over a server that could read it: `resend` is missing then.
export const copyLink = async (address, resend) => {
  await copyNewText(address);
  return resend ? resend() : false;
};

export const forgetReceiveLinks = () => native.forgetReceiveLinks().catch(() => {});

/* The way to the screen from somewhere else */

let wanted = null;

// `id`: which link to show, or none for all of them.
export const showLinks = (id = '') => {
  wanted = {id};
  DeviceEventEmitter.emit('LINKS_WANTED');
};
export const takeWantedLinks = () => {
  const was = wanted;
  wanted = null;
  return was;
};

/* Something waits for a yes or a no */

const TOLD = 'link_requests_told';
const notificationOf = id => `ClipCascade_Link_${id}`;
let asked = null; // the ids of what waits
let telling = Promise.resolve();

const tell = async (requests, before) => {
  const known = ((await getDataFromAsyncStorage(TOLD)) ?? '').split(' ').filter(Boolean);
  const {fresh, told} = newRequests(requests, known);
  // Also what an earlier run of the app has left there.
  const over = (before ?? known).filter(id => !requests.some(request => request.id === id));
  for (const id of over) await notifee.cancelNotification(notificationOf(id));
  if (fresh.length) await setDataInAsyncStorage(TOLD, told.join(' '));
  for (const request of fresh) {
    await notifee.displayNotification({
      id: notificationOf(request.id),
      title: t('links.noticeTitle'),
      body: t('links.noticeText', {what: fileNames(request, t), size: formatBytes(request.bytes, currentLanguage())}),
      data: {links: 'all'},
      android: {channelId: 'ClipCascade_Progress', smallIcon: 'ic_small_icon', pressAction: {id: 'default', launchActivity: 'default'}},
    });
  }
};

onSharingChanged(sharing => {
  // Not before the server has answered: until then nothing is known.
  if (!sharing.links) return;
  const {requests} = sharing.links;
  const before = asked;
  asked = requests.map(({id}) => id);
  if (before?.join() === asked.join()) return;
  telling = telling.then(() => tell(requests, before)).catch(error => console.warn('Could not show a notice about a link', error));
});
