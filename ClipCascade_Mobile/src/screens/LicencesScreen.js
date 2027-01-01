// What is inside the app, and the licences of all of it. The build writes the text, see scripts/licences.
// It is long, so it is cut into pieces and only those near the screen are drawn.
import {useEffect, useState} from 'react';
import {ActivityIndicator, FlatList, Linking, NativeModules, StyleSheet} from 'react-native';
import {Body, Heading, PageHeader, Small, TextButton, useSpokenFirst} from '../components/ui';
import {listStyle} from '../components/ListRow';
import {useT} from '../I18n';
import {useTheme} from '../theme';

const SOURCE = 'https://github.com/Juliolayme/ClipSync';
const LINES = 24; // in one piece, at most

// [{title}] and [{text}] in the order of the file. Nothing but the lines around the titles is left out.
export const pieces = text => {
  const found = [];
  text.split(/^={20,}$/m).forEach((part, index) => {
    const words = part.replace(/^\n+|\s+$/g, '');
    if (index % 2) {
      found.push({title: words.replace(/\n/g, ' ')});
      return;
    }
    let lines = [];
    const close = () => {
      if (lines.length) found.push({text: lines.join('\n')});
      lines = [];
    };
    for (const line of words ? words.split('\n') : []) {
      // Better between two paragraphs than in the middle of one.
      if (lines.length >= LINES || (!line && lines.length >= LINES / 2)) close();
      if (line || lines.length) lines.push(line);
    }
    close();
  });
  return found;
};

export default function LicencesScreen({onBack, notify}) {
  const t = useT();
  const theme = useTheme();
  const heading = useSpokenFirst();
  const [shown, setShown] = useState(null);
  const [source, setSource] = useState(SOURCE);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    NativeModules.AppTools.readLicences().then(text => {
      if (!active) return;
      setSource(text.match(/https:\/\/github\.com\/Juliolayme\/ClipSync\/tree\/[0-9a-f]{7,40}/)?.[0] ?? SOURCE);
      setShown(pieces(text));
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, []);

  return (
    <FlatList
      data={shown}
      keyExtractor={(piece, index) => String(index)}
      style={{backgroundColor: theme.bg}}
      contentContainerStyle={listStyle}
      initialNumToRender={8}
      maxToRenderPerBatch={12}
      windowSize={7}
      // The button for going back begins further out, and a tap counts only inside what is around it.
      ListHeaderComponentStyle={styles.top}
      ListHeaderComponent={
        <>
          <PageHeader title={t('licences.title')} view={heading} onBack={onBack} />
          <Body>{t('licences.intro')}</Body>
          <TextButton label={t('licences.source')} onPress={() => Linking.openURL(source).catch(() => notify(t('settings.openFailed'), 'info'))} />
          {failed && <Body>{t('licences.missing')}</Body>}
          {!shown && !failed && <ActivityIndicator style={styles.waiting} color={theme.link} />}
        </>
      }
      renderItem={({item}) => (item.title
        ? <Heading level="section" style={styles.title}>{item.title}</Heading>
        : <Small selectable style={styles.text}>{item.text}</Small>)}
    />
  );
}

const styles = StyleSheet.create({
  top: {marginHorizontal: -16, paddingHorizontal: 16},
  waiting: {marginTop: 24},
  title: {marginTop: 28, marginBottom: 4},
  text: {marginTop: 8},
});
