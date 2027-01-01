// Parts of the history screen of their own, docs/v1/GROUP5.md: the filter above the list,
// the note after deleting an item, and what stands in place of content that may be sensitive.
import {memo, useCallback, useEffect, useRef, useState} from 'react';
import {AccessibilityInfo, AppState, NativeModules, Pressable, StyleSheet, View} from 'react-native';
import {Pane} from './Glass';
import {useSheetOpen} from './Sheet';
import {Body, TextButton} from './ui';
import {undoDelete} from '../ClipboardHistory';
import {FILTERS, UNDO_MS} from '../HistoryMarks';
import {useT} from '../I18n';
import {SHAPE, TOUCH, useTheme} from '../theme';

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
            style={[styles.filter, {backgroundColor: checked ? theme.raised : theme.surface, borderColor: checked ? theme.link : 'transparent'}]}
          >
            <Body color={checked && !theme.dark ? theme.link : theme.text} style={styles.filterText}>{t(`filter.${name}`)}</Body>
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
      <Body style={styles.kind}>{t(`sensitive.kind.${kind}`)}</Body>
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

// Stands with the other notes above the tabs, see App.js. The list leaves room for it at its end.
export function UndoNote({notify}) {
  const t = useT();
  const covered = useSheetOpen();
  const undo = () => undoDelete().then(isBack => {
    if (isBack) AccessibilityInfo.announceForAccessibility(t('history.restored'));
  }).catch(() => notify(t('history.changeFailed'), 'danger'));
  return (
    <Pane kind="glass" corner={26} importantForAccessibility={covered ? 'no-hide-descendants' : 'auto'} style={styles.undo}>
      <Body style={styles.undoText}>{t('history.deleted')}</Body>
      <TextButton label={t('history.undo')} accessibilityLabel={t('history.undo')} onPress={undo} style={styles.undoButton} />
    </Pane>
  );
}

const styles = StyleSheet.create({
  filters: {flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 10},
  filter: {
    minHeight: TOUCH, minWidth: TOUCH, flexGrow: 1, alignItems: 'center', justifyContent: 'center',
    borderWidth: 2, borderRadius: SHAPE.round, paddingHorizontal: 9, paddingVertical: 8, overflow: 'hidden',
  },
  filterText: {fontSize: 14, lineHeight: 21, fontWeight: '600', textAlign: 'center'},
  kind: {fontWeight: '500'},
  undo: {flexDirection: 'row', alignItems: 'center', minHeight: 56, paddingLeft: 20, paddingRight: 8, paddingVertical: 4},
  undoText: {flexShrink: 1, fontWeight: '500'},
  undoButton: {justifyContent: 'center', paddingLeft: 16, flexShrink: 0},
});
