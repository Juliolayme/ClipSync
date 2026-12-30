// The devices that are signed in, and signing single ones out. The phone shows
// them itself: after a sign-in with a QR code its browser is not signed in, and
// the person may never have typed the password.
import {useCallback, useEffect, useRef, useState} from 'react';
import {ActivityIndicator, Alert, AppState, Linking, StyleSheet, View} from 'react-native';
import {Banner, Body, Button, Card, Heading, IconButton, Screen, Small, TextButton} from '../components/ui';
import {deviceDetails, deviceName, listDevices, signOutDevice} from '../SignedInDevices';
import {useT} from '../I18n';
import {useTheme} from '../theme';

const SHOWN_AT_FIRST = 20;
const REFRESH_MS = 10000; // Also shows who connects and who goes.

function Device({device, now, busy, onSignOut}) {
  const t = useT();
  const theme = useTheme();
  const name = deviceName(device, t);
  return (
    <Card>
      <View accessible>
        <Body style={styles.name}>{name}</Body>
        {device.current && <Body color={theme.ok}>{t('devices.this')}</Body>}
        {deviceDetails(device, t, now).map(line => <Small key={line}>{line}</Small>)}
      </View>
      {!device.current && (
        <TextButton
          label={t('devices.signOut')}
          accessibilityLabel={t('devices.signOutNamed', {name})}
          danger
          disabled={busy}
          onPress={() => onSignOut(device, name)}
        />
      )}
    </Card>
  );
}

export default function DevicesScreen({server, fetchRequest, onSignIn, onBack}) {
  const t = useT();
  const theme = useTheme();
  const [devices, setDevices] = useState(null);
  const [problem, setProblem] = useState('');
  const [done, setDone] = useState('');
  const [busy, setBusy] = useState(false);
  const [showsAll, setShowsAll] = useState(false);
  const question = useRef(0);

  const refresh = useCallback(async () => {
    const current = ++question.current;
    const answer = await listDevices(fetchRequest, server);
    if (current !== question.current) return; // Asked again since, or the screen is gone.
    if (answer.devices) setDevices(answer.devices);
    // Without an answer the list may no longer be true.
    else setDevices(null);
    setProblem(answer.problem || '');
  }, [fetchRequest, server]);

  useEffect(() => {
    const questions = question;
    refresh();
    const again = () => { if (AppState.currentState === 'active') refresh(); };
    const timer = setInterval(again, REFRESH_MS);
    const state = AppState.addEventListener('change', again);
    return () => {
      questions.current += 1;
      clearInterval(timer);
      state.remove();
    };
  }, [refresh]);

  const signOut = async (id, text) => {
    setBusy(true);
    setDone('');
    question.current += 1; // An answer from before would show the device again.
    const {problem: failed} = await signOutDevice(fetchRequest, server, id);
    if (!failed) setDone(text);
    await refresh();
    if (failed) setProblem(failed);
    setBusy(false);
  };

  const confirm = (title, text, action, onPress) => Alert.alert(title, text, [
    {text: t('common.cancel'), style: 'cancel'},
    {text: action, style: 'destructive', onPress},
  ], {cancelable: true});

  const askOne = (device, name) => confirm(
    t('devices.ask', {name}), t('devices.askText'), t('devices.signOut'),
    () => signOut(device.id, t('devices.done', {name})));
  const askOthers = () => confirm(
    t('devices.askOthers'), t('devices.askOthersText'), t('devices.signOutOthers'),
    () => signOut(undefined, t('devices.doneOthers')));

  const now = Date.now();
  const shown = showsAll ? devices || [] : (devices || []).slice(0, SHOWN_AT_FIRST);
  return (
    <Screen>
      <View style={styles.header}>
        <IconButton icon="back" label={t('common.back')} color={theme.text} onPress={onBack} />
        <Heading style={styles.title}>{t('devices.title')}</Heading>
      </View>
      <Body muted style={styles.gap}>{t('devices.intro')}</Body>
      {!!done && (
        <Banner tone="ok" title={done}
          action={<TextButton label={t('devices.changePassword')} onPress={() => Linking.openURL(`${server}/`).catch(() => {})} />}>
          {t('devices.lost')}
        </Banner>
      )}
      {!!problem && (
        <Banner tone="danger" action={problem === 'signIn'
          ? <TextButton label={t('sync.signInAgain')} onPress={onSignIn} />
          : <TextButton label={t('devices.retry')} onPress={refresh} />}>
          {t(`devices.error.${problem}`)}
        </Banner>
      )}
      {!devices && !problem && (
        <View style={styles.loading} accessible accessibilityLabel={t('devices.loading')}>
          <ActivityIndicator color={theme.link} />
          <Body muted style={styles.loadingText}>{t('devices.loading')}</Body>
        </View>
      )}
      {shown.map(device => <Device key={device.id} device={device} now={now} busy={busy} onSignOut={askOne} />)}
      {shown.length < (devices?.length || 0) && (
        <TextButton label={t('devices.showAll', {total: devices.length})} onPress={() => setShowsAll(true)} />
      )}
      {devices?.length === 1 && <Body muted style={styles.gap}>{t('devices.alone')}</Body>}
      {devices?.length > 1 && (
        <Button kind="danger" label={t('devices.signOutOthers')} busy={busy} onPress={askOthers} style={styles.others} />
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: {flexDirection: 'row', alignItems: 'center', marginLeft: -12},
  title: {flex: 1},
  gap: {marginTop: 8},
  name: {fontWeight: '600'},
  loading: {flexDirection: 'row', alignItems: 'center', marginTop: 16},
  loadingText: {marginLeft: 8},
  others: {marginTop: 20},
});
