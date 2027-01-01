// The look from docs/v1/ui/LOOK.md: clear panes over a wall in sea colours.
// What is see-through lies on the wall, which is drawn by GlassHost
// (components/Glass.js, android/…/look). The same values stand in values*/colors.xml.
import {useColorScheme} from 'react-native';

const light = {
  dark: false,
  bg: 'transparent', // the wall shows through every page
  ground: '#dfeefc',
  surface: 'rgba(255, 255, 255, 0.56)',
  raised: 'rgba(255, 255, 255, 0.78)',
  inset: 'rgba(20, 45, 90, 0.07)', // what is typed into, tracks
  hover: 'rgba(20, 45, 90, 0.10)', // under the finger
  text: '#0e1c33',
  muted: '#43536b',
  border: 'rgba(20, 40, 80, 0.10)',
  accent: '#0b5fd6',
  onAccent: '#ffffff',
  link: '#0a56c2',
  kind: 'rgba(11, 95, 214, 0.13)', // the box around an icon
  switchOff: 'rgba(67, 83, 107, 0.62)',
  ok: '#0c6b43',
  found: 'rgba(12, 107, 67, 0.12)',
  warn: '#8a4b00',
  danger: '#b3261e',
  scrim: 'rgba(15, 28, 52, 0.28)',
};

const dark = {
  dark: true,
  bg: 'transparent',
  ground: '#0a1426',
  surface: 'rgba(255, 255, 255, 0.085)',
  raised: 'rgba(255, 255, 255, 0.15)',
  inset: 'rgba(0, 0, 0, 0.24)',
  hover: 'rgba(255, 255, 255, 0.10)',
  text: '#f2f6fc',
  muted: '#c6d0e0',
  border: 'rgba(255, 255, 255, 0.11)',
  accent: '#1863cf',
  onAccent: '#ffffff',
  link: '#a9d0ff',
  kind: 'rgba(47, 127, 230, 0.30)',
  switchOff: 'rgba(198, 208, 224, 0.40)',
  ok: '#6ee0ad',
  found: 'rgba(110, 224, 173, 0.12)',
  warn: '#ffcb6b',
  danger: '#ffa69e',
  scrim: 'rgba(0, 0, 0, 0.48)',
};

export const useTheme = () => (useColorScheme() === 'dark' ? dark : light);

// Be Vietnam Pro with the weights 400 to 700, see MainApplication.kt.
export const FONT = 'Be Vietnam Pro';
export const RADIUS = 18; // what lies inside a tile
export const SHAPE = {tile: 22, card: 26, sheet: 38, round: 99};
export const TOUCH = 48;
