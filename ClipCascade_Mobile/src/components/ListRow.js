// One item of the history or of the snippets: a tap uses it, and a button
// unfolds what else can be done, right below and as ordinary buttons. Nothing
// covers the screen, so large text, a turned phone and TalkBack need no care.
import {Pressable, StyleSheet, View} from 'react-native';
import {IconButton, TextButton} from './ui';
import {useT} from '../I18n';
import {RADIUS, useTheme} from '../theme';

// For the list around the rows.
export const listStyle = {padding: 16, paddingBottom: 32, width: '100%', maxWidth: 640, alignSelf: 'center'};

// icons: buttons beside the item. actions: [{label, onPress, danger}], where false leaves one out.
export default function ListRow({children, hint, marked, icons, open, actions, onPress, onMore}) {
  const t = useT();
  const theme = useTheme();
  return (
    <View style={[styles.item, {backgroundColor: theme.surface, borderColor: marked ? theme.ok : theme.border}]}>
      <View style={styles.row}>
        <Pressable
          accessibilityRole="button"
          accessibilityHint={hint}
          onPress={onPress}
          android_ripple={{color: theme.hover}}
          style={styles.main}
        >
          {children}
        </Pressable>
        {icons}
        <IconButton icon="more" label={t('history.more')} accessibilityState={{expanded: open}} onPress={onMore} />
      </View>
      {open && (
        <View style={[styles.actions, {borderTopColor: theme.border}]}>
          {actions.filter(Boolean).map(({label, danger, onPress: act}) => (
            <TextButton key={label} label={label} danger={danger} onPress={act} />
          ))}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  item: {borderWidth: 1, borderRadius: RADIUS, marginTop: 8, overflow: 'hidden'},
  row: {flexDirection: 'row', alignItems: 'center'},
  main: {flex: 1, padding: 12, minHeight: 64, justifyContent: 'center'},
  actions: {flexDirection: 'row', flexWrap: 'wrap', columnGap: 16, borderTopWidth: 1, paddingHorizontal: 12},
});
