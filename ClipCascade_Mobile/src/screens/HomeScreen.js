// The first tab: one state, one thing to do, and what belongs to it.
import {useEffect, useRef, useState} from 'react';
import {ActivityIndicator, Animated, AppState, Easing, Pressable, StyleSheet, useWindowDimensions, View} from 'react-native';
import {Pane} from '../components/Glass';
import Icon from '../components/Icon';
import {Sheet, SheetActions} from '../components/Sheet';
import {
  Banner, BigButton, Body, Bones, Button, Card, Group, Heading, RowBlock, Screen, Small, TextButton,
} from '../components/ui';
import {CurrentTransfers, TransferList} from '../components/transfers';
import {Facts, Words, useCopyAgain} from './HistoryScreen';
import {useHistory} from '../ClipboardHistory';
import {devicesState, splitTransfers} from '../FileSharingRules';
import {useStill} from '../Look';
import {PAUSE_MINUTES} from '../Pause';
import {directStatus, syncDetail, syncState} from '../SyncStatus';
import {useLanguage, useT} from '../I18n';
import {SHAPE, useTheme} from '../theme';

const LATEST = 2;
// The colour and the picture of each state.
const TONES = {
  connected: ['ok', 'sync'], connecting: ['warn', 'sync'], reconnecting: ['warn', 'offline'], signedOut: ['warn', 'lock'],
  starting: ['warn', 'sync'], stopping: ['warn', 'sync'], stopped: ['muted', 'stop'], paused: ['muted', 'pause'],
};

// What only a new sign-in helps against.
const SIGN_IN_AGAIN = ['signInExpired', 'stranger', 'accountChanged', 'olderServer'];
const needsSignIn = message => SIGN_IN_AGAIN.includes(syncDetail(message)?.kind);

const noteOf = ({notes = {}}, language) => notes[language] || Object.values(notes)[0];

function Problem({message, second, onSignIn}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const detail = syncDetail(message);
  if (!detail) return null;
  if (!detail.technical) return <Body muted style={[styles.gap, styles.middle]}>{t(`sync.detail.${detail.kind}`)}</Body>;
  return (
    <Banner tone="warn">
      <Body>{t(`sync.detail.${detail.kind}`)}</Body>
      {needsSignIn(message) && <Button kind={second ? 'plain' : 'accent'} label={t('sync.signInAgain')} onPress={onSignIn} />}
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
      <Body muted style={styles.middle}>{t('sync.directPeers', {count: status.peers})}</Body>
      {!!status.loading && (
        <Body muted style={styles.middle}>{t(status.loading === 'files' ? 'sync.detail.loadingFiles' : 'sync.detail.loadingImage')}</Body>
      )}
      {!!status.sending && <Body muted style={styles.middle}>{t('sync.directSending', {progress: status.sending})}</Body>}
      {!!status.receiving && <Body muted style={styles.middle}>{t('sync.directReceiving', {progress: status.receiving})}</Body>}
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
      {kept > 0 && <Body style={styles.middle}>{t('pause.kept', {count: kept})}</Body>}
      {lost > 0 && <Body style={styles.middle}>{t('pause.lost', {count: lost})}{pause.historyOff ? ` ${t('pause.lostOff')}` : ''}</Body>}
      <TextButton label={t(kept ? 'pause.show' : 'pause.seen')} onPress={kept ? pause.onShow : pause.onSeen} style={styles.stop} />
    </View>
  );
}

const timeLeft = ({open, lastMinute, minutes, until}, t) =>
  t(open ? 'pause.noEnd' : lastMinute ? 'pause.lastMinute' : 'pause.left', {count: minutes, time: until});

function PauseChoices({onStart}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const opener = useRef(null);
  const close = () => setOpen(false);
  return (
    <>
      <Button
        view={opener}
        icon="pause"
        label={t('pause.action')}
        accessibilityState={{expanded: open}}
        onPress={() => setOpen(true)}
      />
      {open && (
        <Sheet title={t('pause.choose')} opener={opener} onClose={close}>
          <SheetActions
            onClose={close}
            actions={[
              ...PAUSE_MINUTES.map(minutes => ({label: t('pause.minutes', {count: minutes}), icon: 'pause', onPress: () => onStart(minutes)})),
              {label: t('pause.open'), icon: 'pause', onPress: () => onStart(0)},
            ]}
          />
        </Sheet>
      )}
    </>
  );
}

let hasBeaten = false; // since the phone got connected, and not again each time somebody comes back to this tab

// The state as a picture. Two rings run outwards when the phone gets connected, and then it
// rests: something that moves for ever would also keep the glass of the tabs busy.
function Orb({tone, icon, beats}) {
  const theme = useTheme();
  const still = useStill();
  const wave = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    if (!beats) hasBeaten = false;
    if (!beats || hasBeaten || still || AppState.currentState === 'background') return undefined;
    hasBeaten = true;
    const run = Animated.loop(
      Animated.timing(wave, {toValue: 1, duration: 1800, easing: Easing.out(Easing.quad), useNativeDriver: true}), {iterations: 2});
    wave.setValue(0);
    run.start();
    return () => run.stop();
  }, [beats, still, wave]);
  const color = theme[tone];
  const size = wave.interpolate({inputRange: [0, 1], outputRange: [0.78, 1]});
  return (
    <View style={styles.orb} importantForAccessibility="no-hide-descendants">
      <Animated.View style={[styles.ring, styles.outer, {borderColor: color, transform: [{scale: size}]}]} />
      <View style={[styles.ring, {borderColor: color}]} />
      <Pane kind="ball" corner={SHAPE.round} tone={color} style={styles.ball}><Icon name={icon} color={color} size={44} /></Pane>
    </View>
  );
}

const KINDS = {windows: 'computer', mac: 'computer', linux: 'computer', android: 'phone'};

// The person's other devices that are connected now.
function Devices({sharing, onAll}) {
  const t = useT();
  const theme = useTheme();
  const state = devicesState(sharing);
  return (
    <>
      <View style={styles.head}>
        <Heading level="section" style={styles.headTitle}>{t('home.devices')}</Heading>
        <TextButton label={t('home.allDevices')} accessibilityLabel={`${t('home.allDevices')}: ${t('devices.title')}`} icon="chevron" onPress={onAll} />
      </View>
      {state === 'sync' ? <Bones count={1} label={t('share.connecting')} /> : state === 'alone' ? (
        <Pane style={styles.alone}><Body muted>{t('home.alone')}</Body></Pane>
      ) : (
        <Group>
          {sharing.devices.map(({id, name, kind}) => (
            <RowBlock key={id} accessible icon={KINDS[kind] ?? 'computer'} label={name || t('share.unnamed')}>
              <View style={styles.live}>
                <View style={[styles.dot, {backgroundColor: theme.ok}]} />
                <Small>{t('home.deviceOn')}</Small>
              </View>
            </RowBlock>
          ))}
        </Group>
      )}
    </>
  );
}

// The latest copies, to get one back without a look at the history.
function Latest({notify, resend, onAll}) {
  const t = useT();
  const theme = useTheme();
  const {entries} = useHistory();
  const [copiedId, copy] = useCopyAgain(notify, resend);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => { setNow(Date.now()); }, [entries]);
  const latest = entries.filter(({pinned}) => !pinned).slice(0, LATEST);
  if (!latest.length) return null;
  return (
    <>
      <View style={styles.head}>
        <Heading level="section" style={styles.headTitle}>{t('home.latest')}</Heading>
        <TextButton label={t('pause.show')} icon="chevron" onPress={onAll} />
      </View>
      {latest.map(entry => (
        <Pane key={entry.id} style={styles.copy}>
          <Pressable
            accessibilityRole="button"
            accessibilityHint={t('history.copy')}
            android_ripple={{color: theme.hover}}
            onPress={() => copy(entry)}
            style={styles.copyRow}
          >
            <Words entry={entry} copied={entry.id === copiedId}>
              <Facts entry={entry} now={now} copied={entry.id === copiedId} />
            </Words>
          </Pressable>
        </Pane>
      ))}
    </>
  );
}

function OtherApps() {
  const t = useT();
  const [open, setOpen] = useState(false);
  const opener = useRef(null);
  return (
    <>
      <TextButton
        view={opener}
        label={t('send.hintTitle')}
        icon="chevron"
        accessibilityState={{expanded: open}}
        onPress={() => setOpen(true)}
        onWall
      />
      {open && (
        <Sheet title={t('send.hintTitle')} opener={opener} onClose={() => setOpen(false)}>
          <RowBlock icon="share"><Body>{t('send.hintShare')}</Body></RowBlock>
          <RowBlock icon="text"><Body>{t('send.hintSelect')}</Body></RowBlock>
          <RowBlock icon="send"><Body>{t('send.hintTile')}</Body></RowBlock>
        </Sheet>
      )}
    </>
  );
}

export default function HomeScreen({
  sync, onToggle, pause, heldBack, onSignIn, protection, sending, onSend, files, sharing, account, update, notify, resend, onHistory, onDevices,
}) {
  const t = useT();
  const {language} = useLanguage();
  const theme = useTheme();
  const {fontScale} = useWindowDimensions();
  const state = syncState(sync);
  const running = sync.running === 'true';
  // Being signed out matters more: until the person signs in again, a pause changes nothing.
  const signedOut = state === 'signedOut';
  const paused = running && pause.paused && !sync.changing && !signedOut;
  const [tone, icon] = TONES[paused ? 'paused' : state];
  const text = {
    connected: 'sync.connectedText',
    connecting: 'sync.connectingText',
    reconnecting: 'sync.reconnectingText',
    stopped: 'sync.stoppedText',
    signedOut: '', // The words below say it all.
  }[state] ?? 'sync.changingText';
  const mayResume = pause.paused && !signedOut && !protection.problem;

  const {earlier} = splitTransfers(sharing.transfers);
  const mustSignIn = signedOut || !!protection.problem;
  const asksSignIn = mustSignIn || needsSignIn(sync.message) || (running && needsSignIn(directStatus(sync.direct)?.problem));
  const onTheWay = (
    <>
      <CurrentTransfers transfers={sharing.transfers} />
      {files.visible && (
        <Card title={t('files.title')}>
          {files.available && <Body>{t('files.available', {count: files.count})}</Body>}
          {files.available && (
            <Button
              icon="down"
              label={files.choosing ? t('files.choosing') : files.saving ? t('files.saving') : t('files.save')}
              busy={files.choosing || files.saving}
              onPress={files.onSave}
            />
          )}
          {files.saving && !files.available && <ActivityIndicator color={theme.link} style={styles.gap} />}
          {!!files.status && <Body muted style={styles.gap} accessibilityLiveRegion="polite">{files.status}</Body>}
        </Card>
      )}
    </>
  );

  return (
    <Screen>
      <Heading>{t('tab.home')}</Heading>
      <Small>{t('sync.account', account)}</Small>

      {/* What is on its way or waits for an answer comes first, so that nobody has to look for it. Only
          signing in again matters more. */}
      {!mustSignIn && onTheWay}

      <Pane corner={32} style={styles.hero}>
        <Orb tone={tone} icon={icon} beats={state === 'connected' && !paused} />
        <View accessible accessibilityLiveRegion="polite">
          <Heading level="page" style={styles.middle}>{t(paused ? 'pause.on' : `sync.${state}`)}</Heading>
        </View>
        {paused && <Body style={styles.middle}>{timeLeft(pause, t)}</Body>}
        {paused && <Body muted style={styles.middle}>{t('pause.text')}</Body>}
        {(!!text || (paused && state === 'connected')) && (
          <Body muted style={styles.middle}>{t(paused && state === 'connected' ? 'pause.linked' : text)}</Body>
        )}
        {(!running || signedOut) && pause.paused && (
          <Body style={styles.middle}>{t(pause.open ? 'pause.waitsOpen' : 'pause.waits', {time: pause.until})}</Body>
        )}
        <View style={styles.wide}>
          <Arrivals pause={pause} />
          <Problem message={sync.message} second={!!protection.problem} onSignIn={onSignIn} />
          {running && <DirectConnections message={sync.direct} />}
          {running && <Problem message={directStatus(sync.direct)?.problem} second={needsSignIn(sync.message)} onSignIn={onSignIn} />}
          {!!protection.problem && (
            <Banner tone="warn">
              <Body>{t(protection.problem === 'changed' ? 'sync.detail.accountChanged' : 'sync.detail.olderServer')}</Body>
              <Button kind="accent" label={t('sync.signInAgain')} onPress={onSignIn} />
            </Banner>
          )}
          {running && protection.otherKey && <Banner tone="warn">{t('account.otherKey')}</Banner>}
          {protection.readable && <Banner tone="warn">{t('account.notEncrypted')}</Banner>}
        </View>
        {/* Only one accent button: signing in again comes first, then starting, going on after a pause, sending. */}
        <View style={[styles.wide, styles.buttons, {alignItems: fontScale > 1.3 ? 'stretch' : 'center'}]}>
          {mayResume && <Button kind={running && !asksSignIn ? 'accent' : 'plain'} icon="play" label={t('pause.resume')} onPress={pause.onResume} />}
          {running && !pause.paused && !sync.changing && !signedOut && <PauseChoices onStart={pause.onStart} />}
          {running && !sync.changing ? (
            <TextButton label={t('sync.stop')} muted onPress={onToggle} style={styles.stop} />
          ) : (
            <Button
              kind={asksSignIn ? 'plain' : 'accent'}
              icon="play"
              label={sync.changing ? t('common.wait') : t('sync.start')}
              busy={sync.changing}
              onPress={onToggle}
            />
          )}
        </View>
        {protection.onMove && <TextButton label={t('account.line')} icon="chevron" onPress={protection.onMove} style={styles.stop} />}
      </Pane>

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

      {mustSignIn && onTheWay}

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

      {running && (
        <BigButton
          accent={!mayResume && !sync.changing && !asksSignIn}
          icon="send"
          label={sending ? t('send.busy') : t('send.action')}
          help={t('home.sendHelp')}
          busy={sending}
          disabled={state !== 'connected'}
          onPress={onSend}
        />
      )}
      {sharing.available && <BigButton icon="file" label={t('share.title')} help={t('share.homeText')} onPress={sharing.onOpen} />}
      {sharing.waiting}
      {earlier.length > 0 && (
        <Card title={t('share.homeTitle')}>
          <TransferList transfers={earlier} />
        </Card>
      )}

      {/* In direct mode an older device is connected without being in this list. */}
      {sharing.available && (sharing.all.devices.length > 0 || !directStatus(sync.direct)?.peers) && <Devices sharing={sharing.all} onAll={onDevices} />}
      <Latest notify={notify} resend={resend} onAll={onHistory} />
      <OtherApps />
    </Screen>
  );
}

const styles = StyleSheet.create({
  hero: {alignItems: 'center', paddingHorizontal: 18, paddingTop: 20, paddingBottom: 14, marginTop: 14},
  orb: {width: 132, height: 132, alignItems: 'center', justifyContent: 'center', marginBottom: 8},
  ring: {position: 'absolute', width: 116, height: 116, borderRadius: 58, borderWidth: 1.5, opacity: 0.28},
  outer: {width: 134, height: 134, borderRadius: 67, opacity: 0.14},
  ball: {width: 96, height: 96, alignItems: 'center', justifyContent: 'center'},
  middle: {textAlign: 'center'},
  wide: {alignSelf: 'stretch'},
  buttons: {marginTop: 4},
  stop: {alignSelf: 'center', marginTop: 2},
  gap: {marginTop: 8},
  choices: {flexDirection: 'row', flexWrap: 'wrap', columnGap: 12},
  head: {flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: 16, marginHorizontal: 4},
  headTitle: {flexShrink: 1, marginRight: 8},
  alone: {padding: 16},
  live: {flexDirection: 'row', alignItems: 'center'},
  dot: {width: 8, height: 8, borderRadius: 4, marginRight: 6},
  copy: {marginBottom: 8},
  copyRow: {flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 68, padding: 12},
});
