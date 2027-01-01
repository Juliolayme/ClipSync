import {useRef, useState} from 'react';
import {Pressable, StyleSheet, View} from 'react-native';
import PasswordField from '../components/PasswordField';
import {Banner, Body, Button, Card, Field, Heading, Screen, Small, TextButton} from '../components/ui';
import {
  BackgroundSettings, ClipboardSettings, NotificationSettings, SecuritySettings,
} from '../components/settings';
import {useT} from '../I18n';
import {RADIUS, useTheme} from '../theme';

// onScan is missing where there is no camera.
export default function SignInScreen({
  form, onChange, password, onPassword, remembered, busy, making, failure, onSubmit, onScan, onOpenReport, settings, nearby = [],
}) {
  const t = useT();
  const theme = useTheme();
  const [advanced, setAdvanced] = useState(false);
  const [visible, setVisible] = useState(false);
  const passwordRef = useRef(null);
  const usernameRef = useRef(null);

  const missing = failure?.reason === 'missing';
  return (
    <Screen>
      <Heading>{t('login.title')}</Heading>
      <Body muted>{t('login.intro')}</Body>
      {onScan && (
        <>
          <Card title={t('login.codeTitle')}>
            <Body muted>{t('login.codeText')}</Body>
            <Button kind="accent" label={t('scan.action')} disabled={busy} onPress={onScan} />
          </Card>
          <Heading level="section" style={styles.form}>{t('login.formTitle')}</Heading>
        </>
      )}
      <Field
        label={t('login.server')}
        help={t('login.serverHelp')}
        value={form.server_url}
        onChangeText={value => onChange('server_url', value.trim())}
        editable={!busy}
        error={missing && !form.server_url ? t('login.error.missing') : ''}
        placeholder="192.168.1.10:8080"
        keyboardType="url"
        autoCapitalize="none"
        autoCorrect={false}
        returnKeyType="next"
        submitBehavior="submit"
        onSubmitEditing={() => usernameRef.current?.focus()}
      />
      {nearby.length > 0 && !busy && (
        <Card title={t('login.found')}>
          {nearby.map(({name, url, known, filled}) => {
            const address = url.replace(/^http:\/\//, '');
            const title = name || t('login.foundUnnamed');
            // Not beside the name: a stranger's server can call itself "Home (you used it before)".
            const about = known ? t('login.foundKnown', {address}) : address;
            if (filled) {
              return (
                <View key={url} accessible style={styles.filled}>
                  <Body>{title}</Body>
                  <Small>{t('login.foundFilled', {address: about})}</Small>
                </View>
              );
            }
            return (
              <Pressable
                key={url}
                accessibilityRole="button"
                accessibilityLabel={t('login.foundUse', {name: title, address})}
                android_ripple={{color: theme.hover}}
                onPress={() => onChange('server_url', url)}
                style={[styles.server, {borderColor: theme.border}]}
              >
                <Body>{title}</Body>
                <Small>{about}</Small>
              </Pressable>
            );
          })}
          <Small>{t('login.foundAdvice')}</Small>
        </Card>
      )}
      <Field
        inputRef={usernameRef}
        label={t('login.username')}
        value={form.username}
        onChangeText={value => onChange('username', value)}
        editable={!busy}
        autoCapitalize="none"
        autoCorrect={false}
        autoComplete="username"
        returnKeyType="next"
        submitBehavior="submit"
        onSubmitEditing={() => passwordRef.current?.focus()}
      />
      <PasswordField
        inputRef={passwordRef}
        label={t('login.password')}
        value={password}
        onChangeText={onPassword}
        visible={visible}
        onVisible={setVisible}
        editable={!busy}
        placeholder={remembered ? t('login.remembered') : undefined}
        returnKeyType="go"
        onSubmitEditing={onSubmit}
      />
      {failure && (
        <Banner tone="danger">
          <Body>{t(`login.error.${failure.reason}`, {minutes: failure.minutes})}</Body>
          {!!failure.technical && <Small selectable>{failure.technical}</Small>}
        </Banner>
      )}
      <Button
        kind={onScan ? 'plain' : 'accent'}
        label={busy ? t('login.busy') : t('login.submit')}
        busy={busy}
        onPress={onSubmit}
      />
      {busy && making && <Body muted accessibilityLiveRegion="polite" style={styles.making}>{t('newKey.making')}</Body>}
      <TextButton
        label={t('login.advanced')}
        icon={advanced ? 'down' : 'chevron'}
        onPress={() => setAdvanced(value => !value)}
        accessibilityState={{expanded: advanced}}
      />
      {advanced && (
        <>
          <Small>{t('login.advancedHelp')}</Small>
          <SecuritySettings settings={settings} />
          <ClipboardSettings settings={settings} />
          <NotificationSettings settings={settings} />
          <BackgroundSettings settings={settings} />
        </>
      )}
      <TextButton label={t('report.open')} icon="chevron" disabled={busy} onPress={onOpenReport} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  form: {marginTop: 20},
  making: {marginTop: 8},
  filled: {minHeight: 48, justifyContent: 'center', paddingVertical: 8, marginBottom: 8},
  server: {minHeight: 48, justifyContent: 'center', borderWidth: 1, borderRadius: RADIUS, paddingHorizontal: 12, paddingVertical: 8, marginBottom: 8},
});
