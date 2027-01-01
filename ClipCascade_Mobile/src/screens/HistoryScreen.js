import {memo, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {AccessibilityInfo, ActivityIndicator, Alert, FlatList, Image, StyleSheet, View} from 'react-native';
import {Banner, Body, Button, Card, Heading, IconButton, SearchField, Small, Tabs, TextButton} from '../components/ui';
import Icon from '../components/Icon';
import ListRow, {listStyle} from '../components/ListRow';
import {FilterBar, HiddenContent, UndoLine, useRevealed, useUndoTime} from '../components/history';
import CleanLinkScreen from './CleanLinkScreen';
import ReadPictureScreen from './ReadPictureScreen';
import SnippetsScreen, {SnippetEditor, SnippetFiller} from './SnippetsScreen';
import {
  clearHistory, copyFromHistory, copyNewText, deleteFromHistory, historyThumbnail, measured, readEntry, refreshHistory,
  setNotSensitive, togglePinned, undoDelete, useHistory, useHistorySearch,
} from '../ClipboardHistory';
import {filterEntries, hides, minutesLeft} from '../HistoryMarks';
import {timeAgo} from '../HistoryRules';
import {isLink} from '../LinkCleaner';
import {newSnippetId, readDraft} from '../Snippets';
import {MAX_TEXT, lengthOf} from '../SnippetRules';
import {useT} from '../I18n';
import {TOUCH, useTheme} from '../theme';

const PREVIEW_LENGTH = 400;

// What became of sending it on as well, see App.js.
const copiedNotice = result =>
  ({sent: 'history.copiedAndSent', maybeSensitive: 'sensitive.copiedOnly'}[result] ?? 'history.copiedNotice');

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
      <View style={styles.imageText}>
        <Body>{entry.width ? t('history.imageSize', {width: entry.width, height: entry.height}) : t('history.image')}</Body>
        {!!entry.found && <Small numberOfLines={2}>{entry.found.slice(0, PREVIEW_LENGTH).replace(/\s+/g, ' ')}</Small>}
      </View>
    </View>
  );
}

const Row = memo(function Row({entry, now, copied, open, revealed, onCopy, onPin, onOpen, onReveal, onRelease, onRead, onClean, onKeep, onDelete}) {
  const t = useT();
  const theme = useTheme();
  const {unit, count} = timeAgo(entry.at, now);
  const facts = [
    t(entry.source === 'local' ? 'history.fromHere' : 'history.fromOther'),
    t(`history.${unit}`, {count}),
  ];
  if (entry.whilePaused) facts.push(t('history.whilePaused'));
  if (entry.pinned) facts.unshift(t('history.pinned'));
  else if (hides(entry)) facts.push(t('sensitive.leaves', {count: minutesLeft(entry, now)}));
  const hidden = hides(entry) && !revealed;
  return (
    <ListRow
      hint={t('history.copy')}
      marked={copied}
      open={open}
      onPress={() => onCopy(entry)}
      onMore={() => onOpen(entry.id)}
      icons={
        <>
          {hides(entry) && (
            <IconButton icon={hidden ? 'show' : 'hide'} label={t(hidden ? 'sensitive.show' : 'sensitive.hide')} onPress={() => onReveal(entry.id, hidden)} />
          )}
          <IconButton
            icon={entry.pinned ? 'pinned' : 'pin'}
            label={t(entry.pinned ? 'history.unpin' : 'history.pin')}
            color={entry.pinned ? theme.link : theme.muted}
            onPress={() => onPin(entry)}
          />
        </>
      }
      actions={open && [
        hides(entry) && {label: t('sensitive.release'), onPress: () => onRelease(entry)},
        // These show the content, so they come after Show.
        !hidden && entry.type === 'text' && isLink(entry.text) && {label: t('history.cleanLink'), onPress: () => onClean(entry)},
        !hidden && entry.type === 'text' && {label: t('history.toSnippet'), onPress: () => onKeep(entry)},
        entry.type === 'image' && {label: t('history.readPicture'), onPress: () => onRead(entry)},
        {label: t('history.delete'), danger: true, onPress: () => onDelete(entry)},
      ]}
    >
      {entry.type === 'image'
        ? <Preview entry={entry} />
        : hidden ? <HiddenContent kind={entry.sensitive} />
        : <Body numberOfLines={3}>{entry.text.slice(0, PREVIEW_LENGTH)}</Body>}
      <Small color={copied ? theme.ok : theme.muted} style={styles.facts}>
        {copied ? t('history.copied') : facts.join(' · ')}
      </Small>
    </ListRow>
  );
});

function HistoryList({top, enabled, syncPins, onEnable, notify, resend, filter, onFilter, onRead, onClean, onKeep}) {
  const t = useT();
  const theme = useTheme();
  const {status, entries, undo} = useHistory();
  const [query, setQuery] = useState('');
  const [copiedId, setCopiedId] = useState('');
  const [openId, setOpenId] = useState('');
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

  const passing = useMemo(() => filterEntries(entries, filter), [entries, filter]);
  const names = useMemo(() => ({otp: t('sensitive.kind.otp'), card: t('sensitive.kind.card'), key: t('sensitive.kind.key')}), [t]);
  const shown = useHistorySearch(passing, query, names);
  const [revealed, toggleRevealed] = useRevealed();
  // With its choices: whoever sees that it was marked by mistake can say so right there.
  const reveal = useCallback((id, show) => {
    toggleRevealed(id);
    if (show) setOpenId(id);
  }, [toggleRevealed]);
  const undoTime = useUndoTime();

  // For measuring, see measured() in HistoryModule.kt.
  const since = useRef({open: performance.now(), search: 0});
  const drawn = () => {
    if (!entries.length || !since.current.open) return;
    measured('open the history', since.current.open, entries.length);
    since.current.open = 0;
  };
  const look = value => {
    since.current.search = performance.now();
    setQuery(value);
  };
  useEffect(() => {
    if (!since.current.search) return;
    const start = since.current.search;
    requestAnimationFrame(() => measured('search', start, entries.length));
    since.current.search = 0;
  }, [query, entries]);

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
    notify(t(copiedNotice(await resend())), 'ok');
  }, [notify, resend, t]);

  const pin = useCallback(entry => change(togglePinned(entry.id).then(reason => {
    if (reason && syncPins) notify(t(reason === 'tooMany' ? 'history.pinTooMany' : 'history.pinTooLarge'), 'warn');
  })), [change, notify, syncPins, t]);
  const open = useCallback(id => setOpenId(current => (current === id ? '' : id)), []);

  const remove = useCallback(entry => {
    notify('');
    setOpenId(''); // Brought back, it is as it was.
    // A screen reader that stood on the item would not notice the line. What was deleted is not said.
    change(deleteFromHistory(entry.id, undoTime.current).then(() => AccessibilityInfo.announceForAccessibility(t('history.deletedSpoken'))));
  }, [change, notify, t, undoTime]);
  const undoLast = () => change(undoDelete().then(isBack => {
    if (isBack) AccessibilityInfo.announceForAccessibility(t('history.restored'));
  }));
  const release = useCallback(entry => change(setNotSensitive(entry.id)), [change]);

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
        <Card title={t(query || entries.length ? 'history.noMatchTitle' : 'history.emptyTitle')}>
          {entries.length > 0 && filter !== 'all' && <Body>{t('filter.on', {filter: t(`filter.${filter}`)})}</Body>}
          {(query || !entries.length) && <Body muted>{t(query ? 'history.noMatchText' : 'history.emptyText')}</Body>}
          {entries.length > 0 && filter !== 'all' && <Button label={t('filter.off')} onPress={() => onFilter('all')} />}
        </Card>
      );

  return (
    <View style={styles.full}>
    <FlatList
      data={shown}
      keyExtractor={entry => entry.id}
      style={{backgroundColor: theme.bg}}
      contentContainerStyle={listStyle}
      onContentSizeChange={drawn}
      keyboardShouldPersistTaps="handled"
      initialNumToRender={10}
      maxToRenderPerBatch={10}
      windowSize={5}
      ListHeaderComponent={
        <View>
          {top}
          <View style={styles.header}>
            <Heading style={styles.headerTitle}>{t('history.title')}</Heading>
            {entries.length > 0 && <TextButton label={t('history.clear')} danger onPress={clear} />}
          </View>
          <Small>{t(syncPins ? 'history.privatePins' : 'history.private')}</Small>
          {!enabled && (
            <Banner tone="warn" title={t('history.offTitle')}
              action={<TextButton label={t('history.turnOn')} onPress={onEnable} />}>
              {t('history.offText')}
            </Banner>
          )}
          {entries.length > 0 && (
            <SearchField label={t('history.search')} clearLabel={t('history.clearSearch')} value={query} onChange={look} />
          )}
          {entries.length > 0 && <FilterBar filter={filter} onFilter={onFilter} />}
        </View>
      }
      ListEmptyComponent={empty}
      renderItem={({item}) => (
        <Row
          entry={item}
          now={now}
          copied={item.id === copiedId}
          open={item.id === openId}
          revealed={revealed.has(item.id)}
          onReveal={reveal}
          onRelease={release}
          onCopy={copy}
          onPin={pin}
          onOpen={open}
          onRead={onRead}
          onClean={onClean}
          onKeep={onKeep}
          onDelete={remove}
        />
      )}
    />
    {!!undo && <UndoLine onUndo={undoLast} />}
    </View>
  );
}

// back: gets a function while the button Back belongs to this screen.
// filter: lives as long as the app is open, see App.js.
export default function HistoryScreen({enabled, syncPins, onEnable, notify, resend, filter, onFilter, back}) {
  const t = useT();
  // Somebody was writing a snippet when they looked at another tab.
  const [page, setPage] = useState(() => readDraft() && {kind: 'edit', draft: readDraft()});
  const [part, setPart] = useState(page ? 'snippets' : 'history');
  const close = useCallback(() => setPage(null), []);

  useEffect(() => {
    // The editor has its own answer to Back: it may have to ask first.
    if (page?.kind !== 'edit') back.current = page ? close : part === 'snippets' ? () => setPart('history') : null;
    return () => { back.current = null; };
  }, [back, close, page, part]);

  const copyText = useCallback(async text => {
    try {
      await copyNewText(text);
    } catch {
      notify(t('history.copyFailed'), 'danger');
      return;
    }
    setPage(null);
    notify(t(copiedNotice(await resend())), 'ok');
  }, [notify, resend, t]);

  const edit = useCallback((snippet, text = '') => {
    const was = snippet ? {title: snippet.title, text: snippet.text} : {title: '', text: ''};
    setPage({kind: 'edit', draft: {id: snippet?.id ?? newSnippetId(), isNew: !snippet, title: was.title, text: snippet ? snippet.text : text, was}});
  }, []);
  const fill = useCallback(snippet => setPage({kind: 'fill', snippet}), []);

  const withText = useCallback(async (entry, use) => {
    try {
      use(await readEntry(entry));
    } catch {
      notify(t('history.openFailed'), 'danger');
    }
  }, [notify, t]);
  const clean = useCallback(entry => withText(entry, link => setPage({kind: 'clean', link})), [withText]);
  const read = useCallback(entry => setPage({kind: 'read', entry}), []);
  const keep = useCallback(entry => withText(entry, text => {
    if (lengthOf(text) > MAX_TEXT) notify(t('history.tooLongForSnippet', {max: MAX_TEXT}), 'warn');
    else edit(null, text.replaceAll('{{', '{{{{')); // Two braces would come out as one, as in the desktop app.
  }), [edit, notify, t, withText]);

  const top = (
    <Tabs
      label={t('history.parts')}
      tab={part}
      tabs={[['history', t('history.partHistory')], ['snippets', t('history.partSnippets')]]}
      onChange={setPart}
    />
  );
  return (
    <View style={styles.full}>
      {/* The list stays where it is behind a page. */}
      <View style={page ? styles.behind : styles.full}>
        {part === 'history'
          ? <HistoryList top={top} enabled={enabled} syncPins={syncPins} onEnable={onEnable} notify={notify} resend={resend}
              filter={filter} onFilter={onFilter} onRead={read} onClean={clean} onKeep={keep} />
          : <SnippetsScreen top={top} onCopy={copyText} onEdit={edit} onFill={fill} notify={notify} />}
      </View>
      {page?.kind === 'read' && <ReadPictureScreen entry={page.entry} onCopy={copyText} onBack={close} />}
      {page?.kind === 'clean' && <CleanLinkScreen link={page.link} onCopy={copyText} onBack={close} />}
      {page?.kind === 'fill' && <SnippetFiller snippet={page.snippet} onCopy={copyText} onBack={close} />}
      {page?.kind === 'edit' && <SnippetEditor draft={page.draft} back={back} onDone={close} notify={notify} />}
    </View>
  );
}

const styles = StyleSheet.create({
  full: {flex: 1},
  behind: {display: 'none'},
  header: {flexDirection: 'row', alignItems: 'center', minHeight: TOUCH, marginTop: 4},
  headerTitle: {flex: 1},
  loading: {marginTop: 32},
  facts: {marginTop: 4},
  imageRow: {flexDirection: 'row', alignItems: 'center'},
  thumbnail: {
    width: 72, height: 72, borderWidth: 1, borderRadius: 8, overflow: 'hidden', alignItems: 'center', justifyContent: 'center',
  },
  thumbnailImage: {width: '100%', height: '100%'},
  imageText: {flex: 1, marginLeft: 12},
});
