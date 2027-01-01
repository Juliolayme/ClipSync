import {memo, useCallback, useEffect, useRef, useState} from 'react';
import {Alert, FlatList, Image, StyleSheet, View} from 'react-native';
import {
  Banner, Body, Bones, Button, Heading, IconButton, Kind, Nothing, SearchField, Small, Tabs, TextButton, usePageStyle,
} from '../components/ui';
import Icon from '../components/Icon';
import ListRow from '../components/ListRow';
import CleanLinkScreen from './CleanLinkScreen';
import SnippetsScreen, {SnippetEditor, SnippetFiller} from './SnippetsScreen';
import {
  clearHistory, copyFromHistory, copyNewText, deleteFromHistory, historyThumbnail, measured, readEntry, refreshHistory,
  togglePinned, useHistory, useHistorySearch,
} from '../ClipboardHistory';
import {timeAgo} from '../HistoryRules';
import {isLink} from '../LinkCleaner';
import {newSnippetId, readDraft} from '../Snippets';
import {MAX_TEXT, lengthOf} from '../SnippetRules';
import {useT} from '../I18n';
import {useTheme} from '../theme';

const TYPING_MS = 800; // after the last letter
const PREVIEW_LENGTH = 400;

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

const kindOf = entry => (isLink(entry.text) ? 'link' : 'text');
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
        : <Kind icon={copied ? 'check' : kindOf(entry)} color={copied ? theme.ok : undefined} tone={copied ? theme.found : undefined} />}
      <View style={styles.full}>
        <Body numberOfLines={2} style={styles.medium}>{wordsOf(entry, t)}</Body>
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
    const sent = await resend();
    notify(t(sent ? 'history.copiedAndSent' : 'history.copiedNotice'), 'ok');
  }, [notify, resend, t]);
  return [copiedId, copy];
}

const Row = memo(function Row({entry, group, now, copied, open, onCopy, onPin, onOpen, onClean, onKeep, onDelete}) {
  const t = useT();
  const theme = useTheme();
  const words = wordsOf(entry, t);
  return (
    <>
      {group && <Heading level="section" style={styles.group}>{t(group)}</Heading>}
      <ListRow
        hint={t('history.copy')}
        marked={copied}
        open={open}
        title={words}
        icon={entry.type === 'image' ? undefined : kindOf(entry)}
        lead={entry.type === 'image' ? <Preview entry={entry} /> : undefined}
        onPress={() => onCopy(entry)}
        onMore={() => onOpen(entry.id)}
        icons={
          <IconButton
            icon={entry.pinned ? 'pinned' : 'pin'}
            label={t(entry.pinned ? 'history.unpin' : 'history.pin')}
            color={entry.pinned ? theme.link : theme.muted}
            onPress={() => onPin(entry)}
          />
        }
        actions={open && [
          {label: t('history.copy'), icon: 'copy', onPress: () => onCopy(entry)},
          {label: t(entry.pinned ? 'history.unpin' : 'history.pin'), icon: 'pin', onPress: () => onPin(entry)},
          entry.type === 'text' && isLink(entry.text) && {label: t('history.cleanLink'), icon: 'link', onPress: () => onClean(entry)},
          entry.type === 'text' && {label: t('history.toSnippet'), icon: 'text', onPress: () => onKeep(entry)},
          {label: t('history.delete'), icon: 'trash', danger: true, onPress: () => onDelete(entry)},
        ]}
      >
        <Body numberOfLines={entry.type === 'image' ? 2 : 3} style={styles.medium}>{words}</Body>
        <Facts entry={entry} now={now} copied={copied} />
      </ListRow>
    </>
  );
});

function HistoryList({top, enabled, syncPins, onEnable, notify, resend, onClean, onKeep}) {
  const t = useT();
  const page = usePageStyle();
  const {status, entries} = useHistory();
  const [query, setQuery] = useState('');
  const [copiedId, copy] = useCopyAgain(notify, resend);
  const [openId, setOpenId] = useState('');
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => { setNow(Date.now()); }, [entries]);

  const shown = useHistorySearch(entries, query);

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
    ? <Bones count={5} label={t('start.loading')} />
    : status === 'unavailable'
      ? (
        <Nothing icon="lock" title={t('history.unavailableTitle')} text={t('history.unavailableText')}>
          <Button label={t('history.retry')} onPress={refreshHistory} />
          <TextButton label={t('history.clear')} danger onPress={clear} />
        </Nothing>
      ) : (
        <Nothing
          icon={query ? 'search' : 'history'}
          title={t(query ? 'history.noMatchTitle' : 'history.emptyTitle')}
          text={t(query ? 'history.noMatchText' : 'history.emptyText')}
        >
          {!query && <Small style={styles.middle}>{t(syncPins ? 'history.privatePins' : 'history.private')}</Small>}
        </Nothing>
      );
  // Pinned items come first. Without any, nothing has to be told apart.
  const firstOther = shown[0]?.pinned ? shown.findIndex(({pinned}) => !pinned) : -1;
  const groupOf = index => (index === 0 && shown[0].pinned ? 'history.pinned' : index === firstOther ? 'history.recent' : undefined);

  return (
    <FlatList
      data={shown}
      keyExtractor={entry => entry.id}
      contentContainerStyle={page}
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
          {entries.length > 0 && (
            <View style={styles.header}>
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
          onCopy={copy}
          onPin={pin}
          onOpen={open}
          onClean={onClean}
          onKeep={onKeep}
          onDelete={remove}
        />
      )}
    />
  );
}

// back: gets a function while the button Back belongs to this screen.
export default function HistoryScreen({enabled, syncPins, onEnable, notify, resend, back}) {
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
    const sent = await resend();
    notify(t(sent ? 'history.copiedAndSent' : 'history.copiedNotice'), 'ok');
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
          ? <HistoryList top={top} enabled={enabled} syncPins={syncPins} onEnable={onEnable} notify={notify} resend={resend} onClean={clean} onKeep={keep} />
          : <SnippetsScreen top={top} onCopy={copyText} onEdit={edit} onFill={fill} notify={notify} />}
      </View>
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
  header: {flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'flex-end', marginTop: 6, marginLeft: 4, columnGap: 12},
  headerText: {flexGrow: 1, flexShrink: 1, flexBasis: 240},
  group: {marginTop: 14, marginHorizontal: 4},
  medium: {fontWeight: '500'},
  middle: {textAlign: 'center'},
  strong: {fontWeight: '600'},
  thumbnail: {width: 64, height: 48, borderRadius: 12, overflow: 'hidden', alignItems: 'center', justifyContent: 'center'},
  thumbnailImage: {width: '100%', height: '100%'},
});
