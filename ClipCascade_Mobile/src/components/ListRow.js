// One item of the history or of the snippets, on a tile of its own: a tap uses
// it, and a button opens a sheet with what else can be done. The sheet scrolls
// when it is tall, as with large text or on a turned phone, and takes care of
// TalkBack and of Back by itself, see Sheet.js.
import {useRef} from 'react';
import {Pressable, StyleSheet, View} from 'react-native';
import {Pane} from './Glass';
import {Sheet, SheetActions} from './Sheet';
import {IconButton, Kind} from './ui';
import {useT} from '../I18n';
import {has} from '../Look';
import {SHAPE, useTheme} from '../theme';

// icon: what kind of item it is, or `lead`, a picture in its place. icons: buttons beside the item.
// below: under all of it, over the whole width. title: what the sheet is about. actions: [{label, icon, danger, onPress, staysOpen}], where false leaves one out.
// Without onPress a tap does nothing, and without onMore there is no such button.
export default function ListRow({children, hint, marked, icon, lead, icons, below, title, open, actions, onPress, onMore}) {
  const t = useT();
  const theme = useTheme();
  const more = useRef(null);
  return (
    <Pane style={[styles.item, below && styles.wraps]}>
      <Pressable
        accessibilityRole="button"
        accessibilityHint={hint}
        disabled={!onPress}
        onPress={onPress}
        android_ripple={{color: theme.hover}}
        style={[styles.main, has('noclip') && styles.open]}
      >
        {lead ?? (icon && <Kind icon={marked ? 'check' : icon} color={marked ? theme.ok : undefined} tone={marked ? theme.found : undefined} />)}
        <View style={styles.words}>{children}</View>
      </Pressable>
      <View style={styles.icons}>
        {icons}
        {onMore && <IconButton view={more} icon="more" label={t('history.more')} accessibilityState={{expanded: !!open}} onPress={onMore} />}
      </View>
      {below && <View style={styles.below}>{below}</View>}
      {open && (
        <Sheet title={title ?? t('history.more')} opener={more} onClose={onMore}>
          <SheetActions actions={actions} onClose={onMore} />
        </Sheet>
      )}
    </Pane>
  );
}

const styles = StyleSheet.create({
  item: {flexDirection: 'row', alignItems: 'center', marginTop: 8},
  main: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 68,
    padding: 12,
    paddingRight: 4,
    borderRadius: SHAPE.tile,
    overflow: 'hidden',
  },
  words: {flex: 1},
  open: {overflow: 'visible', borderRadius: 0},
  wraps: {flexWrap: 'wrap'},
  below: {width: '100%'},
  icons: {flexDirection: 'row', marginRight: 2, marginLeft: -4},
});
