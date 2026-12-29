// Pick files, pick one of the person's devices, watch them go. What another app
// has shared can also go to somebody else, by a code (ShareScreen.js).
import {useCallback, useEffect, useRef, useState} from 'react';
import {ActivityIndicator, StyleSheet, View} from 'react-native';
import {errorCodes, isErrorWithCode} from '@react-native-documents/picker';
import {Body, Button, Card, Heading, IconButton, Screen, Small, TextButton} from '../components/ui';
import {CurrentTransfers, TransferList} from '../components/transfers';
import {describeFiles, forgetFiles, pickFiles, sendFiles, takeShared} from '../FileSharing';
import {devicesState, formatBytes, splitTransfers} from '../FileSharingRules';
import {useLanguage, useT} from '../I18n';
import {useTheme} from '../theme';

const SHOWN_NAMES = 5;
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

// toDevices  whether files can go to the person's own devices now
// onByCode   gets {files} or {text} for somebody else; missing when the server does not offer it
export default function SendFilesScreen({sharing, toDevices, onByCode, onBack, notify}) {
  const t = useT();
  const theme = useTheme();
  const [files, setFiles] = useState([]);
  const [text, setText] = useState(null);
  const [reading, setReading] = useState(false);
  const [sendAsBefore, setSendAsBefore] = useState(null);
  const latest = useRef(files);
  latest.current = files;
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
      }
    } catch (error) {
      if (!(isErrorWithCode(error) && error.code === errorCodes.OPERATION_CANCELED)) notify(t('share.pickFailed'), 'danger');
    } finally {
      setReading(false);
    }
  }, [notify, t]);

  // Files that came from another app's Share menu.
  useEffect(() => {
    const shared = takeShared();
    if (!shared) return;
    setSendAsBefore(() => shared.sendAsBefore);
    setText(shared.text ?? null);
    if (shared.text === undefined) choose(() => describeFiles(shared.uris));
  }, [sharing.shared, choose]);

  // Leaving without sending gives back the access to the files.
  useEffect(() => () => forgetFiles(latest.current), []);

  const send = async device => {
    try {
      await sendFiles(device.id, files);
      latest.current = [];
      setFiles([]);
      setSendAsBefore(null);
      // The progress shows at the top.
      view.current?.scrollTo({y: 0});
    } catch {
      notify(t('share.notSent'), 'danger');
    }
  };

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
  const ready = text !== null || files.length > 0;
  const {earlier} = splitTransfers(sharing.transfers);
  return (
    <Screen view={view}>
      <View style={styles.header}>
        <IconButton icon="back" label={t('common.back')} color={theme.text} onPress={onBack} />
        <Heading style={styles.title}>{t(text === null ? 'share.title' : 'pair.sendText')}</Heading>
      </View>

      <CurrentTransfers transfers={sharing.transfers} />

      {text !== null && (
        <Card title={t('pair.chosenText')}>
          <Body numberOfLines={5}>{text}</Body>
        </Card>
      )}

      {text === null && <Card title={t('share.filesTitle')}>
        {files.length > 0 ? <ChosenFiles files={files} /> : <Body muted>{t('share.filesText')}</Body>}
        <Button
          kind={files.length ? 'plain' : 'accent'}
          label={reading ? t('share.reading') : files.length ? t('share.pickOthers') : t('share.pick')}
          busy={reading}
          onPress={() => choose(pickFiles)}
        />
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
        {toDevice && state === 'ready' && !files.length && <Body muted>{t('share.pickFirst')}</Body>}
        {toDevice && state === 'ready' && sharing.devices.map(device => (
          <Button
            key={device.id}
            label={t('share.sendTo', {device: `${device.name || t('share.unnamed')}${KINDS[device.kind] ? ` (${KINDS[device.kind]})` : ''}`})}
            disabled={!files.length || reading}
            onPress={() => send(device)}
          />
        ))}
        {!!sendAsBefore && ready && (
          onByCode ? <Button label={t('pair.toAll')} disabled={reading} onPress={sendTheUsualWay} />
            : <TextButton label={t('share.asBefore')} onPress={sendTheUsualWay} />
        )}
        {!!onByCode && (
          <>
            <Button label={t('pair.toSomeone')} disabled={!ready || reading} onPress={byCode} />
            <Small style={styles.help}>{t('pair.toSomeoneHelp')}</Small>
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
  header: {flexDirection: 'row', alignItems: 'center', marginLeft: -12},
  title: {flex: 1},
  help: {marginTop: 4},
  waiting: {flexDirection: 'row', alignItems: 'center', minHeight: 48},
  waitingText: {flex: 1, marginLeft: 12},
});
