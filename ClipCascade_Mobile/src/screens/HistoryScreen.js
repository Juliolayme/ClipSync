import {memo, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {AccessibilityInfo, Alert, FlatList, Image, StyleSheet, useWindowDimensions, View} from 'react-native';
import {
  Banner, Body, Bones, Button, Heading, IconButton, Kind, Nothing, SearchField, Small, Tabs, TextButton, usePageStyle,
} from '../components/ui';
import Icon from '../components/Icon';
import ListRow from '../components/ListRow';
import {FilterBar, HiddenContent, useRevealed, useUndoTime} from '../components/history';
import CleanLinkScreen from './CleanLinkScreen';
import ReadPictureScreen from './ReadPictureScreen';
import SnippetsScreen, {SnippetEditor, SnippetFiller} from './SnippetsScreen';
import {
  clearHistory, copyFromHistory, copyNewText, deleteFromHistory, historyThumbnail, measured, readEntry, refreshHistory,
  setNotSensitive, togglePinned, useHistory, useHistorySearch,
} from '../ClipboardHistory';
import {filterEntries, hides, minutesLeft} from '../HistoryMarks';
import {timeAgo} from '../HistoryRules';
import {isLink} from '../LinkCleaner';
import {newSnippetId, readDraft} from '../Snippets';
import {MAX_TEXT, lengthOf} from '../SnippetRules';
import {useT} from '../I18n';
import {useTheme} from '../theme';

const TYPING_MS = 800; // after the last letter
const PREVIEW_LENGTH = 400;
const NOTE = 72; // room for the note with Undo, see App.js

// What became of sending it on as well, see App.js.
const copiedNotice = result =>
  ({sent: 'history.copiedAndSent', maybeSensitive: 'sensitive.copiedOnly'}[result] ?? 'history.copiedNotice');

function Preview({entry}) {
  const theme = useTheme();
  const [uri, setUri] = useState('');
  useEffect(() => {
    let active = true;
    historyThumbnail(entry.id).then(value => { if (active) setUri(value); }, () => {});
    return () => { active = false; };
  }, [entry.id]);
  return (
    <View style={[styles.thumbnail, {backgroundColor: theme.inset}]}>
      {uri
        ? <Image source={{uri}} style={styles.thumbnailImage} resizeMode="cover" accessible={false} />
        : <Icon name="image" color={theme.muted} />}
    </View>
  );
}

const kindOf = (entry, hidden) => (hidden ? 'lock' : isLink(entry.text) ? 'link' : 'text');
const wordsOf = (entry, t) => (entry.type !== 'image' ? entry.text.slice(0, PREVIEW_LENGTH)
  : entry.width ? t('history.imageSize', {width: entry.width, height: entry.height}) : t('history.image'));

// Where it comes from and when.
export function Facts({entry, now, copied}) {
  const t = useT();
  const theme = useTheme();
  const {unit, count} = timeAgo(entry.at, now);
  const facts = [
    t(entry.source === 'local' ? 'history.fromHere' : 'history.fromOther'),
    t(`history.${unit}`, {count}),
  ];
  if (entry.whilePaused) facts.push(t('history.whilePaused'));
  if (hides(entry) && !entry.pinned) facts.push(t('sensitive.leaves', {count: minutesLeft(entry, now)}));
  return (
    <Small color={copied ? theme.ok : theme.muted} style={copied && styles.strong}>
      {copied ? t('history.copied') : facts.join(' · ')}
    </Small>
  );
}

// One copy on the first screen; `children` stand below the words.
export function Words({entry, copied, children}) {
  const t = useT();
  const theme = useTheme();
  return (
    <>
      {entry.type === 'image' ? <Preview entry={entry} />
        : <Kind icon={copied ? 'check' : kindOf(entry, hides(entry))} color={copied ? theme.ok : undefined} tone={copied ? theme.found : undefined} />}
      <View style={styles.full}>
        {hides(entry) ? <HiddenContent kind={entry.sensitive} /> : <Body numberOfLines={2} style={styles.medium}>{wordsOf(entry, t)}</Body>}
        {children}
      </View>
    </>
  );
}

// Copies an item again, and sends it on. The first value is the id that was copied just now.
export function useCopyAgain(notify, resend) {
  const t = useT();
  const [copiedId, setCopiedId] = useState('');
  useEffect(() => {
    if (!copiedId) return undefined;
    const timer = setTimeout(() => setCopiedId(''), 5000);
    return () => clearTimeout(timer);
  }, [copiedId]);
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
  return [copiedId, copy];
}

const Row = memo(function Row({entry, group, now, copied, open, revealed, onCopy, onPin, onOpen, onReveal, onRelease, onRead, onClean, onKeep, onDelete}) {
  const t = useT();
  const theme = useTheme();
  const isImage = entry.type === 'image';
  const sensitive = hides(entry);
  const hidden = sensitive && !revealed;
  const words = hidden ? t(`sensitive.kind.${entry.sensitive}`) : wordsOf(entry, t);
  return (
    <>
      {group && <Heading level="section" style={styles.group}>{t(group)}</Heading>}
      <ListRow
        hint={t('history.copy')}
        marked={copied}
        open={open}
        title={words}
        icon={isImage ? undefined : kindOf(entry, hidden)}
        lead={isImage ? <Preview entry={entry} /> : undefined}
        onPress={() => onCopy(entry)}
        onMore={() => onOpen(entry.id)}
        icons={
          <>
            {sensitive && (
              <IconButton icon={hidden ? 'show' : 'hide'} label={t(hidden ? 'sensitive.show' : 'sensitive.hide')} onPress={() => onReveal(entry.id)} />
            )}
            <IconButton
              icon={entry.pinned ? 'pinned' : 'pin'}
              label={t(entry.pinned ? 'history.unpin' : 'history.pin')}
              color={entry.pinned ? theme.link : theme.muted}
              onPress={() => onPin(entry)}
            />
          </>
        }
        // Whoever sees that it was marked by mistake can say so right there.
        below={sensitive && revealed && <TextButton label={t('sensitive.release')} onPress={() => onRelease(entry)} style={styles.release} />}
        actions={open && [
          {label: t('history.copy'), icon: 'copy', onPress: () => onCopy(entry)},
          {label: t(entry.pinned ? 'history.unpin' : 'history.pin'), icon: 'pin', onPress: () => onPin(entry)},
          sensitive && {label: t('sensitive.release'), icon: 'show', onPress: () => onRelease(entry)},
          // These show the content, so they come after Show.
          !hidden && !isImage && isLink(entry.text) && {label: t('history.cleanLink'), icon: 'link', onPress: () => onClean(entry)},
          !hidden && !isImage && {label: t('history.toSnippet'), icon: 'text', onPress: () => onKeep(entry)},
          isImage && {label: t('history.readPicture'), icon: 'scan', onPress: () => onRead(entry)},
          {label: t('history.delete'), icon: 'trash', danger: true, onPress: () => onDelete(entry)},
        ]}
      >
        {hidden ? <HiddenContent kind={entry.sensitive} /> : <Body numberOfLines={isImage ? 2 : 3} style={styles.medium}>{words}</Body>}
        {!!entry.found && <Small numberOfLines={2}>{entry.found.slice(0, PREVIEW_LENGTH).replace(/\s+/g, ' ')}</Small>}
        <Facts entry={entry} now={now} copied={copied} />
      </ListRow>
    </>
  );
});

function HistoryList({top, enabled, syncPins, onEnable, notify, resend, filter, onFilter, onRead, onClean, onKeep}) {
  const t = useT();
  const page = usePageStyle();
  const {fontScale} = useWindowDimensions();
  const {status, entries, undo} = useHistory();
  const [query, setQuery] = useState('');
  const [copiedId, copy] = useCopyAgain(notify, resend);
  const [openId, setOpenId] = useState('');
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => { setNow(Date.now()); }, [entries]);

  const passing = useMemo(() => filterEntries(entries, filter), [entries, filter]);
  const names = useMemo(() => ({otp: t('sensitive.kind.otp'), card: t('sensitive.kind.card'), key: t('sensitive.kind.key')}), [t]);
  const shown = useHistorySearch(passing, query, names);
  const [revealed, reveal] = useRevealed();
  const undoTime = useUndoTime();

  // For measuring, see measured() in HistoryModule.kt.
  const since = useRef({open: performance.now(), search: 0});
  const drawn = () => {
    if (!entries.length || !since.current.open) return;
    measured('open the history', since.current.open, entries.length);
    since.current.open = 0;
  };
  // Every letter brings other rows. While somebody types, only those on the screen are made.
  const [typing, setTyping] = useState(false);
  const look = value => {
    since.current.search = performance.now();
    setTyping(true);
    setQuery(value);
  };
  useEffect(() => {
    if (!typing) return undefined;
    const timer = setTimeout(() => setTyping(false), TYPING_MS);
    return () => clearTimeout(timer);
  }, [query, typing]);
  useEffect(() => {
    if (!since.current.search) return;
    const start = since.current.search;
    requestAnimationFrame(() => measured('search', start, entries.length));
    since.current.search = 0;
  }, [query, entries]);

  const change = useCallback(action => {
    action.catch(() => notify(t('history.changeFailed'), 'danger'));
  }, [notify, t]);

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

  const filtered = entries.length > 0 && filter !== 'all';
  const empty = status === 'loading'
    ? <Bones count={5} label={t('start.loading')} />
    : status === 'unavailable'
      ? (
        <Nothing icon="lock" title={t('history.unavailableTitle')} text={t('history.unavailableText')}>
          <Button label={t('history.retry')} onPress={refreshHistory} />
          <TextButton label={t('history.clear')} danger onPress={clear} />
        </Nothing>
      ) : (
        <Nothing
          icon={query || filtered ? 'search' : 'history'}
          title={t(query || filtered ? 'history.noMatchTitle' : 'history.emptyTitle')}
          text={filtered ? t('filter.on', {filter: t(`filter.${filter}`)}) : t(query ? 'history.noMatchText' : 'history.emptyText')}
        >
          {filtered && !!query && <Body muted style={styles.middle}>{t('history.noMatchText')}</Body>}
          {filtered && <Button label={t('filter.off')} onPress={() => onFilter('all')} />}
          {!query && !filtered && <Small style={styles.middle}>{t(syncPins ? 'history.privatePins' : 'history.private')}</Small>}
        </Nothing>
      );
  // Pinned items come first. Without any, nothing has to be told apart.
  const firstOther = shown[0]?.pinned ? shown.findIndex(({pinned}) => !pinned) : -1;
  const groupOf = index => (index === 0 && shown[0].pinned ? 'history.pinned' : index === firstOther ? 'history.recent' : undefined);

  return (
    <FlatList
      data={shown}
      keyExtractor={entry => entry.id}
      contentContainerStyle={undo ? [page, {paddingBottom: page[1].paddingBottom + NOTE}] : page}
      onContentSizeChange={drawn}
      keyboardShouldPersistTaps="handled"
      initialNumToRender={8} // A tall phone shows seven.
      maxToRenderPerBatch={10}
      windowSize={typing ? 1 : 5}
      ListHeaderComponent={
        <View>
          {top}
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
          {entries.length > 0 && (
            <View style={[styles.header, fontScale > 1.3 && styles.tallHeader]}>
              <Small style={styles.headerText}>{t(syncPins ? 'history.privatePins' : 'history.private')}</Small>
              <TextButton label={t('history.clear')} danger onPress={clear} />
            </View>
          )}
        </View>
      }
      ListEmptyComponent={empty}
      renderItem={({item, index}) => (
        <Row
          entry={item}
          group={groupOf(index)}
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
    <View>
      <Heading>{t('history.title')}</Heading>
      <Tabs
        label={t('history.parts')}
        tab={part}
        tabs={[['history', t('history.partHistory')], ['snippets', t('history.partSnippets')]]}
        onChange={setPart}
      />
    </View>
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
  // With large text the button goes below the words.
  header: {flexDirection: 'row', alignItems: 'center', marginTop: 6, marginLeft: 4, columnGap: 12},
  tallHeader: {flexDirection: 'column', alignItems: 'flex-start'},
  headerText: {flexGrow: 1, flexShrink: 1},
  group: {marginTop: 14, marginHorizontal: 4},
  medium: {fontWeight: '500'},
  middle: {textAlign: 'center'},
  strong: {fontWeight: '600'},
  release: {marginLeft: 12},
  thumbnail: {width: 64, height: 48, borderRadius: 12, overflow: 'hidden', alignItems: 'center', justifyContent: 'center'},
  thumbnailImage: {width: '100%', height: '100%'},
});
