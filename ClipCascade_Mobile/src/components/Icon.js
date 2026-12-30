import {Image} from 'react-native';

// Drawn by assets/icons/generate_icons.py.
const SOURCES = {
  back: require('../assets/icons/back.png'),
  chevron: require('../assets/icons/chevron.png'),
  clear: require('../assets/icons/clear.png'),
  down: require('../assets/icons/down.png'),
  gear: require('../assets/icons/gear.png'),
  hide: require('../assets/icons/hide.png'),
  history: require('../assets/icons/history.png'),
  image: require('../assets/icons/image.png'),
  more: require('../assets/icons/more.png'),
  pin: require('../assets/icons/pin.png'),
  pinned: require('../assets/icons/pinned.png'),
  search: require('../assets/icons/search.png'),
  share: require('../assets/icons/share.png'),
  show: require('../assets/icons/show.png'),
  sync: require('../assets/icons/sync.png'),
  trash: require('../assets/icons/trash.png'),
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
