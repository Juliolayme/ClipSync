// The one-time setup for sending automatically from the background. It needs
// READ_LOGS, so it stays out of the main path, under Settings > Advanced.
import {useRef, useState} from 'react';
import {Alert, Linking, NativeModules, ScrollView, StyleSheet, Text, View} from 'react-native';
import Clipboard from '@react-native-clipboard/clipboard';
import {Banner, Body, Button, Card, Heading, IconButton, Screen, Small, TextButton} from '../components/ui';
import {useT} from '../I18n';
import {useTheme} from '../theme';

const STEPS = [
  ['guide.stepLogs', 'adb -d shell pm grant com.clipcascade android.permission.READ_LOGS'],
  ['guide.stepOverlay', 'adb -d shell appops set com.clipcascade SYSTEM_ALERT_WINDOW allow'],
  ['guide.stepRestart', 'adb -d shell am force-stop com.clipcascade'],
];

function Shizuku() {
  const t = useT();
  const [status, setStatus] = useState('');
  const [granting, setGranting] = useState(false);
  const [granted, setGranted] = useState(false);
  const pending = useRef(false);

  const run = async task => {
    if (pending.current) return;
    pending.current = true;
    setGranting(true);
    try {
      await task();
    } finally {
      pending.current = false;
      setGranting(false);
    }
  };

  const grant = () => run(async () => {
    setGranted(false);
    setStatus('guide.shizukuWaiting');
    try {
      const result = await NativeModules.ShizukuPermissions.grantPermissions();
      const complete = result.readLogs && result.overlay;
      setGranted(complete);
      setStatus(complete ? 'guide.shizukuGranted' : 'guide.shizukuMissing');
    } catch {
      setStatus('guide.shizukuFailed');
    }
  });

  const close = () => run(async () => {
    try {
      await NativeModules.ShizukuPermissions.forceStopApp();
    } catch {
      setStatus('guide.shizukuCloseFailed');
    }
  });

  const confirm = (title, text, action, onPress) => Alert.alert(title, text, [
    {text: t('common.cancel'), style: 'cancel'},
    {text: action, onPress},
  ]);

  return (
    <Card title={t('guide.shizukuTitle')}>
      <Body muted>{t('guide.shizukuText')}</Body>
      <TextButton
        label={t('guide.shizukuHelp')}
        onPress={() => Linking.openURL('https://shizuku.rikka.app/guide/setup/').catch(() => {})}
      />
      <Button
        label={granting ? t('guide.shizukuGranting') : t('guide.shizukuGrant')}
        busy={granting}
        onPress={() => confirm(
          t('guide.shizukuConfirmTitle'), t('guide.shizukuConfirmText'), t('guide.shizukuContinue'), grant)}
      />
      {!!status && <Body muted style={styles.gap} accessibilityLiveRegion="polite">{t(status)}</Body>}
      {granted && (
        <Button
          label={t('guide.shizukuClose')}
          busy={granting}
          onPress={() => confirm(
            t('guide.shizukuCloseTitle'), t('guide.shizukuCloseText'), t('guide.shizukuClose'), close)}
        />
      )}
    </Card>
  );
}

export default function BackgroundGuideScreen({onBack}) {
  const t = useT();
  const theme = useTheme();
  const [copied, setCopied] = useState('');
  return (
    <Screen>
      <View style={styles.header}>
        <IconButton icon="back" label={t('common.back')} color={theme.text} onPress={onBack} />
        <Heading style={styles.title}>{t('guide.title')}</Heading>
      </View>
      <Body muted style={styles.gap}>{t('guide.intro')}</Body>
      <Banner tone="warn">{t('guide.warning')}</Banner>
      <Card title={t('guide.adbTitle')}>
        <Body muted>{t('guide.adbText')}</Body>
        {STEPS.map(([step, command]) => (
          <View key={step} style={styles.step}>
            <Body>{t(step)}</Body>
            <Small>{t(`${step}Help`)}</Small>
            <ScrollView horizontal style={[styles.command, {backgroundColor: theme.inset, borderColor: theme.border}]}>
              <Text selectable style={[styles.commandText, {color: theme.text}]}>{command}</Text>
            </ScrollView>
            <TextButton
              label={copied === command ? t('guide.commandCopied') : t('guide.copyCommand')}
              accessibilityLabel={`${t('guide.copyCommand')}: ${t(step)}`}
              onPress={() => {
                Clipboard.setString(command);
                setCopied(command);
              }}
            />
          </View>
        ))}
      </Card>
      <Shizuku />
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: {flexDirection: 'row', alignItems: 'center', marginLeft: -12},
  title: {flex: 1},
  gap: {marginTop: 8},
  step: {marginTop: 16},
  command: {borderWidth: 1, borderRadius: 8, marginTop: 8},
  commandText: {fontSize: 12, lineHeight: 20, padding: 12, fontFamily: 'monospace'},
});
