import {Image} from 'react-native';

// Drawn by assets/icons/generate_icons.py.
const SOURCES = {
  alert: require('../assets/icons/alert.png'),
  back: require('../assets/icons/back.png'),
  bell: require('../assets/icons/bell.png'),
  check: require('../assets/icons/check.png'),
  chevron: require('../assets/icons/chevron.png'),
  clear: require('../assets/icons/clear.png'),
  computer: require('../assets/icons/computer.png'),
  copy: require('../assets/icons/copy.png'),
  down: require('../assets/icons/down.png'),
  edit: require('../assets/icons/edit.png'),
  file: require('../assets/icons/file.png'),
  folder: require('../assets/icons/folder.png'),
  gear: require('../assets/icons/gear.png'),
  globe: require('../assets/icons/globe.png'),
  hide: require('../assets/icons/hide.png'),
  history: require('../assets/icons/history.png'),
  image: require('../assets/icons/image.png'),
  leave: require('../assets/icons/leave.png'),
  link: require('../assets/icons/link.png'),
  lock: require('../assets/icons/lock.png'),
  logo: require('../assets/icons/logo.png'),
  more: require('../assets/icons/more.png'),
  offline: require('../assets/icons/offline.png'),
  pause: require('../assets/icons/pause.png'),
  phone: require('../assets/icons/phone.png'),
  pin: require('../assets/icons/pin.png'),
  pinned: require('../assets/icons/pinned.png'),
  play: require('../assets/icons/play.png'),
  plus: require('../assets/icons/plus.png'),
  scan: require('../assets/icons/scan.png'),
  search: require('../assets/icons/search.png'),
  send: require('../assets/icons/send.png'),
  share: require('../assets/icons/share.png'),
  show: require('../assets/icons/show.png'),
  stop: require('../assets/icons/stop.png'),
  sync: require('../assets/icons/sync.png'),
  text: require('../assets/icons/text.png'),
  trash: require('../assets/icons/trash.png'),
  up: require('../assets/icons/up.png'),
};

export default function Icon({name, color, size = 24}) {
  return (
    <Image
      source={SOURCES[name]}
      style={{width: size, height: size, tintColor: color}}
      accessible={false}
      importantForAccessibility="no"
      fadeDuration={0}
    />
  );
}
