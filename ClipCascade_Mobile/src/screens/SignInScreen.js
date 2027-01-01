import {useRef, useState} from 'react';
import {Pressable, StyleSheet, View} from 'react-native';
import PasswordField from '../components/PasswordField';
import {Pane} from '../components/Glass';
import Icon from '../components/Icon';
import {Banner, Body, Button, Card, Field, Fill, Heading, Kind, Screen, Small, TextButton} from '../components/ui';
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
  // What went wrong stands right above the form. After a press of the button the page goes there.
  const view = useRef(null);
  const pressed = useRef(false);
  const submit = () => {
    pressed.current = true;
    onSubmit();
  };
  const showFailure = y => { if (pressed.current) view.current?.scrollTo({y}); };
  return (
    <Screen view={view}>
      <View style={styles.hello}>
        <Pane kind="accent" corner={25} style={styles.mark}><Icon name="logo" color={theme.onAccent} size={40} /></Pane>
        <Heading style={styles.middle}>{t('login.title')}</Heading>
        <Body muted style={styles.middle}>{t('login.intro')}</Body>
      </View>
      {onScan && (
        <Card title={t('login.codeTitle')}>
          <Body muted>{t('login.codeText')}</Body>
          <Button kind="accent" icon="scan" label={t('scan.action')} disabled={busy} onPress={onScan} />
        </Card>
      )}
      {failure && (
        <View key={failure.reason} onLayout={({nativeEvent}) => showFailure(nativeEvent.layout.y)}>
          <Banner tone="danger">
            <Body>{t(`login.error.${failure.reason}`, {minutes: failure.minutes})}</Body>
            {!!failure.technical && <Small selectable>{failure.technical}</Small>}
          </Banner>
        </View>
      )}
      <Card title={onScan ? t('login.formTitle') : null}>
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
          <View style={styles.nearby}>
            <Heading level="section">{t('login.found')}</Heading>
            {nearby.map(({name, url, known, filled}) => {
              const address = url.replace(/^http:\/\//, '');
              const title = name || t('login.foundUnnamed');
              // Not beside the name: a stranger's server can call itself "Home (you used it before)".
              const about = known ? t('login.foundKnown', {address}) : address;
              const words = (
                <>
                  <Kind icon={filled ? 'check' : 'computer'} color={theme.ok} tone={theme.found} />
                  <View style={styles.words}>
                    <Body style={styles.name}>{title}</Body>
                    <Small>{filled ? t('login.foundFilled', {address: about}) : about}</Small>
                  </View>
                </>
              );
              if (filled) return <View key={url} accessible style={styles.server}>{words}</View>;
              return (
                <Pressable
                  key={url}
                  accessibilityRole="button"
                  accessibilityLabel={t('login.foundUse', {name: title, address})}
                  android_ripple={{color: theme.hover}}
                  onPress={() => onChange('server_url', url)}
                  style={styles.server}
                >
                  <Fill color={theme.found} corner={RADIUS} />
                  {words}
                </Pressable>
              );
            })}
            <Small>{t('login.foundAdvice')}</Small>
          </View>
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
          onSubmitEditing={submit}
        />
        <Button
          kind={onScan ? 'plain' : 'accent'}
          label={busy ? t('login.busy') : t('login.submit')}
          busy={busy}
          onPress={submit}
        />
        {busy && making && <Body muted accessibilityLiveRegion="polite" style={styles.making}>{t('newKey.making')}</Body>}
      </Card>
      <TextButton
        onWall
        label={t('login.advanced')}
        icon={advanced ? 'down' : 'chevron'}
        onPress={() => setAdvanced(value => !value)}
        accessibilityState={{expanded: advanced}}
      />
      {advanced && (
        <>
          <Small style={styles.making}>{t('login.advancedHelp')}</Small>
          <SecuritySettings settings={settings} />
          <ClipboardSettings settings={settings} />
          <NotificationSettings settings={settings} />
          <BackgroundSettings settings={settings} />
        </>
      )}
      <TextButton onWall muted label={t('report.open')} icon="chevron" disabled={busy} onPress={onOpenReport} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  hello: {alignItems: 'center', gap: 4, paddingTop: 8},
  mark: {width: 76, height: 76, alignItems: 'center', justifyContent: 'center', marginBottom: 8},
  middle: {textAlign: 'center'},
  making: {marginTop: 8},
  nearby: {marginTop: 14, gap: 8},
  server: {
    flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 60, borderRadius: RADIUS, overflow: 'hidden', paddingHorizontal: 12, paddingVertical: 8,
  },
  words: {flex: 1},
  name: {fontWeight: '500'},
});
