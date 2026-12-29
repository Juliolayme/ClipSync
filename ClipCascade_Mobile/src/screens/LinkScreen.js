// Signing in with a code from the computer, from the question to the end. It
// covers the whole app, because nothing else should happen meanwhile.
import {useRef} from 'react';
import {ActivityIndicator, StyleSheet, View} from 'react-native';
import {Banner, Body, Button, Card, Heading, Screen, Small} from '../components/ui';
import {linkEndKey} from '../LinkCode';
import {useT} from '../I18n';
import {useTheme} from '../theme';

// The app opens on top of a web page. The second half of a double tap there
// must not answer the question here.
const SETTLE_MS = 700;
const useSettled = action => {
  const since = useRef(Date.now());
  return () => { if (Date.now() - since.current >= SETTLE_MS) action(); };
};

function Address({url}) {
  return <Body selectable style={styles.address}>{url}</Body>;
}

function SignedIn({code, account, busy, onSignOut, onClose}) {
  const t = useT();
  const signOut = useSettled(onSignOut);
  return (
    <Screen>
      <Heading>{t('link.signedInTitle')}</Heading>
      <Body muted>{t('link.signedInText', account)}</Body>
      <Card title={t('link.codeFor')}>
        <Address url={code.addresses[0].url} />
      </Card>
      <Button kind="accent" label={t('link.keep')} onPress={onClose} />
      <Button label={t('link.signOut')} busy={busy} onPress={signOut} />
    </Screen>
  );
}

function Question({code, busy, onAgree, onClose}) {
  const t = useT();
  const agree = useSettled(onAgree);
  const [main, ...others] = code.addresses;
  return (
    <Screen>
      <Heading>{t('link.title')}</Heading>
      <Card title={t('link.server')}>
        <Address url={main.url} />
        {others.length > 0 && (
          <>
            <Small>{t('link.others')}</Small>
            {others.map(({url}) => <Address key={url} url={url} />)}
          </>
        )}
      </Card>
      <Banner tone="warn">{t('link.warning')}</Banner>
      <Button kind="accent" label={t('login.submit')} busy={busy} onPress={agree} />
      <Button label={t('common.cancel')} onPress={onClose} />
    </Screen>
  );
}

function Waiting({text}) {
  const theme = useTheme();
  return (
    <View accessibilityLiveRegion="polite" style={styles.waiting}>
      <ActivityIndicator color={theme.link} />
      <Body muted style={styles.waitingText}>{text}</Body>
    </View>
  );
}

function UnderWay({link, onClose}) {
  const t = useT();
  return (
    <Screen>
      {link.step === 'number' ? (
        <>
          <Heading>{t('link.numberTitle')}</Heading>
          <Card>
            <Body
              accessibilityLabel={link.number.split('').join(' ')}
              accessibilityLiveRegion="polite"
              style={styles.number}
            >
              {link.number}
            </Body>
          </Card>
          <Body style={styles.advice}>{t('link.numberText')}</Body>
          <Waiting text={t('link.waiting')} />
        </>
      ) : (
        <>
          <Heading>{t('login.submit')}</Heading>
          <Waiting text={t('link.connecting', {server: link.code.addresses[0].url})} />
        </>
      )}
      <Button label={t('common.cancel')} onPress={onClose} />
    </Screen>
  );
}

function Ended({reason, onClose}) {
  const t = useT();
  return (
    <Screen>
      <Heading>{t('link.endedTitle')}</Heading>
      <Banner tone="danger">{t(linkEndKey(reason))}</Banner>
      <Button kind="accent" label={t('common.close')} onPress={onClose} />
    </Screen>
  );
}

// link: {step: 'question' | 'connecting' | 'number' | 'ended', code, number, reason}
export default function LinkScreen({link, signedIn, account, busy, onAgree, onSignOut, onClose}) {
  if (link.step === 'ended') return <Ended reason={link.reason} onClose={onClose} />;
  if (link.step !== 'question') return <UnderWay link={link} onClose={onClose} />;
  return signedIn
    ? <SignedIn key={link.code.id} code={link.code} account={account} busy={busy} onSignOut={onSignOut} onClose={onClose} />
    : <Question key={link.code.id} code={link.code} busy={busy} onAgree={onAgree} onClose={onClose} />;
}

const styles = StyleSheet.create({
  address: {fontSize: 16, lineHeight: 24, fontWeight: '600'},
  number: {fontSize: 56, lineHeight: 72, fontWeight: '700', textAlign: 'center', letterSpacing: 8},
  advice: {marginTop: 12},
  waiting: {flexDirection: 'row', alignItems: 'center', minHeight: 48},
  waitingText: {flex: 1, marginLeft: 12},
});
