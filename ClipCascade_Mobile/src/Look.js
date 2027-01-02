// What the look needs to know about the phone: how much of the window Android's
// own bars cover (the app draws behind them), and whether things may move.
import {createContext, useContext, useSyncExternalStore} from 'react';
import {AccessibilityInfo, DeviceEventEmitter, NativeModules} from 'react-native';

const store = first => {
  let value = first;
  const listeners = new Set();
  const subscribe = listener => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };
  return {
    get: () => value,
    set: next => {
      if (next === value) return;
      value = next;
      listeners.forEach(listener => listener());
    },
    use: () => useSyncExternalStore(subscribe, () => value),
  };
};

const NONE = {left: 0, top: 0, right: 0, bottom: 0, keyboard: false};
const edges = store(NONE);
const readEdges = text => edges.set({...NONE, ...JSON.parse(text)});
if (NativeModules.AppLook) readEdges(NativeModules.AppLook.getEdgesSync());
DeviceEventEmitter.addListener('LOOK_EDGES', readEdges);

// Only for measuring.
const tried = (NativeModules.AppLook?.getFlagsSync?.() ?? '').split(',');
export const has = flag => tried.includes(flag);

// {left, top, right, bottom} in dp, and whether the keyboard is open.
export const useEdges = edges.use;
// The window may have changed while there was no screen to hear about it.
export const refreshEdges = () => { if (NativeModules.AppLook) readEdges(NativeModules.AppLook.getEdgesSync()); };

// {less: no glass and no movement, byItself: because this phone is slow, and nobody has chosen yet}. See Look.kt.
const effects = store({less: false, byItself: false});
const readEffects = text => effects.set(JSON.parse(text));
if (NativeModules.AppLook) readEffects(NativeModules.AppLook.getEffectsSync());
DeviceEventEmitter.addListener('LOOK_EFFECTS', readEffects);
export const useEffects = effects.use;
export const setFewerEffects = less => NativeModules.AppLook.setFewerEffects(less);

const noMotion = store(has('still'));
AccessibilityInfo.isReduceMotionEnabled?.()?.then?.(on => noMotion.set(!!on || has('still')), () => {});
AccessibilityInfo.addEventListener?.('reduceMotionChanged', on => noMotion.set(!!on));

// "Remove animations" in Android's settings, or fewer effects in ours: then everything is simply there.
export const useStill = () => {
  const isAsked = noMotion.use();
  return effects.use().less || isAsked;
};

// How much room a page leaves at its end, so that nothing stays behind the tabs.
export const PageEnd = createContext(0);
export const usePageEnd = () => useContext(PageEnd);
