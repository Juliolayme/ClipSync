// Colours from docs/v1/DESIGN.md, shared with the desktop app and the web page.
import {useColorScheme} from 'react-native';

const light = {
  dark: false,
  bg: '#f4f6f9',
  surface: '#ffffff',
  inset: '#f7f9fc',
  hover: '#edf2f8',
  text: '#263244',
  muted: '#5b6a7f',
  border: '#dce3ed',
  accent: '#2866c4',
  onAccent: '#ffffff',
  link: '#2563b8',
  ok: '#1a7f4b',
  warn: '#9a5b00',
  danger: '#b42318',
};

const dark = {
  dark: true,
  bg: '#11151c',
  surface: '#1a202a',
  inset: '#151b24',
  hover: '#242e3c',
  text: '#e2e8f2',
  muted: '#9caac0',
  border: '#303c4e',
  accent: '#3877d7',
  onAccent: '#ffffff',
  link: '#91baff',
  ok: '#4cc38a',
  warn: '#f0b429',
  danger: '#ff8a80',
};

export const useTheme = () => (useColorScheme() === 'dark' ? dark : light);

export const RADIUS = 10;
export const TOUCH = 48;
