// Pick files or a folder, pick one of the person's devices, watch them go. What another app
// has shared can also go to somebody else, by a code (ShareScreen.js), and files by a link.
import {Fragment, useCallback, useEffect, useRef, useState} from 'react';
import {ActivityIndicator, StyleSheet, View} from 'react-native';
import {errorCodes, isErrorWithCode} from '@react-native-documents/picker';
import {Body, Button, Card, Heading, PageHeader, Screen, Small, TextButton} from '../components/ui';
import {MyLinks, NewLink} from '../components/links';
import {CurrentTransfers, TransferList} from '../components/transfers';
import {
  describeFiles, forgetFiles, holdFiles, holdFolder, pickFiles, pickFolder, sendFiles, sendFolder, stopCounting, takeShared, useFreshHeld,
} from '../FileSharing';
import {canWait, devicesOff, devicesState, folderProblem, formatBytes, likelyOff, splitTransfers} from '../FileSharingRules';
import {useLanguage, useT} from '../I18n';
import {makeLink} from '../Links';
import {deviceName, timeOf} from '../SignedInDevices';
import {useTheme} from '../theme';

const SHOWN_NAMES = 5;
const SHOWN_OFF = 5;
const KINDS = {windows: 'Windows', mac: 'Mac', linux: 'Linux', android: 'Android'};

function ChosenFiles({files}) {
  const t = useT();
  const {language} = useLanguage();
  const rest = files.length - SHOWN_NAMES;
  return (
    <View accessibilityLiveRegion="polite">
      {files.slice(0, SHOWN_NAMES).map(file => (
        <Body key={file.uri} numberOfLines={2} ellipsizeMode="middle">{file.name}</Body>
      ))}
      {rest > 0 && <Body muted>{t('share.more', {count: rest})}</Body>}
      <Small>
        {t('share.chosen', {count: files.length, size: formatBytes(files.reduce((sum, file) => sum + file.size, 0), language)})}
      </Small>
    </View>
  );
}

function ChosenFolder({folder}) {
  const t = useT();
  const {language} = useLanguage();
  return (
    <View accessibilityLiveRegion="polite">
      <Body numberOfLines={2} ellipsizeMode="middle">{folder.name}</Body>
      <Small>{t('share.chosen', {count: folder.files, size: formatBytes(folder.size, language)})}</Small>
      {folder.leftOut > 0 && <Small>{t('share.folderLeftOut', {count: folder.leftOut})}</Small>}
    </View>
  );
}

const sendLabel = ({name, kind}, t) =>
  t('share.sendTo', {device: `${name || t('share.unnamed')}${KINDS[kind] ? ` (${KINDS[kind]})` : ''}`});

// For these the server keeps the files. When it cannot, the reason stands here instead.
function DevicesThatAreOff({sharing, disabled, onSend}) {
  const t = useT();
  const [showsAll, setShowsAll] = useState(false);
  const {problem, devices} = devicesOff(sharing);
  const shown = showsAll ? devices : likelyOff(sharing).slice(0, SHOWN_OFF);
  const able = shown.filter(device => canWait(sharing, device));
  return (
    <View style={styles.off}>
      <Heading level="section">{t('share.offTitle')}</Heading>
      {!!problem && <Body>{t(`share.offProblem.${problem}`)}</Body>}
      {able.length > 0 && <Small>{t('share.offText', {device: (able.length === 1 && able[0].name) || t('share.offThat')})}</Small>}
      {shown.map(device => (
        <Fragment key={device.id}>
          <Button
            label={sendLabel(device.name ? device : {name: deviceName(device, t)}, t)}
            disabled={disabled || !canWait(sharing, device)}
            onPress={() => onSend(device)}
          />
          {!problem && !device.held ? (
            <Small style={styles.help}>{t('share.offNeedsUpdate', {device: deviceName(device, t)})}</Small>
          ) : !!device.lastUsedAt && (
            <Small style={styles.help}>{t('devices.lastUsed', {time: timeOf(device.lastUsedAt, t, Date.now())})}</Small>
          )}
        </Fragment>
      ))}
      {shown.length < devices.length && (
        <TextButton label={t('share.offAll', {count: devices.length})} onPress={() => setShowsAll(true)} />
      )}
    </View>
  );
}

const FOLDER_ERRORS = {TOO_MANY: 'share.folderTooMany', UNREADABLE: 'share.folderFailed'};

// toDevices  whether files can go to the person's own devices now
// running    whether sync is on
// onByCode   gets {files} or {text} for somebody else; missing when the server does not offer it
export default function SendFilesScreen({sharing, toDevices, running, onByCode, onLinks, onBack, notify}) {
  const t = useT();
  const theme = useTheme();
  const [files, setFiles] = useState([]);
  const [folder, setFolder] = useState(null);
  const [counted, setCounted] = useState(null); // files so far, while a folder is read
  const [text, setText] = useState(null);
  const [reading, setReading] = useState(false);
  const [sendAsBefore, setSendAsBefore] = useState(null);
  // What this screen has access to until it is sent.
  const latest = useRef([]);
  latest.current = folder ? [folder] : files;
  const view = useRef(null);

  // `load` answers with the described files.
  const choose = useCallback(async load => {
    setReading(true);
    try {
      const found = await load();
      const readable = found.filter(file => file.size >= 0);
      if (readable.length < found.length) notify(t('share.unreadable', {count: found.length - readable.length}), 'warn');
      if (readable.length) {
        forgetFiles(latest.current.filter(old => !readable.some(file => file.uri === old.uri)));
        setFiles(readable);
        setFolder(null);
      }
    } catch (error) {
      if (!(isErrorWithCode(error) && error.code === errorCodes.OPERATION_CANCELED)) notify(t('share.pickFailed'), 'danger');
    } finally {
      setReading(false);
    }
  }, [notify, t]);

  const chooseFolder = async () => {
    try {
      const found = await pickFolder(setCounted);
      if (!found.files) {
        forgetFiles([found].filter(({uri}) => latest.current.every(old => old.uri !== uri)));
        notify(t('share.folderEmpty'), 'warn');
        return;
      }
      forgetFiles(latest.current.filter(old => old.uri !== found.uri));
      setFiles([]);
      setFolder(found);
    } catch (error) {
      // The same folder again: what was read before is gone too.
      setFolder(old => (old && old.uri === error?.uri ? null : old));
      if (['STOPPED', errorCodes.OPERATION_CANCELED].includes(error?.code)) return;
      notify(t(FOLDER_ERRORS[error?.code] ?? 'share.folderFailed'), 'danger');
    } finally {
      setCounted(null);
    }
  };

  // Files that came from another app's Share menu.
  useEffect(() => {
    const shared = takeShared();
    if (!shared) return;
    setSendAsBefore(() => shared.sendAsBefore);
    setText(shared.text ?? null);
    if (shared.text === undefined) choose(() => describeFiles(shared.uris));
  }, [sharing.shared, choose]);

  useFreshHeld();

  // Leaving without sending gives back the access to the files.
  useEffect(() => () => {
    stopCounting();
    forgetFiles(latest.current);
  }, []);

  const start = async begin => {
    try {
      await begin();
      latest.current = [];
      setFiles([]);
      setFolder(null);
      setSendAsBefore(null);
      // The progress shows at the top.
      view.current?.scrollTo({y: 0});
    } catch {
      notify(t('share.notSent'), 'danger');
    }
  };

  const send = (device, isOff = false) => start(() => (folder
    ? (isOff ? holdFolder : sendFolder)(device.id, folder) : (isOff ? holdFiles : sendFiles)(device.id, files)));

  const sendTheUsualWay = () => {
    sendAsBefore();
    onBack();
  };

  const byCode = () => {
    // The files are needed later, so the access to them is not given back here.
    latest.current = [];
    onByCode(text === null ? {files} : {text});
  };

  const state = devicesState(sharing);
  const toDevice = toDevices && text === null;
  const chosen = files.length > 0 || !!folder;
  const ready = text !== null || chosen;
  const busy = reading || counted !== null;
  const problems = folder ? sharing.devices.map(device => folderProblem(sharing, device)) : [];
  const off = devicesOff(sharing);
  const showsOff = off.devices.length > 0 || (state === 'alone' && !!off.problem);
  const {earlier} = splitTransfers(sharing.transfers);
  return (
    <Screen view={view}>
      <PageHeader title={t(text === null ? 'share.title' : 'pair.sendText')} onBack={onBack} />

      <CurrentTransfers transfers={sharing.transfers} />

      {text !== null && (
        <Card title={t('pair.chosenText')}>
          <Body numberOfLines={5}>{text}</Body>
        </Card>
      )}

      {text === null && <Card title={t('share.filesTitle')}>
        {files.length > 0 ? <ChosenFiles files={files} /> : folder ? <ChosenFolder folder={folder} /> : <Body muted>{t('share.filesText')}</Body>}
        <Button
          kind={chosen ? 'plain' : 'accent'}
          label={reading ? t('share.reading') : files.length ? t('share.pickOthers') : t('share.pick')}
          busy={reading}
          disabled={busy}
          onPress={() => choose(pickFiles)}
        />
        <Button
          label={counted === null ? t(folder ? 'share.pickOtherFolder' : 'share.pickFolder')
            : counted > 0 ? t('share.countingSoFar', {count: counted}) : t('share.counting')}
          busy={counted !== null}
          disabled={busy}
          onPress={chooseFolder}
        />
        {counted !== null && <TextButton label={t('common.cancel')} onPress={stopCounting} />}
      </Card>}

      <Card title={t('share.deviceTitle')}>
        {toDevice && state === 'sync' && (
          <View style={styles.waiting}>
            <ActivityIndicator color={theme.link} />
            <Body muted style={styles.waitingText}>{t('share.connecting')}</Body>
          </View>
        )}
        {toDevice && state === 'alone' && (
          <View accessibilityLiveRegion="polite">
            <Body>{t('share.aloneTitle')}</Body>
            <Body muted>{t('share.aloneText')}</Body>
          </View>
        )}
        {toDevice && state === 'ready' && !chosen && <Body muted>{t('share.pickFirst')}</Body>}
        {toDevice && state === 'ready' && problems.includes('server') && <Body>{t('share.folderNeedsServer')}</Body>}
        {toDevice && state === 'ready' && sharing.devices.map((device, index) => (
          <Fragment key={device.id}>
            <Button
              label={sendLabel(device, t)}
              disabled={!chosen || busy || !!problems[index]}
              onPress={() => send(device)}
            />
            {problems[index] === 'device' && (
              <Small style={styles.help}>{t('share.folderNeedsDevice', {device: device.name || t('share.unnamed')})}</Small>
            )}
          </Fragment>
        ))}
        {toDevice && state !== 'sync' && showsOff && (
          <DevicesThatAreOff sharing={sharing} disabled={!chosen || busy} onSend={device => send(device, true)} />
        )}
        {/* These two ways take files and text only. */}
        {!!sendAsBefore && ready && !folder && (
          onByCode ? <Button label={t('pair.toAll')} disabled={reading} onPress={sendTheUsualWay} />
            : <TextButton label={t('share.asBefore')} onPress={sendTheUsualWay} />
        )}
        {!!onByCode && !folder && (
          <>
            <Button label={t('pair.toSomeone')} disabled={!ready || reading} onPress={byCode} />
            <Small style={styles.help}>{t('pair.toSomeoneHelp')}</Small>
          </>
        )}
        {text === null && (
          <>
            <NewLink
              sharing={sharing}
              running={running}
              chosen={chosen && !busy}
              onMake={(seconds, downloads) => start(() => makeLink({files, folder}, seconds, downloads))}
            />
            <MyLinks sharing={sharing} onOpen={onLinks} />
          </>
        )}
      </Card>

      {earlier.length > 0 && (
        <Card title={t('share.earlier')}>
          <TransferList transfers={earlier} />
        </Card>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  help: {marginTop: 4},
  off: {marginTop: 16},
  waiting: {flexDirection: 'row', alignItems: 'center', minHeight: 48},
  waitingText: {flex: 1, marginLeft: 12},
});
