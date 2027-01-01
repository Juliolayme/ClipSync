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
import {SHAPE, useTheme} from '../theme';

// For the list around the rows; the room at its end comes from usePageStyle().
export const listStyle = {paddingHorizontal: 18, paddingTop: 14, width: '100%', maxWidth: 640, alignSelf: 'center'};

// icon: what kind of item it is, or `lead`, a picture in its place. icons: buttons beside the item.
// title: what the sheet is about. actions: [{label, icon, danger, onPress, staysOpen}], where false leaves one out.
export default function ListRow({children, hint, marked, icon, lead, icons, title, open, actions, onPress, onMore}) {
  const t = useT();
  const theme = useTheme();
  const more = useRef(null);
  return (
    <Pane style={styles.item}>
      <Pressable
        accessibilityRole="button"
        accessibilityHint={hint}
        onPress={onPress}
        android_ripple={{color: theme.hover}}
        style={styles.main}
      >
        {lead ?? (icon && <Kind icon={marked ? 'check' : icon} color={marked ? theme.ok : undefined} tone={marked ? theme.found : undefined} />)}
        <View style={styles.words}>{children}</View>
      </Pressable>
      <View style={styles.icons}>
        {icons}
        <IconButton view={more} icon="more" label={t('history.more')} accessibilityState={{expanded: !!open}} onPress={onMore} />
      </View>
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
  icons: {flexDirection: 'row', marginRight: 2, marginLeft: -4},
});
