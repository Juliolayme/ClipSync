import {useState} from 'react';
import {ActivityIndicator, StyleSheet, View} from 'react-native';
import {Banner, Body, Button, Card, Heading, Screen, Small, TextButton} from '../components/ui';
import {CurrentTransfers, TransferList} from '../components/transfers';
import {splitTransfers} from '../FileSharingRules';
import {PAUSE_MINUTES} from '../Pause';
import {directStatus, syncDetail, syncState} from '../SyncStatus';
import {useLanguage, useT} from '../I18n';
import {useTheme} from '../theme';

const TONES = {
  connected: 'ok', connecting: 'warn', reconnecting: 'warn', signedOut: 'warn', starting: 'warn', stopping: 'warn', stopped: 'muted',
};

const noteOf = ({notes = {}}, language) => notes[language] || Object.values(notes)[0];

function Problem({message, onSignIn}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const detail = syncDetail(message);
  if (!detail) return null;
  if (!detail.technical) return <Body muted style={styles.gap}>{t(`sync.detail.${detail.kind}`)}</Body>;
  return (
    <Banner tone="warn">
      <Body>{t(`sync.detail.${detail.kind}`)}</Body>
      {['signInExpired', 'stranger', 'accountChanged', 'olderServer'].includes(detail.kind) && <TextButton label={t('sync.signInAgain')} onPress={onSignIn} />}
      <TextButton
        label={t('common.details')}
        icon={open ? 'down' : 'chevron'}
        accessibilityState={{expanded: open}}
        onPress={() => setOpen(value => !value)}
      />
      {open && <Small selectable>{detail.technical}</Small>}
    </Banner>
  );
}

function DirectConnections({message}) {
  const t = useT();
  const status = directStatus(message);
  if (!status) return null;
  return (
    <View style={styles.gap}>
      <Body muted>{t('sync.directPeers', {count: status.peers})}</Body>
      {!!status.loading && (
        <Body muted>{t(status.loading === 'files' ? 'sync.detail.loadingFiles' : 'sync.detail.loadingImage')}</Body>
      )}
      {!!status.sending && <Body muted>{t('sync.directSending', {progress: status.sending})}</Body>}
      {!!status.receiving && <Body muted>{t('sync.directReceiving', {progress: status.receiving})}</Body>}
    </View>
  );
}

// What came from other devices during the pause, for as long as nobody has seen it.
function Arrivals({pause}) {
  const t = useT();
  const {kept, lost} = pause;
  if (!kept && !lost) return null;
  return (
    <View accessibilityLiveRegion="polite" style={styles.gap}>
      {kept > 0 && <Body>{t('pause.kept', {count: kept})}</Body>}
      {lost > 0 && <Body>{t('pause.lost', {count: lost})}{pause.historyOff ? ` ${t('pause.lostOff')}` : ''}</Body>}
      <TextButton label={t(kept ? 'pause.show' : 'pause.seen')} onPress={kept ? pause.onShow : pause.onSeen} />
    </View>
  );
}

const timeLeft = ({open, lastMinute, minutes, until}, t) =>
  t(open ? 'pause.noEnd' : lastMinute ? 'pause.lastMinute' : 'pause.left', {count: minutes, time: until});

function PauseChoices({onStart}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const choose = minutes => {
    setOpen(false);
    onStart(minutes);
  };
  return (
    <View>
      <TextButton
        label={t('pause.action')}
        icon={open ? 'down' : 'chevron'}
        accessibilityState={{expanded: open}}
        onPress={() => setOpen(value => !value)}
      />
      {open && (
        <View>
          <Body muted>{t('pause.choose')}</Body>
          <View style={styles.choices}>
            {PAUSE_MINUTES.map(minutes => (
              <Button key={minutes} label={t('pause.minutes', {count: minutes})} onPress={() => choose(minutes)} />
            ))}
            <Button label={t('pause.open')} onPress={() => choose(0)} />
          </View>
        </View>
      )}
    </View>
  );
}

export default function HomeScreen({sync, onToggle, pause, heldBack, onSignIn, protection, sending, onSend, files, sharing, account, update}) {
  const t = useT();
  const {language} = useLanguage();
  const theme = useTheme();
  const state = syncState(sync);
  const running = sync.running === 'true';
  // Being signed out matters more: until the person signs in again, a pause changes nothing.
  const signedOut = state === 'signedOut';
  const paused = running && pause.paused && !sync.changing && !signedOut;
  const color = theme[paused ? 'warn' : TONES[state]];
  const text = {
    connected: 'sync.connectedText',
    connecting: 'sync.connectingText',
    reconnecting: 'sync.reconnectingText',
    stopped: 'sync.stoppedText',
    signedOut: '', // The words below say it all.
  }[state] ?? 'sync.changingText';

  const {earlier} = splitTransfers(sharing.transfers);

  return (
    <Screen>
      <Heading>ClipCascade</Heading>
      <Small>{t('sync.account', account)}</Small>

      <Card>
        <View style={styles.status} accessible accessibilityLiveRegion="polite">
          <View style={[styles.dot, {backgroundColor: color}]} />
          <Heading style={{color}}>{t(paused ? 'pause.on' : `sync.${state}`)}</Heading>
        </View>
        {paused && <Body>{timeLeft(pause, t)}</Body>}
        {paused && <Body muted>{t('pause.text')}</Body>}
        {(!!text || (paused && state === 'connected')) && <Body muted>{t(paused && state === 'connected' ? 'pause.linked' : text)}</Body>}
        {(!running || signedOut) && pause.paused && <Body>{t(pause.open ? 'pause.waitsOpen' : 'pause.waits', {time: pause.until})}</Body>}
        <Arrivals pause={pause} />
        <Problem message={sync.message} onSignIn={onSignIn} />
        {running && <DirectConnections message={sync.direct} />}
        {running && <Problem message={directStatus(sync.direct)?.problem} onSignIn={onSignIn} />}
        {!!protection.problem && (
          <Banner tone="warn">
            <Body>{t(protection.problem === 'changed' ? 'sync.detail.accountChanged' : 'sync.detail.olderServer')}</Body>
            <TextButton label={t('sync.signInAgain')} onPress={onSignIn} />
          </Banner>
        )}
        {running && protection.otherKey && <Banner tone="warn">{t('account.otherKey')}</Banner>}
        {protection.readable && <Body color={theme.warn} style={styles.gap}>{t('account.notEncrypted')}</Body>}
        {protection.onMove && <TextButton label={t('account.line')} icon="chevron" onPress={protection.onMove} />}
        {pause.paused && !signedOut && !protection.problem && <Button label={t('pause.resume')} onPress={pause.onResume} />}
        {/* Only one accent button: starting comes first, then sending. */}
        <Button
          kind={running ? 'plain' : 'accent'}
          label={sync.changing ? t('common.wait') : running ? t('sync.stop') : t('sync.start')}
          busy={sync.changing}
          onPress={onToggle}
        />
        {running && !pause.paused && !sync.changing && !signedOut && <PauseChoices onStart={pause.onStart} />}
      </Card>

      {/* Said once: a copy that the person's own setting kept here. */}
      {running && heldBack.kind && (
        <Banner title={t(`sensitive.kind.${heldBack.kind}`)}>
          <Body>{t('sensitive.notSentText')}</Body>
          <View style={styles.choices}>
            <TextButton label={t('sensitive.sendAnyway')} disabled={sending || state !== 'connected'} onPress={onSend} />
            <TextButton label={t('common.close')} onPress={heldBack.onClose} />
          </View>
        </Banner>
      )}

      <CurrentTransfers transfers={sharing.transfers} />

      {update.offered && (
        <Banner title={t('update.title', update)}>
          <Body>{t('update.text', update)}</Body>
          {!!noteOf(update, language) && <Body muted style={styles.gap}>{noteOf(update, language)}</Body>}
          <View style={styles.choices}>
            <TextButton label={t('update.open')} onPress={update.onOpen} />
            <TextButton label={t('update.later')} onPress={update.onLater} />
            <TextButton label={t('update.skip')} onPress={update.onSkip} />
          </View>
        </Banner>
      )}

      {files.visible && (
        <Card title={t('files.title')}>
          {files.available && <Body>{t('files.available', {count: files.count})}</Body>}
          {files.available && (
            <Button
              label={files.choosing ? t('files.choosing') : files.saving ? t('files.saving') : t('files.save')}
              busy={files.choosing || files.saving}
              onPress={files.onSave}
            />
          )}
          {files.saving && !files.available && <ActivityIndicator color={theme.link} style={styles.gap} />}
          {!!files.status && <Body muted style={styles.gap} accessibilityLiveRegion="polite">{files.status}</Body>}
        </Card>
      )}

      {running && (
        <Card title={t('send.title')}>
          <Body muted>{t('send.text')}</Body>
          <Button
            kind="accent"
            label={sending ? t('send.busy') : t('send.action')}
            busy={sending}
            disabled={state !== 'connected'}
            onPress={onSend}
          />
        </Card>
      )}

      {(sharing.available || earlier.length > 0) && (
        <Card title={t('share.homeTitle')}>
          {sharing.available && <Body muted>{t('share.homeText')}</Body>}
          {sharing.available && <Button label={t('share.title')} onPress={sharing.onOpen} />}
          {sharing.waiting}
          <TransferList transfers={earlier} />
        </Card>
      )}

      <Card title={t('send.hintTitle')}>
        <Body muted>{t('send.hintShare')}</Body>
        <Body muted style={styles.gap}>{t('send.hintSelect')}</Body>
        <Body muted style={styles.gap}>{t('send.hintTile')}</Body>
      </Card>
    </Screen>
  );
}

const styles = StyleSheet.create({
  status: {flexDirection: 'row', alignItems: 'center'},
  dot: {width: 10, height: 10, borderRadius: 5, marginRight: 8},
  gap: {marginTop: 8},
  choices: {flexDirection: 'row', flexWrap: 'wrap', columnGap: 12},
});
