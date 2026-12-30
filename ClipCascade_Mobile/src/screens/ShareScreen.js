// The Share tab: pair with somebody by a code, then send files, links and
// messages to each other. What happens is decided in ShareSession.js.
import {useEffect, useRef, useState} from 'react';
import {
  AccessibilityInfo, ActivityIndicator, Alert, Linking, Pressable, Share, StyleSheet, Text, useWindowDimensions, View,
} from 'react-native';
import Clipboard from '@react-native-clipboard/clipboard';
import {errorCodes, isErrorWithCode, pickDirectory} from '@react-native-documents/picker';
import {Banner, Body, Button, Card, Field, Heading, Screen, Small, TextButton} from '../components/ui';
import QrPicture from '../components/QrPicture';
import ScanScreen from './ScanScreen';
import {folderLabel, openReceivedFolder, pickFiles} from '../FileSharing';
import {formatBytes} from '../FileSharingRules';
import {
  acceptFiles, approveSharing, askForNotifications, declineFiles, dropWaiting, hideSharing, isSharingBusy, joinElsewhere, joinSharing, leaveSharing,
  refuseElsewhere, rejectSharing, sendFiles, sendFolder, sendText, shareAgain, showSharing, stopTransfer, takeNews, takesFolders, takeScanned, useShare,
} from '../ShareSession';
import {
  clockText, describeFiles, describeTransfer, endKey, isOver, lineKey, numberKeys, outcomeKey, pauseKey, percentOf, progressText, splitFolder,
  startProblem, toneOf, webHost,
} from '../ShareRules';
import core from '../share/share-core';
import {useLanguage, useT} from '../I18n';
import {RADIUS, TOUCH, useTheme} from '../theme';

const SHOWN_NAMES = 5;
const SHOWN_LINES = 12;
// A question can appear right where somebody is about to tap.
const SETTLE_MS = 700;

const useSettled = () => {
  const since = useRef(Date.now());
  return action => () => { if (Date.now() - since.current >= SETTLE_MS) action(); };
};

// The heading and not a button, so that nobody agrees without having heard the question.
const useSpokenFirst = () => {
  const heading = useRef(null);
  useEffect(() => {
    if (heading.current) AccessibilityInfo.sendAccessibilityEvent(heading.current, 'focus');
  }, []);
  return heading;
};

function Waiting({text}) {
  const theme = useTheme();
  return (
    <View accessibilityLiveRegion="polite" style={styles.waiting}>
      <ActivityIndicator color={theme.link} />
      <Body muted style={styles.waitingText}>{text}</Body>
    </View>
  );
}

/* ---- Before there is anybody ---- */

function Tabs({tab, tabs, onChange}) {
  const t = useT();
  const theme = useTheme();
  return (
    <View accessibilityRole="tablist" accessibilityLabel={t('pair.tabs')} style={styles.tabs}>
      {tabs.map(([name, label]) => {
        const selected = name === tab;
        return (
          <Pressable
            key={name}
            accessibilityRole="tab"
            accessibilityState={{selected}}
            accessibilityLabel={label}
            onPress={() => onChange(name)}
            android_ripple={{color: theme.hover}}
            style={[styles.tab, {borderBottomColor: selected ? theme.link : theme.border}]}
          >
            <Text style={[styles.tabText, {color: selected ? theme.link : theme.muted}]}>{label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

function MyCode({share, notify}) {
  const t = useT();
  const {width} = useWindowDimensions();
  const {session, link, until, role} = share;
  if (session?.phase === 'ended') {
    const {key, params} = startProblem(session.ending, {role, other: null}) ?? {key: 'pair.waitLost'};
    return (
      <View>
        <Body style={styles.gap} accessibilityLiveRegion="polite">{t(key, params)}</Body>
        <Button kind="accent" label={t('pair.newCode')} onPress={shareAgain} />
      </View>
    );
  }
  if (session?.phase !== 'waiting') return <Waiting text={t('pair.gettingCode')} />;
  const {code} = session.room;
  const sendLink = async () => {
    await askForNotifications();
    Share.share({message: link}).catch(() => notify(t('pair.linkFailed'), 'danger'));
  };
  return (
    <View>
      <View style={styles.code}>
        <QrPicture text={link} size={Math.min(width - 96, 264)} label={t('pair.qrLabel')} />
      </View>
      {/* One digit after the other, not a number of hundreds of thousands. */}
      <Body accessibilityLabel={code.split('').join(' ')} style={styles.digits}>{`${code.slice(0, 3)} ${code.slice(3)}`}</Body>
      <Body muted style={styles.middle}>{t('pair.mineHint')}</Body>
      <Button kind="accent" label={t('pair.sendLink')} onPress={sendLink} />
      <Small style={[styles.gap, styles.middle]} accessibilityLiveRegion="polite">
        {session.isOffline ? t('pair.reconnecting') : t('pair.until', {time: clockText(until)})}
      </Small>
    </View>
  );
}

function EnterCode() {
  const t = useT();
  const [text, setText] = useState('');
  const [wrong, setWrong] = useState(false);
  const connect = () => {
    const code = core.readCode(text);
    setWrong(!code);
    if (code) joinSharing({code});
  };
  return (
    <View>
      <Field
        label={t('pair.enterLabel')}
        help={t('pair.enterHint')}
        error={wrong ? t('pair.enterWrong') : ''}
        value={text}
        onChangeText={value => {
          setText(value);
          setWrong(false);
        }}
        keyboardType="number-pad"
        autoComplete="off"
        maxLength={11}
        onSubmitEditing={connect}
      />
      <Button kind="accent" label={t('pair.connect')} onPress={connect} />
    </View>
  );
}

function WaitingContent({content}) {
  const t = useT();
  if (!content) return null;
  return (
    <Banner title={t('pair.waitingTitle')} action={<TextButton label={t('pair.waitingDrop')} onPress={dropWaiting} />}>
      <Body numberOfLines={3} ellipsizeMode="middle">{content.files ? describeFiles(content.files, t) : content.text}</Body>
    </Banner>
  );
}

function OtherServer({server}) {
  const t = useT();
  const heading = useSpokenFirst();
  return (
    <Screen>
      <Card>
        <Heading view={heading}>{t('pair.otherTitle')}</Heading>
        <Body style={styles.gap}>{t('pair.otherText', {server})}</Body>
        <Button label={t('pair.otherConnect')} onPress={joinElsewhere} />
        <Button label={t('common.cancel')} onPress={refuseElsewhere} />
      </Card>
    </Screen>
  );
}

function Start({share, tab, onTab, canScan, plain, notify}) {
  const t = useT();
  const {notice, waiting} = share;
  const tabs = [['mine', t('pair.tabMine')], ...(canScan ? [['scan', t('pair.tabScan')]] : []), ['enter', t('pair.tabEnter')]];
  return (
    <Screen>
      <Heading>{t('pair.heading')}</Heading>
      <Body muted>{t('pair.intro')}</Body>
      {notice && <Banner tone={notice.tone}>{t(notice.key, notice.params)}</Banner>}
      <WaitingContent content={waiting} />
      <Card>
        <Tabs tab={tab} tabs={tabs} onChange={onTab} />
        {tab === 'enter' ? <EnterCode /> : <MyCode share={share} notify={notify} />}
      </Card>
      {plain && <Small style={styles.gap}>{t('pair.plainServer')}</Small>}
    </Screen>
  );
}

/* ---- Getting together ---- */

function Meeting({heading, body, onCancel}) {
  const t = useT();
  const first = useSpokenFirst();
  return (
    <Screen>
      <Card>
        <Heading view={first}>{t(heading)}</Heading>
        <Waiting text={t(body)} />
        {onCancel && <Button label={t('common.cancel')} onPress={onCancel} />}
      </Card>
    </Screen>
  );
}

function CompareNumber({session}) {
  const t = useT();
  const first = useSpokenFirst();
  const settled = useSettled();
  const isHost = session.phase === 'asking';
  const name = session.other?.name || t('pair.someone');
  const {heading, body} = numberKeys(session);
  const line = lineKey(session);
  const [yes, no] = isHost ? ['pair.agree', 'pair.refuse'] : ['pair.yes', 'pair.no'];
  return (
    <Screen>
      <Card>
        <Heading view={first}>{t(heading, {name})}</Heading>
        <Body accessibilityLabel={session.number.split('').join(' ')} style={styles.number}>{session.number}</Body>
        <Body>{t(body, {name})}</Body>
        {line && <Body muted style={styles.gap} accessibilityLiveRegion="polite">{t(line)}</Body>}
        {session.asks ? (
          <>
            <Button kind="accent" label={t(yes)} onPress={settled(approveSharing)} />
            <Button label={t(no)} onPress={settled(rejectSharing)} />
          </>
        ) : <Button label={t('common.cancel')} onPress={isHost ? rejectSharing : leaveSharing} />}
      </Card>
    </Screen>
  );
}

/* ---- What went and came ---- */

function TextItem({item, notify}) {
  const t = useT();
  const theme = useTheme();
  const [open, setOpen] = useState(false);
  const [long, setLong] = useState(false);
  const host = item.mine ? null : webHost(item.text);
  const states = {sent: 'pair.textOnWay', seen: 'pair.textSeen', lost: 'pair.textLost'};
  const copy = () => {
    Clipboard.setString(item.text);
    notify(t('pair.copied'), 'ok');
  };
  const openLink = () => Linking.openURL(item.text.trim()).catch(() => notify(t('pair.openFailed'), 'warn'));
  return (
    <View style={[styles.item, {borderTopColor: theme.border}]}>
      <Body
        selectable
        numberOfLines={open ? undefined : SHOWN_LINES}
        onTextLayout={({nativeEvent}) => { if (nativeEvent.lines.length >= SHOWN_LINES) setLong(true); }}
      >
        {item.text}
      </Body>
      {long && !open && <TextButton label={t('pair.showAll')} onPress={() => setOpen(true)} />}
      <View style={styles.actions}>
        {host && <TextButton label={t('pair.open', {host})} onPress={openLink} />}
        <TextButton label={t('pair.copy')} onPress={copy} />
      </View>
      <Small color={item.state === 'lost' ? theme.danger : undefined}>
        {[t(item.mine ? 'pair.mine' : 'pair.theirs'), item.state && t(states[item.state])].filter(Boolean).join(' · ')}
      </Small>
    </View>
  );
}

function Progress({transfer, label}) {
  const theme = useTheme();
  const now = percentOf(transfer);
  return (
    <View
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={label}
      accessibilityValue={{min: 0, max: 100, now}}
      style={[styles.track, {backgroundColor: theme.border}]}
    >
      <View style={[styles.bar, {backgroundColor: theme.link, width: `${now}%`}]} />
    </View>
  );
}

function FilesItem({item}) {
  const t = useT();
  const theme = useTheme();
  const {language} = useLanguage();
  const settled = useSettled();
  const {transfer, folder} = item;
  const {t: number, files, list, status, total, direction, finished} = transfer;
  const incoming = direction === 'in';
  const what = describeTransfer(transfer, t);
  const said = outcomeKey(transfer);
  const pause = status === 'moving' ? pauseKey(transfer) : null;
  const {parent, name} = splitFolder(folder);
  const place = [folderLabel(parent), name].filter(Boolean).join('/');
  const partly = incoming && status !== 'done' && isOver(status) && finished > 0;
  const openFolder = () => openReceivedFolder(parent)
    .catch(() => Alert.alert(t('files.openFailedTitle'), `${place}\n\n${t('files.openFailedText')}`));
  return (
    <View style={[styles.item, {borderTopColor: theme.border}]}>
      <Body numberOfLines={2} ellipsizeMode="middle" style={styles.strong}>{what}</Body>
      {!list && files.length > 1 && files.slice(0, SHOWN_NAMES).map((file, index) => (
        <Small key={index} numberOfLines={1} ellipsizeMode="middle">{`${file.name} · ${formatBytes(file.size, language)}`}</Small>
      ))}
      {!list && files.length > SHOWN_NAMES && <Small>{t('pair.moreFiles', {count: files.length - SHOWN_NAMES})}</Small>}
      <Small>{list ? t('pair.folderSize', {count: list.count, size: formatBytes(total, language)}) : formatBytes(total, language)}</Small>
      {status === 'moving' && <Progress transfer={transfer} label={what} />}
      {pause && <Body style={styles.gap} accessibilityLiveRegion="polite">{t(pause)}</Body>}
      {status === 'moving' && <Body muted style={styles.gap}>{progressText(item, t, language)}</Body>}
      {said && (
        <Body color={theme[toneOf(transfer)]} style={styles.gap} accessibilityLiveRegion="polite">
          {t(said, {folder: place})}
        </Body>
      )}
      {partly && <Body muted>{t('share.partly', {count: finished, total: list?.count ?? files.length})}</Body>}
      {status === 'offered' && incoming ? (
        <>
          <Button kind="accent" label={t('pair.accept')} onPress={settled(() => acceptFiles(number))} />
          <Button label={t('pair.decline')} onPress={() => declineFiles(number)} />
        </>
      ) : !isOver(status) && (
        <Button label={t('pair.stop')} accessibilityLabel={`${t('pair.stop')}: ${what}`} onPress={() => stopTransfer(number)} />
      )}
      {incoming && (status === 'done' || partly) && <TextButton label={t('share.openFolder')} onPress={openFolder} />}
      {isOver(status) && <Small>{t(item.mine ? 'pair.mine' : 'pair.theirs')}</Small>}
    </View>
  );
}

const Items = ({items, notify}) => items.map(item => (
  item.kind === 'text' ? <TextItem key={item.key} item={item} notify={notify} /> : <FilesItem key={item.key} item={item} />
));

/* ---- Connected ---- */

function Connected({share, notify}) {
  const t = useT();
  const {language} = useLanguage();
  const first = useSpokenFirst();
  const [text, setText] = useState('');
  const [picking, setPicking] = useState(false);
  const {session, items, problem, waiting, mayLeave} = share;
  const {way, relayLeft, other, isBroken} = session;
  const moving = items.filter(({transfer}) => transfer && !isOver(transfer.status));
  const rest = items.filter(item => !moving.includes(item));
  const sending = moving.some(item => item.mine);
  const asked = moving.some(({transfer}) => transfer.direction === 'in' && transfer.status === 'offered');

  const send = () => { if (text.trim() && sendText(text)) setText(''); };
  const pick = async () => {
    setPicking(true);
    try {
      const found = await pickFiles();
      const readable = found.filter(file => file.size >= 0);
      if (readable.length < found.length) notify(t('share.unreadable', {count: found.length - readable.length}), 'warn');
      if (readable.length) sendFiles(readable);
    } catch (error) {
      if (!(isErrorWithCode(error) && error.code === errorCodes.OPERATION_CANCELED)) notify(t('share.pickFailed'), 'danger');
    } finally {
      setPicking(false);
    }
  };
  const pickFolder = async () => {
    if (!takesFolders()) return;
    setPicking(true);
    try {
      const leftOut = await sendFolder((await pickDirectory({requestLongTermAccess: false})).uri);
      if (leftOut === null) notify(t('pair.folderEmpty'), 'warn');
      else if (leftOut) notify(t('share.unreadable', {count: leftOut}), 'warn');
    } catch (error) {
      if (!(isErrorWithCode(error) && error.code === errorCodes.OPERATION_CANCELED)) notify(t('share.pickFailed'), 'danger');
    } finally {
      setPicking(false);
    }
  };
  const leave = () => {
    if (!isSharingBusy()) {
      leaveSharing();
      return;
    }
    Alert.alert(t('pair.leaveHeading'), t('pair.leaveBody'), [
      {text: t('common.cancel'), style: 'cancel'},
      {text: t('pair.leaveAction'), style: 'destructive', onPress: leaveSharing},
    ], {cancelable: true});
  };
  const wayText = isBroken ? t('pair.waitsForNetwork') : way === 'direct' ? t('pair.wayDirect')
    : relayLeft === null ? t('pair.wayRelay') : t('pair.wayRelayLeft', {left: formatBytes(relayLeft, language)});

  return (
    <Screen>
      <Card>
        <Heading view={first}>{other?.name || t('pair.someone')}</Heading>
        <Body muted accessibilityLiveRegion="polite">{wayText}</Body>
        <Small style={styles.gap}>{t(mayLeave ? 'pair.mayLeave' : 'pair.mustStay')}</Small>
        <Button label={t('pair.leave')} onPress={leave} />
      </Card>
      {/* What waits for an answer comes first, so that nobody has to look for it. */}
      {moving.length > 0 && <Card title={t('pair.now')}><Items items={moving} notify={notify} /></Card>}
      <WaitingContent content={waiting} />
      <Card>
        <Field
          label={t('pair.textLabel')}
          value={text}
          onChangeText={setText}
          multiline
          textAlignVertical="top"
        />
        {/* One blue button at a time: whoever is asked something should answer that first. */}
        <Button kind={asked ? 'plain' : 'accent'} label={t('pair.textSend')} disabled={!text.trim()} onPress={send} />
        <Button label={t('pair.pick')} busy={picking} disabled={sending || isBroken} onPress={pick} />
        <Button label={t('pair.pickFolder')} disabled={picking || sending || isBroken} onPress={pickFolder} />
        {problem && (
          <Banner tone="warn">
            {t(problem.key, {...problem.params, left: problem.size === undefined ? '' : formatBytes(problem.size, language)})}
          </Banner>
        )}
      </Card>
      <Card title={t('pair.list')}>
        {rest.length > 0 ? <Items items={rest} notify={notify} /> : <Body muted>{t('pair.listEmpty')}</Body>}
      </Card>
    </Screen>
  );
}

function Ended({share, notify}) {
  const t = useT();
  const first = useSpokenFirst();
  const {session, items, role} = share;
  const {ending} = session;
  return (
    <Screen>
      <Card>
        <Heading view={first}>{t(endKey(ending, role, 'Heading'))}</Heading>
        <Body style={styles.gap}>{t(endKey(ending, role, 'Body'))}</Body>
        <Button kind="accent" label={t(ending.reason === 'tries' ? 'pair.newCode' : 'pair.again')} onPress={shareAgain} />
      </Card>
      {items.length > 0 && <Card title={t('pair.endList')}><Items items={items} notify={notify} /></Card>}
    </Screen>
  );
}

// plain: the server's address is http://, which browsers do not let encrypt.
// back: gets a function while the button Back belongs to this screen.
export default function ShareScreen({canScan, plain, notify, back}) {
  const t = useT();
  const share = useShare();
  const [tab, setTab] = useState('mine');
  const [scanning, setScanning] = useState(false);
  const [foreign, setForeign] = useState('pair.scanForeign');
  const {session, role, other} = share;
  const phase = session?.phase;

  useEffect(() => {
    showSharing();
    takeNews();
    return hideSharing;
  }, []);
  useEffect(() => {
    back.current = scanning ? () => setScanning(false) : other ? refuseElsewhere : null;
    return () => { back.current = null; };
  }, [back, scanning, other]);
  // Somebody has come in meanwhile, or the scanned code is being used.
  const busy = !!phase && !['connecting', 'waiting', 'ended'].includes(phase);
  useEffect(() => {
    if (!busy) return;
    setScanning(false);
    setTab('mine');
  }, [busy]);

  if (scanning) {
    const onCode = text => {
      const kind = takeScanned(text);
      if (kind === 'own' || kind === 'other') {
        AccessibilityInfo.announceForAccessibility(t('scan.found'));
        setScanning(false);
        setTab('mine');
        return true;
      }
      setForeign(kind === 'signIn' ? 'pair.scanSignIn' : 'pair.scanForeign');
      return false;
    };
    return (
      <ScanScreen
        text={t('pair.scanText')}
        foreignText={t(foreign)}
        refusedText={t('pair.scanRefused')}
        onCode={onCode}
        onClose={() => setScanning(false)}
      />
    );
  }
  if (other) return <OtherServer server={other.server} />;
  if (phase === 'asking' || phase === 'confirming') return <CompareNumber key={`${session.number} ${session.asks}`} session={session} />;
  if (phase === 'linking') return <Meeting key="linking" heading="pair.linkingHeading" body={lineKey(session) ?? 'pair.linkingBody'} onCancel={leaveSharing} />;
  if (phase === 'greeting' && role === 'host') return <Meeting key="coming" heading="pair.comingHeading" body="pair.comingBody" />;
  if (role === 'guest' && (phase === 'connecting' || phase === 'greeting')) {
    const isAway = !!session.isAway;
    return (
      <Meeting
        key={isAway ? 'away' : 'calling'}
        heading={isAway ? 'pair.awayHeading' : 'pair.callingHeading'}
        body={isAway ? 'pair.awayBody' : 'pair.callingBody'}
        onCancel={leaveSharing}
      />
    );
  }
  if (phase === 'ready') return <Connected share={share} notify={notify} />;
  if (phase === 'ended' && !startProblem(session.ending, {role, other: session.other})) return <Ended share={share} notify={notify} />;
  return (
    <Start
      share={share}
      tab={tab}
      onTab={name => { if (name === 'scan') setScanning(true); else setTab(name); }}
      canScan={canScan}
      plain={plain}
      notify={notify}
    />
  );
}

const styles = StyleSheet.create({
  gap: {marginTop: 8},
  middle: {textAlign: 'center'},
  strong: {fontWeight: '600'},
  waiting: {flexDirection: 'row', alignItems: 'center', minHeight: 48},
  waitingText: {flex: 1, marginLeft: 12},
  tabs: {flexDirection: 'row'},
  tab: {flex: 1, minHeight: TOUCH, justifyContent: 'center', paddingHorizontal: 4, paddingVertical: 8, borderBottomWidth: 2},
  tabText: {fontSize: 14, lineHeight: 22, fontWeight: '600', textAlign: 'center'},
  code: {marginTop: 16, borderRadius: RADIUS},
  digits: {fontSize: 32, lineHeight: 44, fontWeight: '700', textAlign: 'center', letterSpacing: 4, marginTop: 8},
  number: {fontSize: 56, lineHeight: 72, fontWeight: '700', textAlign: 'center', letterSpacing: 8},
  item: {borderTopWidth: 1, marginTop: 12, paddingTop: 12},
  actions: {flexDirection: 'row', flexWrap: 'wrap', columnGap: 16},
  track: {height: 6, borderRadius: 3, marginTop: 8, overflow: 'hidden'},
  bar: {height: 6, borderRadius: 3},
});
