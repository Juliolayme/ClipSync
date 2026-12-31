// The Share tab while the server does not offer it: why, and what to do. The
// tab stays where it is, because a missing one looks like a missing feature.
import {useEffect, useState} from 'react';
import {ActivityIndicator, StyleSheet, View} from 'react-native';
import {Body, Button, Card, Heading, Screen} from '../components/ui';
import {useT} from '../I18n';
import {useTheme} from '../theme';

const PATIENCE_MS = 1000;

// `support` as in ShareSession.js. `silent`: the server gave no answer. `links`: the
// way to the links of the account, which the server can have without Share.
export default function ShareOffScreen({support, silent, links, onCheck}) {
  const t = useT();
  const theme = useTheme();
  const [checking, setChecking] = useState(false);
  const [patient, setPatient] = useState(true);

  // It may have been switched on since. Until the answer is there, the last one stays.
  useEffect(() => { onCheck(); }, [onCheck]);
  useEffect(() => {
    const timer = setTimeout(() => setPatient(false), PATIENCE_MS);
    return () => clearTimeout(timer);
  }, []);
  const check = async () => {
    setChecking(true);
    await onCheck();
    setChecking(false);
  };

  if (support === 'unknown' && !silent) {
    return (
      <Screen>
        {!patient && (
          <View accessibilityLiveRegion="polite" style={styles.waiting}>
            <ActivityIndicator color={theme.link} />
            <Body muted style={styles.waitingText}>{t('shareOff.asking')}</Body>
          </View>
        )}
      </Screen>
    );
  }
  const why = silent ? 'silent' : support;
  const steps = {off: ['offHome', 'offOther'], older: ['olderHome', 'olderOther']}[why] ?? [];
  return (
    <Screen>
      <Card>
        <Heading>{t(`shareOff.${why}Title`)}</Heading>
        <Body style={styles.gap} accessibilityLiveRegion="polite">{t(`shareOff.${why}Text`)}</Body>
        {steps.map((step, index) => (
          <View key={step} style={styles.step}>
            <Heading level="section">{t(index ? 'shareOff.others' : 'shareOff.home')}</Heading>
            <Body>{t(`shareOff.${step}`)}</Body>
          </View>
        ))}
        <Button kind="accent" label={t('shareOff.check')} busy={checking} onPress={check} style={styles.step} />
      </Card>
      {links}
    </Screen>
  );
}

const styles = StyleSheet.create({
  gap: {marginTop: 8},
  step: {marginTop: 16},
  waiting: {flexDirection: 'row', alignItems: 'center', minHeight: 48},
  waitingText: {flex: 1, marginLeft: 12},
});
