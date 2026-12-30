// Shows what a link would look like without the parts that only follow people
// around. Nothing is copied before somebody has seen it.
import {StyleSheet} from 'react-native';
import {Banner, Body, Button, Card, PageHeader, Screen, useSpokenFirst} from '../components/ui';
import {cleanLink} from '../LinkCleaner';
import {useT} from '../I18n';

export default function CleanLinkScreen({link, onCopy, onBack}) {
  const t = useT();
  const first = useSpokenFirst();
  const {result, before, after, removed} = cleanLink(link);
  return (
    <Screen>
      <PageHeader title={t('clean.title')} view={first} onBack={onBack} />
      {result === 'clean'
        ? <Body muted>{t('clean.intro')}</Body>
        : <Banner tone="info">{t(result === 'signed' ? 'clean.signed' : 'clean.nothing')}</Banner>}
      <Card title={t('clean.before')}><Body selectable>{before}</Body></Card>
      {result === 'clean' && (
        <>
          <Card title={t('clean.removed')}>
            {removed.map((part, index) => <Body key={index} muted selectable style={index > 0 && styles.gap}>{part}</Body>)}
          </Card>
          <Card title={t('clean.after')}>
            <Body selectable>{after}</Body>
            <Button kind="accent" label={t('clean.copy')} onPress={() => onCopy(after)} />
          </Card>
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({gap: {marginTop: 4}});
