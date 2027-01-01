// The text on a picture of the history. It is read on this phone, and nothing
// is copied before somebody has seen it and could correct it.
import {useEffect, useState} from 'react';
import {AccessibilityInfo, ActivityIndicator, Image, StyleSheet, View} from 'react-native';
import {Banner, Body, Button, Card, Field, PageHeader, Screen, useSpokenFirst} from '../components/ui';
import {usePrivateScreen} from '../components/history';
import {historyThumbnail, readPicture, stopReading} from '../ClipboardHistory';
import {useT} from '../I18n';
import {RADIUS, useTheme} from '../theme';

// What somebody corrected and then left with Back, until the app ends. Opening the same picture brings it back.
let corrected = {id: '', text: ''};

export default function ReadPictureScreen({entry, onCopy, onBack}) {
  const t = useT();
  const theme = useTheme();
  const first = useSpokenFirst();
  const [uri, setUri] = useState('');
  const [state, setState] = useState('reading');
  const [text, setText] = useState('');
  const [isSensitive, setSensitive] = useState(false);
  usePrivateScreen(isSensitive);

  useEffect(() => {
    let open = true;
    historyThumbnail(entry.id).then(value => { if (open) setUri(value); }, () => {});
    readPicture(entry.id).catch(() => ({state: 'failed', text: ''})).then(answer => {
      if (!open) return;
      const found = answer.state === 'done' && !!answer.text;
      setSensitive(!!answer.kind);
      setText(found && corrected.id === entry.id ? corrected.text : answer.text);
      setState(answer.state === 'done' && !found ? 'nothing' : answer.state);
      if (found) AccessibilityInfo.announceForAccessibility(t('read.found'));
    });
    return () => {
      open = false;
      stopReading();
    };
  }, [entry.id, t]);

  const correct = value => {
    corrected = {id: entry.id, text: value};
    setText(value);
  };

  return (
    <Screen>
      <PageHeader title={t('read.title')} view={first} onBack={onBack} />
      {!!uri && (
        <Image source={{uri}} style={[styles.picture, {backgroundColor: theme.inset, borderColor: theme.border}]}
          resizeMode="contain" accessible={false} />
      )}
      {state === 'reading' ? (
        <Card>
          <View style={styles.reading} accessibilityLiveRegion="polite">
            <ActivityIndicator color={theme.link} />
            <Body style={styles.readingText}>{t('read.working')}</Body>
          </View>
          <Button label={t('read.stop')} onPress={onBack} />
        </Card>
      ) : state === 'done' ? (
        <>
          {/* Above the text, which can be longer than the screen. */}
          <Body muted style={styles.check}>{t('read.check')}</Body>
          <Button kind="accent" label={t('read.copy')} disabled={!text.trim()} onPress={() => onCopy(text)} />
          <Field label={t('read.found')} value={text} onChangeText={correct} tall autoCorrect={false} spellCheck={false} />
        </>
      ) : (
        <Banner tone={state === 'nothing' ? 'info' : 'warn'}>{t(`read.${state === 'stopped' ? 'failed' : state}`)}</Banner>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  picture: {width: '100%', height: 200, borderWidth: 1, borderRadius: RADIUS},
  check: {marginTop: 12},
  reading: {flexDirection: 'row', alignItems: 'center'},
  readingText: {flex: 1, marginLeft: 12},
});
