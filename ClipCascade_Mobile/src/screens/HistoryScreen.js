import {memo, useCallback, useEffect, useState} from 'react';
import {ActivityIndicator, Alert, FlatList, Image, Pressable, StyleSheet, TextInput, View} from 'react-native';
import {Banner, Body, Button, Card, Heading, IconButton, Small, TextButton} from '../components/ui';
import Icon from '../components/Icon';
import {
  clearHistory, copyFromHistory, deleteFromHistory, historyThumbnail, refreshHistory, togglePinned, useHistory,
  useHistorySearch,
} from '../ClipboardHistory';
import {timeAgo} from '../HistoryRules';
import {useT} from '../I18n';
import {RADIUS, TOUCH, useTheme} from '../theme';

const PREVIEW_LENGTH = 400;

function Preview({entry}) {
  const t = useT();
  const theme = useTheme();
  const [uri, setUri] = useState('');
  useEffect(() => {
    let active = true;
    historyThumbnail(entry.id).then(value => { if (active) setUri(value); }, () => {});
    return () => { active = false; };
  }, [entry.id]);
  return (
    <View style={styles.imageRow}>
      <View style={[styles.thumbnail, {backgroundColor: theme.inset, borderColor: theme.border}]}>
        {uri
          ? <Image source={{uri}} style={styles.thumbnailImage} resizeMode="contain" accessible={false} />
          : <Icon name="image" color={theme.muted} />}
      </View>
      <Body style={styles.imageText}>
        {entry.width ? t('history.imageSize', {width: entry.width, height: entry.height}) : t('history.image')}
      </Body>
    </View>
  );
}

const Row = memo(function Row({entry, now, copied, onCopy, onPin, onDelete}) {
  const t = useT();
  const theme = useTheme();
  const {unit, count} = timeAgo(entry.at, now);
  const facts = [
    t(entry.source === 'local' ? 'history.fromHere' : 'history.fromOther'),
    t(`history.${unit}`, {count}),
  ];
  if (entry.pinned) facts.unshift(t('history.pinned'));
  return (
    <View style={[styles.item, {backgroundColor: theme.surface, borderColor: copied ? theme.ok : theme.border}]}>
      <Pressable
        accessibilityRole="button"
        accessibilityHint={t('history.copy')}
        onPress={() => onCopy(entry)}
        android_ripple={{color: theme.hover}}
        style={styles.itemMain}
      >
        {entry.type === 'image'
          ? <Preview entry={entry} />
          : <Body numberOfLines={3}>{entry.text.slice(0, PREVIEW_LENGTH)}</Body>}
        <Small color={copied ? theme.ok : theme.muted} style={styles.facts}>
          {copied ? t('history.copied') : facts.join(' · ')}
        </Small>
      </Pressable>
      <View style={styles.itemActions}>
        <IconButton
          icon={entry.pinned ? 'pinned' : 'pin'}
          label={t(entry.pinned ? 'history.unpin' : 'history.pin')}
          color={entry.pinned ? theme.link : theme.muted}
          onPress={() => onPin(entry)}
        />
        <IconButton icon="trash" label={t('history.delete')} onPress={() => onDelete(entry)} />
      </View>
    </View>
  );
});

export default function HistoryScreen({enabled, onEnable, notify, resend}) {
  const t = useT();
  const theme = useTheme();
  const {status, entries} = useHistory();
  const [query, setQuery] = useState('');
  const [copiedId, setCopiedId] = useState('');
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => { setNow(Date.now()); }, [entries]);
  useEffect(() => {
    if (!copiedId) return undefined;
    const timer = setTimeout(() => setCopiedId(''), 5000);
    return () => clearTimeout(timer);
  }, [copiedId]);

  const shown = useHistorySearch(entries, query);

  const change = useCallback(action => {
    action.catch(() => notify(t('history.changeFailed'), 'danger'));
  }, [notify, t]);

  const copy = useCallback(async entry => {
    try {
      await copyFromHistory(entry);
    } catch (error) {
      notify(t(error?.code === 'IMAGE_TOO_LARGE' ? 'history.imageTooLarge' : 'history.copyFailed'), 'danger');
      return;
    }
    setCopiedId(entry.id);
    const sent = await resend();
    notify(t(sent ? 'history.copiedAndSent' : 'history.copiedNotice'), 'ok');
  }, [notify, resend, t]);

  const pin = useCallback(entry => change(togglePinned(entry.id)), [change]);

  const remove = useCallback(entry => {
    if (!entry.pinned) {
      change(deleteFromHistory(entry.id));
      return;
    }
    Alert.alert(t('history.deletePinnedTitle'), undefined, [
      {text: t('common.cancel'), style: 'cancel'},
      {text: t('history.delete'), style: 'destructive', onPress: () => change(deleteFromHistory(entry.id))},
    ], {cancelable: true});
  }, [change, t]);

  const clear = () => Alert.alert(t('history.clearTitle'), t('history.clearText'), [
    {text: t('common.cancel'), style: 'cancel'},
    {
      text: t('history.clear'),
      style: 'destructive',
      onPress: () => clearHistory().then(
        () => notify(t('history.cleared'), 'ok'),
        () => notify(t('history.changeFailed'), 'danger'),
      ),
    },
  ], {cancelable: true});

  const empty = status === 'loading'
    ? <ActivityIndicator color={theme.link} style={styles.loading} />
    : status === 'unavailable'
      ? (
        <Card title={t('history.unavailableTitle')}>
          <Body muted>{t('history.unavailableText')}</Body>
          <Button label={t('history.retry')} onPress={refreshHistory} />
          <TextButton label={t('history.clear')} danger onPress={clear} />
        </Card>
      ) : (
        <Card title={t(query ? 'history.noMatchTitle' : 'history.emptyTitle')}>
          <Body muted>{t(query ? 'history.noMatchText' : 'history.emptyText')}</Body>
        </Card>
      );

  return (
    <FlatList
      data={shown}
      keyExtractor={entry => entry.id}
      style={{backgroundColor: theme.bg}}
      contentContainerStyle={styles.list}
      keyboardShouldPersistTaps="handled"
      initialNumToRender={10}
      maxToRenderPerBatch={10}
      windowSize={9}
      extraData={copiedId}
      ListHeaderComponent={
        <View>
          <View style={styles.header}>
            <Heading style={styles.headerTitle}>{t('history.title')}</Heading>
            {entries.length > 0 && <TextButton label={t('history.clear')} danger onPress={clear} />}
          </View>
          <Small>{t('history.private')}</Small>
          {!enabled && (
            <Banner tone="warn" title={t('history.offTitle')}
              action={<TextButton label={t('history.turnOn')} onPress={onEnable} />}>
              {t('history.offText')}
            </Banner>
          )}
          {entries.length > 0 && (
            <View style={[styles.search, {backgroundColor: theme.inset, borderColor: theme.border}]}>
              <Icon name="search" color={theme.muted} size={20} />
              <TextInput
                accessibilityLabel={t('history.search')}
                placeholder={t('history.search')}
                placeholderTextColor={theme.muted}
                value={query}
                onChangeText={setQuery}
                autoCapitalize="none"
                autoCorrect={false}
                returnKeyType="search"
                style={[styles.searchInput, {color: theme.text}]}
              />
              {query !== '' && (
                <IconButton icon="clear" label={t('history.clearSearch')} onPress={() => setQuery('')} />
              )}
            </View>
          )}
        </View>
      }
      ListEmptyComponent={empty}
      renderItem={({item}) => (
        <Row entry={item} now={now} copied={item.id === copiedId} onCopy={copy} onPin={pin} onDelete={remove} />
      )}
    />
  );
}

const styles = StyleSheet.create({
  list: {padding: 16, paddingBottom: 32, width: '100%', maxWidth: 640, alignSelf: 'center'},
  header: {flexDirection: 'row', alignItems: 'center', minHeight: TOUCH},
  headerTitle: {flex: 1},
  loading: {marginTop: 32},
  search: {
    flexDirection: 'row',
    alignItems: 'center',
    borderWidth: 1,
    borderRadius: RADIUS,
    paddingLeft: 12,
    marginTop: 12,
    minHeight: TOUCH,
  },
  searchInput: {flex: 1, fontSize: 14, minHeight: TOUCH, paddingHorizontal: 8, paddingVertical: 8},
  item: {flexDirection: 'row', borderWidth: 1, borderRadius: RADIUS, marginTop: 8, overflow: 'hidden'},
  itemMain: {flex: 1, padding: 12, minHeight: 64, justifyContent: 'center'},
  itemActions: {flexDirection: 'row', alignItems: 'center'},
  facts: {marginTop: 4},
  imageRow: {flexDirection: 'row', alignItems: 'center'},
  thumbnail: {
    width: 72, height: 72, borderWidth: 1, borderRadius: 8, overflow: 'hidden', alignItems: 'center', justifyContent: 'center',
  },
  thumbnailImage: {width: '100%', height: '100%'},
  imageText: {flex: 1, marginLeft: 12},
});
