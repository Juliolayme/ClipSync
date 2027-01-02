// The snippets ("Mẫu câu"): the list, and the pages to write one and to fill
// one in. Rules in SnippetRules.js, storage in Snippets.js.
import {memo, useCallback, useEffect, useState} from 'react';
import {Alert, FlatList, StyleSheet, View} from 'react-native';
import {
  Body, Bones, Button, Card, Field, Nothing, PageHeader, Screen, SearchField, Small, TextButton, usePageStyle, useSpokenFirst,
} from '../components/ui';
import ListRow from '../components/ListRow';
import {clearSnippets, deleteSnippet, keepDraft, moveSnippetBy, refreshSnippets, saveSnippet, useSnippets} from '../Snippets';
import {
  MAX_SNIPPETS, MAX_TEXT, MAX_TITLE, fillSnippet, lengthOf, searchSnippets, snippetProblem, wordsToFill,
} from '../SnippetRules';
import {useT} from '../I18n';
import {useTheme} from '../theme';

const PREVIEW_LENGTH = 400;

const Row = memo(function Row({snippet, open, first, last, movable, onTap, onOpen, onEdit, onMove, onDelete}) {
  const t = useT();
  const preview = snippet.text.slice(0, PREVIEW_LENGTH);
  return (
    <ListRow
      hint={t(wordsToFill(snippet.text).length ? 'snippets.fillHint' : 'snippets.copy')}
      open={open}
      onPress={() => onTap(snippet)}
      onMore={() => onOpen(snippet.id)}
      icon="text"
      title={snippet.title || preview}
      actions={[
        {label: t('snippets.edit'), icon: 'edit', onPress: () => onEdit(snippet)},
        movable && !first && {label: t('snippets.up'), icon: 'up', staysOpen: true, onPress: () => onMove(snippet.id, -1)},
        movable && !last && {label: t('snippets.down'), icon: 'down', staysOpen: true, onPress: () => onMove(snippet.id, 1)},
        {label: t('snippets.delete'), icon: 'trash', danger: true, onPress: () => onDelete(snippet.id)},
      ]}
    >
      {!!snippet.title && <Body style={styles.name}>{snippet.title}</Body>}
      <Body muted={!!snippet.title} numberOfLines={snippet.title ? 2 : 3}>{preview}</Body>
    </ListRow>
  );
});

export default function SnippetsScreen({top, onCopy, onEdit, onFill, notify}) {
  const t = useT();
  const page = usePageStyle();
  const {status, snippets} = useSnippets();
  const [query, setQuery] = useState('');
  const [openId, setOpenId] = useState('');
  const shown = searchSnippets(snippets, query);

  const change = useCallback(action => {
    action.catch(() => notify(t('snippets.changeFailed'), 'danger'));
  }, [notify, t]);
  const tap = useCallback(snippet => {
    if (wordsToFill(snippet.text).length) onFill(snippet);
    else onCopy(fillSnippet(snippet.text, {}, new Date()));
  }, [onCopy, onFill]);
  const open = useCallback(id => setOpenId(current => (current === id ? '' : id)), []);
  const move = useCallback((id, by) => change(moveSnippetBy(id, by)), [change]);
  const remove = useCallback(id => Alert.alert(t('snippets.deleteTitle'), t('snippets.deleteText'), [
    {text: t('common.cancel'), style: 'cancel'},
    {text: t('snippets.delete'), style: 'destructive', onPress: () => change(deleteSnippet(id))},
  ], {cancelable: true}), [change, t]);
  const clear = () => Alert.alert(t('snippets.clearTitle'), t('snippets.clearText'), [
    {text: t('common.cancel'), style: 'cancel'},
    {text: t('snippets.clear'), style: 'destructive', onPress: () => change(clearSnippets())},
  ], {cancelable: true});
  const add = () => {
    if (snippets.length >= MAX_SNIPPETS) notify(t('snippets.full', {max: MAX_SNIPPETS}), 'warn');
    else onEdit(null);
  };

  const empty = status === 'loading'
    ? <Bones count={4} label={t('start.loading')} />
    : status === 'unavailable'
      ? (
        <Nothing icon="lock" title={t('snippets.unavailableTitle')} text={t('snippets.unavailableText')}>
          <Button label={t('history.retry')} onPress={refreshSnippets} />
          <TextButton label={t('snippets.clear')} danger onPress={clear} />
        </Nothing>
      ) : (
        <Nothing
          icon={query ? 'search' : 'text'}
          title={t(query ? 'history.noMatchTitle' : 'snippets.emptyTitle')}
          text={t(query ? 'snippets.noMatchText' : 'snippets.emptyText')}
        />
      );

  return (
    <FlatList
      data={shown}
      keyExtractor={snippet => snippet.id}
      contentContainerStyle={page}
      keyboardShouldPersistTaps="handled"
      initialNumToRender={10}
      windowSize={5}
      ListHeaderComponent={
        <View>
          {top}
          <Small style={styles.note}>{t('snippets.private')}</Small>
          {status === 'ready' && <Button icon="plus" label={t('snippets.add')} onPress={add} />}
          {snippets.length > 0 && (
            <SearchField label={t('history.search')} clearLabel={t('history.clearSearch')} value={query} onChange={setQuery} />
          )}
        </View>
      }
      ListEmptyComponent={empty}
      ListFooterComponent={shown.length > 0 && !query
        ? <TextButton onWall label={t('snippets.clear')} danger onPress={clear} /> : null}
      renderItem={({item, index}) => (
        <Row
          snippet={item}
          open={item.id === openId}
          first={index === 0}
          last={index === shown.length - 1}
          movable={!query}
          onTap={tap}
          onOpen={open}
          onEdit={onEdit}
          onMove={move}
          onDelete={remove}
        />
      )}
    />
  );
}

// draft: {id, title, text, was: {title, text}}. It is kept outside the screen,
// so that a look at another tab loses nothing.
export function SnippetEditor({draft, back, onDone, notify}) {
  const t = useT();
  const theme = useTheme();
  const first = useSpokenFirst();
  const [title, setTitle] = useState(draft.title);
  const [text, setText] = useState(draft.text);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(''); // the text that says why
  const problem = snippetProblem({title, text});
  const changed = title !== draft.was.title || text !== draft.was.text;

  useEffect(() => { keepDraft({...draft, title, text}); }, [draft, title, text]);

  const leave = () => {
    const close = () => {
      keepDraft(null);
      onDone();
    };
    if (!changed) {
      close();
      return;
    }
    Alert.alert(t('snippets.leaveTitle'), t('snippets.leaveText'), [
      {text: t('snippets.stay'), style: 'cancel'},
      {text: t('snippets.leave'), style: 'destructive', onPress: close},
    ], {cancelable: true});
  };
  useEffect(() => {
    back.current = leave;
  });

  const save = async () => {
    setSaving(true);
    setFailed('');
    try {
      await saveSnippet({id: draft.id, title, text});
      keepDraft(null);
      notify(t('snippets.saved'), 'ok');
      onDone();
    } catch (error) {
      setSaving(false);
      if (error?.code === 'SNIPPETS_FULL') notify(t('snippets.full', {max: MAX_SNIPPETS}), 'warn');
      else setFailed(error?.code === 'SNIPPETS_KEY' ? 'snippets.noKey' : 'snippets.saveFailed');
    }
  };

  return (
    <Screen>
      <PageHeader title={t(draft.isNew ? 'snippets.newTitle' : 'snippets.editTitle')} view={first} onBack={leave} />
      <Field
        label={t('snippets.fieldTitle')}
        value={title}
        onChangeText={setTitle}
        error={problem === 'longTitle' ? t('snippets.titleTooLong', {max: MAX_TITLE}) : ''}
      />
      <Field
        tall
        label={t('snippets.fieldText')}
        value={text}
        onChangeText={setText}
        help={t('snippets.fieldHelp')}
        error={problem === 'long' ? t('snippets.tooLong', {count: lengthOf(text), max: MAX_TEXT}) : ''}
      />
      {lengthOf(text) > MAX_TEXT / 2 && problem !== 'long' && (
        <Small style={styles.gap}>{t('snippets.count', {count: lengthOf(text), max: MAX_TEXT})}</Small>
      )}
      {!!failed && <Body color={theme.danger} style={styles.gap} accessibilityLiveRegion="assertive">{t(failed)}</Body>}
      <Button kind="accent" label={t('snippets.save')} busy={saving} disabled={!!problem} onPress={save} />
      <Button label={t('common.cancel')} disabled={saving} onPress={leave} />
    </Screen>
  );
}

export function SnippetFiller({snippet, onCopy, onBack}) {
  const t = useT();
  const first = useSpokenFirst();
  // Kept only for as long as this page is open.
  const [values, setValues] = useState({});
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 10000);
    return () => clearInterval(timer);
  }, []);
  // Copied as it is shown.
  const result = fillSnippet(snippet.text, values, now);
  return (
    <Screen>
      <PageHeader title={snippet.title || t('snippets.fillTitle')} view={first} onBack={onBack} />
      {wordsToFill(snippet.text).map(word => (
        <Field
          key={word}
          label={word}
          value={values[word] ?? ''}
          onChangeText={value => setValues(current => ({...current, [word]: value}))}
        />
      ))}
      <Card title={t('snippets.result')}>
        <Body>{result}</Body>
        <Button kind="accent" label={t('snippets.copyResult')} disabled={!result.trim()} onPress={() => onCopy(result)} />
      </Card>
    </Screen>
  );
}

const styles = StyleSheet.create({
  name: {fontWeight: '600'},
  gap: {marginTop: 8},
  note: {marginTop: 10, marginHorizontal: 4},
});
