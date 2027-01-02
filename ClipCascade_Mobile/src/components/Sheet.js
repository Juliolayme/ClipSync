// A sheet of glass that rises over the whole app, for what can be done with one
// thing. <Sheet> stands anywhere in a screen and is open for as long as it is
// there; <SheetHost> in App.js shows it, in the same window as the rest, so
// that the glass can blur the page behind it.
//
// TalkBack: the page behind is out of reach while it is open, the title is read
// first, and the button that opened it gets the focus back. Back closes it, see
// closeSheet() in App.js. What does not fit scrolls.
import {useCallback, useEffect, useRef, useState, useSyncExternalStore} from 'react';
import {AccessibilityInfo, Animated, Easing, Keyboard, Pressable, ScrollView, StyleSheet, useWindowDimensions, View} from 'react-native';
import {Pane} from './Glass';
import {Heading, RowButton, spokenSoFar, useSpokenFirst} from './ui';
import {useT} from '../I18n';
import {useEdges, useStill} from '../Look';
import {SHAPE, useTheme} from '../theme';

const SETTLED_MS = 150; // TalkBack has noticed by then that the page can be reached again.

let count = 0;
let current = null; // {id, title, children, onClose}
let opened = null; // a ref to what opened the last one
const listeners = new Set();
const publish = next => {
  current = next;
  listeners.forEach(listener => listener());
};
const subscribe = listener => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

// For Android's own way back. True when there was one to close.
export const closeSheet = () => {
  if (!current) return false;
  current.onClose();
  return true;
};
export const useSheetOpen = () => useSyncExternalStore(subscribe, () => current !== null);

// opener: a ref to what gets the focus of the screen reader afterwards.
export function Sheet({title, onClose, opener, children}) {
  const [id] = useState(() => { count += 1; return count; });
  useEffect(() => {
    opened = opener;
    publish({id, title, children, onClose});
  });
  useEffect(() => () => { if (current?.id === id) publish(null); }, [id]);
  return null;
}

// What can be done: [{label, icon, danger, onPress, staysOpen, selected}], where false leaves one out.
export function SheetActions({actions, onClose}) {
  return actions.filter(Boolean).map(({label, icon, danger, staysOpen, selected, onPress}) => (
    <RowButton
      key={label}
      label={label}
      icon={icon}
      danger={danger}
      {...(selected !== undefined && {accessibilityRole: 'radio', accessibilityState: {checked: selected}})}
      onPress={() => {
        if (!current) return; // The sheet is on its way out already.
        if (!staysOpen) onClose();
        onPress();
      }}
    />
  ));
}

function Title({children}) {
  const first = useSpokenFirst();
  return <Heading level="sheet" view={first} numberOfLines={4} style={styles.title}>{children}</Heading>;
}

export function SheetHost() {
  const t = useT();
  const theme = useTheme();
  const still = useStill();
  const edges = useEdges();
  const {height} = useWindowDimensions();
  const entry = useSyncExternalStore(subscribe, () => current);
  const last = useRef(null);
  if (entry) last.current = entry;
  const isOpen = entry !== null;
  const [isGone, setIsGone] = useState(true);
  const down = useRef(new Animated.Value(1)).current; // 1: below the screen
  useEffect(() => {
    if (isOpen) {
      Keyboard.dismiss();
      setIsGone(false);
    }
    if (still) {
      down.setValue(isOpen ? 0 : 1);
      if (!isOpen) setIsGone(true);
      return;
    }
    Animated.timing(down, {
      toValue: isOpen ? 0 : 1,
      duration: isOpen ? 400 : 200,
      easing: isOpen ? Easing.bezier(0.25, 1.1, 0.4, 1) : Easing.in(Easing.quad),
      useNativeDriver: true,
    }).start(({finished}) => { if (finished && !isOpen) setIsGone(true); });
  }, [down, isOpen, still]);
  useEffect(() => {
    if (isOpen || !opened) return undefined;
    const back = opened;
    opened = null;
    // Not when what was chosen has opened a page, which the screen reader begins to read.
    const before = spokenSoFar();
    const timer = setTimeout(() => { if (back.current && spokenSoFar() === before) AccessibilityInfo.sendAccessibilityEvent(back.current, 'focus'); }, SETTLED_MS);
    return () => clearTimeout(timer);
  }, [isOpen]);
  const close = useCallback(() => { closeSheet(); }, []);

  if (!isOpen && isGone) return null;
  const {id, title, children} = last.current;
  return (
    <View style={StyleSheet.absoluteFill} testID="sheet" pointerEvents={isOpen ? 'auto' : 'none'}>
      <Animated.View
        style={[StyleSheet.absoluteFill, {backgroundColor: theme.scrim, opacity: down.interpolate({inputRange: [0, 1], outputRange: [1, 0], extrapolate: 'clamp'})}]}
      >
        <Pressable accessibilityRole="button" accessibilityLabel={t('common.close')} onPress={close} style={styles.fill} />
      </Animated.View>
      <View
        pointerEvents="box-none"
        style={[styles.place, {
          paddingTop: edges.top + 12, paddingBottom: edges.bottom + 12, paddingLeft: edges.left + 12, paddingRight: edges.right + 12,
        }]}
      >
        <Animated.View
          style={[styles.sheet, {transform: [{translateY: down.interpolate({inputRange: [0, 1], outputRange: [0, height * 0.7]})}]}]}
        >
          <Pane kind="glass" dims corner={SHAPE.sheet} style={styles.pane}>
            <View style={[styles.grip, {backgroundColor: theme.muted}]} />
            <ScrollView style={styles.scroll} contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
              <Title key={`title ${id}`}>{title}</Title>
              <View key={id}>{children}</View>
            </ScrollView>
          </Pane>
        </Animated.View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  fill: {flex: 1},
  place: {flex: 1, justifyContent: 'flex-end', alignItems: 'center'},
  sheet: {width: '100%', maxWidth: 560, flexShrink: 1},
  pane: {flexShrink: 1, paddingTop: 12},
  grip: {width: 38, height: 5, borderRadius: 3, alignSelf: 'center', opacity: 0.45},
  scroll: {flexGrow: 0, flexShrink: 1},
  content: {paddingHorizontal: 18, paddingTop: 8, paddingBottom: 18},
  title: {marginHorizontal: 4, marginBottom: 8},
});
