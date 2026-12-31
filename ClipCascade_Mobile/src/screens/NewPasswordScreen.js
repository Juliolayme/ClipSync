// A new password for the account: to change to a key of its own, or because the
// server came back with an older key (docs/v1/KEYS.md, sections 6 and 8).
import {useEffect, useRef, useState} from 'react';
import {ActivityIndicator, NativeModules, StyleSheet, View} from 'react-native';
import {Banner, Body, Button, PageHeader, Screen, Small, TextButton} from '../components/ui';
import PasswordField from '../components/PasswordField';
import {isEasyToMistype} from '../AccountSignIn';
import {useT} from '../I18n';
import {useTheme} from '../theme';

const EMPTY = {current: '', next: '', repeated: ''};

// `replaced`: during a sign-in, where the present password has just been typed.
// onSubmit(fields) answers with {field, error}, {failure}, {unknown: true} or something else when it is done.
export default function NewPasswordScreen({replaced, making, onSubmit, onClose, failureText, back}) {
  const t = useT();
  const theme = useTheme();
  const [fields, setFields] = useState(EMPTY);
  const [visible, setVisible] = useState(false);
  const [made, setMade] = useState('');
  const [warned, setWarned] = useState(false);
  const [problem, setProblem] = useState(null);
  const [busy, setBusy] = useState(false);
  const nextRef = useRef(null);
  const repeatedRef = useRef(null);
  const open = useRef(true);
  useEffect(() => () => { open.current = false; }, []);
  const close = () => { if (!busy) onClose(); };
  // Android's own way back. Nothing is given up in the middle of it.
  useEffect(() => {
    back.current = close;
    return () => { back.current = null; };
  });

  const change = (field, value) => {
    setFields(before => ({...before, [field]: value}));
    if (problem) setProblem(null);
    if (field !== 'current') setMade('');
  };

  // Looked at when the person goes on to the next box, not with every letter.
  const look = async () => {
    const easy = await isEasyToMistype(fields.next, NativeModules.AccountKey).catch(() => false);
    if (open.current) setWarned(easy);
  };

  const generate = async () => {
    const password = await NativeModules.AccountKey.generate();
    if (!open.current) return;
    setFields(before => ({...before, next: password, repeated: password}));
    setMade(password);
    setVisible(true);
    setWarned(false);
    setProblem(null);
  };

  const submit = async () => {
    if (busy) return;
    setBusy(true);
    setProblem(null);
    look();
    let result;
    try {
      result = await onSubmit(fields);
    } catch {
      result = {failure: {reason: 'unknown'}};
    }
    if (!open.current) return;
    setBusy(false);
    setProblem(result?.field || result?.failure || result?.unknown ? result : null);
  };

  // What was sent may count already. Until that is known, another password must not take its place.
  const locked = busy || !!problem?.unknown;
  const field = (name, label, more) => (
    <PasswordField
      label={t(label)}
      value={fields[name]}
      onChangeText={value => change(name, value)}
      visible={visible}
      onVisible={setVisible}
      editable={!locked}
      error={problem?.field === name ? t(`newKey.error.${problem.error}`) : ''}
      returnKeyType="next"
      submitBehavior="submit"
      {...more}
    />
  );
  const text = problem?.unknown ? t('newKey.unknown') : problem?.failure ? failureText(problem.failure) : '';

  return (
    <Screen>
      <PageHeader title={t(replaced ? 'newKey.replacedTitle' : 'newKey.title')} onBack={close} />
      {replaced ? <Banner tone="warn">{t('newKey.replacedText')}</Banner> : <Body>{t('newKey.text')}</Body>}
      {!replaced && field('current', 'newKey.current', {onSubmitEditing: () => nextRef.current?.focus()})}
      {field('next', 'newKey.next', {inputRef: nextRef, onEndEditing: look, onSubmitEditing: () => repeatedRef.current?.focus()})}
      {warned && !made && <Small color={theme.warn} accessibilityLiveRegion="polite" style={styles.warning}>{t('newKey.warning')}</Small>}
      {field('repeated', 'newKey.repeated', {inputRef: repeatedRef, returnKeyType: 'go', submitBehavior: 'blurAndSubmit', onSubmitEditing: submit})}
      <TextButton label={t('newKey.make')} disabled={locked} onPress={generate} />
      {!!made && <Body accessibilityLiveRegion="polite">{t('newKey.made')}</Body>}
      {!!text && <Banner tone="danger">{text}</Banner>}
      {busy && making && (
        <View accessibilityLiveRegion="polite" style={styles.waiting}>
          <ActivityIndicator color={theme.link} />
          <Body muted style={styles.waitingText}>{t('newKey.making')}</Body>
        </View>
      )}
      <Button kind="accent" label={t(replaced ? 'newKey.replacedAction' : 'newKey.action')} busy={busy} onPress={submit} />
      <Button label={t(replaced ? 'common.cancel' : 'newKey.later')} disabled={busy} onPress={close} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  warning: {marginTop: 4},
  waiting: {flexDirection: 'row', alignItems: 'center', minHeight: 48, marginTop: 8},
  waitingText: {flex: 1, marginLeft: 12},
});
