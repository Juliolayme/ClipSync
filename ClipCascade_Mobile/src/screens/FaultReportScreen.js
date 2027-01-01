// The file for reporting a fault, docs/v1/GROUP5.md, section 4. All of it is on the screen
// before anything leaves the app.
import {useEffect, useState} from 'react';
import {Platform, StyleSheet} from 'react-native';
import {errorCodes, isErrorWithCode} from '@react-native-documents/picker';
import {Banner, Body, Bones, Button, Card, PageHeader, Screen, Small, useSpokenFirst} from '../components/ui';
import {makeReport, saveReport, shareReport} from '../FaultReport';
import {useLanguage, useT} from '../I18n';

export default function FaultReportScreen({server, onBack, notify}) {
  const t = useT();
  const language = useLanguage();
  const heading = useSpokenFirst();
  const [text, setText] = useState('');
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    makeReport(t, {...language, server}).then(report => { if (active) setText(report); }, () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [t, language, server]);

  const give = async (action, done) => {
    setBusy(true);
    try {
      await action();
      if (done) notify(t(done), 'ok');
    } catch (error) {
      if (!isErrorWithCode(error) || error.code !== errorCodes.OPERATION_CANCELED) notify(t('report.failed'), 'danger');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Screen>
      <PageHeader title={t('report.title')} view={heading} onBack={onBack} />
      <Body>{t('report.intro')}</Body>
      <Body muted style={styles.gap}>{t('report.never')}</Body>
      {failed && <Banner tone="danger">{t('report.failed')}</Banner>}
      {!text && !failed && <Bones count={3} label={t('start.loading')} />}
      {!!text && (
        <>
          <Button kind="accent" icon="share" label={t('report.share')} disabled={busy} onPress={() => give(() => shareReport(text, `ClipCascade, ${t('report.title')}`))} />
          <Button icon="down" label={t('report.save')} disabled={busy} onPress={() => give(() => saveReport(text), 'report.saved')} />
          <Card title={t('report.all')}>
            <Small selectable style={styles.text}>{text}</Small>
          </Card>
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  gap: {marginTop: 8},
  text: {fontFamily: Platform.OS === 'ios' ? 'Menlo' : 'monospace'},
});
