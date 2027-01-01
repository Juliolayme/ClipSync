// Parts of the history screen of their own, docs/v1/GROUP5.md: the filter above the list,
// the line after deleting an item, and what stands in place of content that may be sensitive.
import {memo, useCallback, useEffect, useRef, useState} from 'react';
import {AccessibilityInfo, AppState, NativeModules, Pressable, StyleSheet, Text, View} from 'react-native';
import {Body} from './ui';
import {FILTERS, UNDO_MS} from '../HistoryMarks';
import {useT} from '../I18n';
import {RADIUS, TOUCH, useTheme} from '../theme';

// Narrower than the choices in the settings, so that all five fit beside each other on most phones.
// Not drawn again with each letter of a search.
export const FilterBar = memo(function FilterBar({filter, onFilter}) {
  const t = useT();
  const theme = useTheme();
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={t('filter.title')} style={styles.filters}>
      {FILTERS.map(name => {
        const checked = name === filter;
        return (
          <Pressable
            key={name}
            accessibilityRole="radio"
            accessibilityState={{checked}}
            accessibilityLabel={t(`filter.${name}`)}
            onPress={() => onFilter(name)}
            android_ripple={{color: theme.hover}}
            style={[styles.filter, {backgroundColor: checked ? theme.hover : theme.surface, borderColor: checked ? theme.link : theme.border}]}
          >
            <Text style={[styles.filterText, {color: checked ? theme.link : theme.text}]}>{t(`filter.${name}`)}</Text>
          </Pressable>
        );
      })}
    </View>
  );
});

// Dots are for the eye. A screen reader says what it may be, and would count the dots.
export function HiddenContent({kind}) {
  const t = useT();
  return (
    <>
      <Body>{t(`sensitive.kind.${kind}`)}</Body>
      <Body muted importantForAccessibility="no" accessible={false}>••••••••</Body>
    </>
  );
}

let showing = 0; // How many parts of the screen show such content now: the list, the text of a picture.

// Meanwhile Android makes no picture of the screen for its list of recent apps.
export function usePrivateScreen(isPrivate) {
  useEffect(() => {
    if (!isPrivate) return undefined;
    const {AppTools} = NativeModules;
    showing += 1;
    AppTools.setScreenPrivate(true);
    return () => {
      showing -= 1;
      const end = () => { if (!showing) AppTools.setScreenPrivate(false); };
      if (AppState.currentState !== 'background') {
        end();
        return;
      }
      // While the app is away nothing is drawn, so the content is still on the picture that Android
      // takes now. Once it is back, it takes a moment until the dots are there.
      const back = AppState.addEventListener('change', state => {
        if (state !== 'active') return;
        back.remove();
        setTimeout(end, 1000);
      });
    };
  }, [isPrivate]);
}

// Which hidden items are shown, until this list closes or the person leaves the app.
export function useRevealed() {
  const [revealed, setRevealed] = useState(() => new Set());
  const any = revealed.size > 0;
  usePrivateScreen(any);
  useEffect(() => {
    if (!any) return undefined;
    const away = AppState.addEventListener('change', state => { if (state === 'background') setRevealed(new Set()); });
    return () => away.remove();
  }, [any]);
  const toggle = useCallback(id => setRevealed(current => {
    const next = new Set(current);
    if (!next.delete(id)) next.add(id);
    return next;
  }), []);
  return [revealed, toggle];
}

// Longer for people who asked Android for more time to act.
export function useUndoTime() {
  const time = useRef(UNDO_MS);
  useEffect(() => {
    AccessibilityInfo.getRecommendedTimeoutMillis(UNDO_MS).then(value => { time.current = Math.max(UNDO_MS, value || 0); }, () => {});
  }, []);
  return time;
}

// Below the list and not over it, so that it covers nothing.
export function UndoLine({onUndo}) {
  const t = useT();
  const theme = useTheme();
  return (
    <View style={[styles.undo, {backgroundColor: theme.surface, borderTopColor: theme.border}]}>
      <Body style={styles.undoText}>{t('history.deleted')}</Body>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={t('history.undo')}
        onPress={onUndo}
        android_ripple={{color: theme.hover}}
        style={styles.undoButton}
      >
        <Text style={[styles.undoLabel, {color: theme.link}]}>{t('history.undo')}</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  filters: {flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 8},
  filter: {
    minHeight: TOUCH, minWidth: TOUCH, flexGrow: 1, alignItems: 'center', justifyContent: 'center',
    borderWidth: 1, borderRadius: RADIUS, paddingHorizontal: 8, paddingVertical: 8, overflow: 'hidden',
  },
  filterText: {fontSize: 14, lineHeight: 22, fontWeight: '600', textAlign: 'center'},
  undo: {flexDirection: 'row', alignItems: 'center', borderTopWidth: 1, paddingLeft: 16, paddingRight: 4, minHeight: 56},
  undoText: {flex: 1},
  undoButton: {minHeight: TOUCH, minWidth: TOUCH, justifyContent: 'center', paddingHorizontal: 12},
  undoLabel: {fontSize: 14, lineHeight: 22, fontWeight: '600'},
});
