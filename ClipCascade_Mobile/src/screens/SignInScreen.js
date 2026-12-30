import {useEffect, useRef, useState} from 'react';
import {NativeModules, Pressable, StyleSheet, findNodeHandle} from 'react-native';
import {Banner, Body, Button, Card, Field, Heading, IconButton, Screen, Small, TextButton} from '../components/ui';
import {
  BackgroundSettings, ClipboardSettings, NotificationSettings, SecuritySettings,
} from '../components/settings';
import {useT} from '../I18n';
import {RADIUS, useTheme} from '../theme';

// onScan is missing where there is no camera.
export default function SignInScreen({
  form, onChange, password, onPassword, remembered, busy, failure, onSubmit, onScan, settings, nearby = [],
}) {
  const t = useT();
  const theme = useTheme();
  const [advanced, setAdvanced] = useState(false);
  const [visible, setVisible] = useState(false);
  const passwordRef = useRef(null);
  const usernameRef = useRef(null);

  // The native side masks the last typed letter too and keeps the keyboard
  // from learning the password, whether it is shown or hidden.
  const applyVisibility = () => {
    const tag = findNodeHandle(passwordRef.current);
    if (tag != null) {
      NativeModules.NativeBridgeModule.setPasswordVisibility(tag, visible).catch(() => {});
    }
  };
  useEffect(applyVisibility, [visible]);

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
          {nearby.map(({name, url, known}) => {
            const address = url.replace(/^http:\/\//, '');
            const title = name || t('login.foundUnnamed');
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
                {/* Not beside the name: a stranger's server can call itself "Home (you used it before)". */}
                <Small>{known ? t('login.foundKnown', {address}) : address}</Small>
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
      <Field
        inputRef={passwordRef}
        label={t('login.password')}
        value={password}
        onChangeText={onPassword}
        onLayout={applyVisibility}
        editable={!busy}
        placeholder={remembered ? t('login.remembered') : undefined}
        // Keep password keyboard semantics even when native code reveals the text.
        secureTextEntry
        autoCapitalize="none"
        autoCorrect={false}
        spellCheck={false}
        autoComplete="off"
        importantForAutofill="no"
        returnKeyType="go"
        onSubmitEditing={onSubmit}
        trailing={
          <IconButton
            icon={visible ? 'hide' : 'show'}
            label={visible ? t('login.hide') : t('login.show')}
            onPress={() => setVisible(value => !value)}
          />
        }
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
    </Screen>
  );
}

const styles = StyleSheet.create({
  form: {marginTop: 20},
  server: {minHeight: 48, justifyContent: 'center', borderWidth: 1, borderRadius: RADIUS, paddingHorizontal: 12, paddingVertical: 8, marginBottom: 8},
});
