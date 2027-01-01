import {useState} from 'react';
import {Alert, Linking} from 'react-native';
import notifee from '@notifee/react-native';
import {Banner, Body, Button, Card, Choices, Heading, Screen, Small, SwitchRow, TextButton} from '../components/ui';
import {BackgroundSettings, ClipboardSettings, FileSharingSettings, NotificationSettings} from '../components/settings';
import SensitiveSettings from '../components/sensitive';
import {setLanguage, useLanguage, useT} from '../I18n';
import {APP_VERSION} from '../AppVersion';

// What came out of the last question about new versions.
const updateResult = ({result, newer, version}, t) => {
  if (result === 'checking') return t('update.checking');
  // Found before still counts when the phone is offline now.
  if (newer) return t('update.title', {version});
  return result === 'latest' ? t('update.latest') : result === 'failed' ? t('update.failed') : '';
};

export default function SettingsScreen({
  settings, account, history, sensitive, sharing, tile, restart, update, links, notify, onSignOut, onMove, onOpenDevices, onOpenGuide, onOpenReport, onOpenLicences, advancedOpen, onAdvanced,
}) {
  const t = useT();
  const {override} = useLanguage();
  const [addingTile, setAddingTile] = useState(false);

  const changeLanguage = value =>
    setLanguage(value).catch(() => notify(t('settings.saveFailed'), 'danger'));

  const changeHistory = value => {
    if (value) {
      history.set(true);
      return;
    }
    Alert.alert(t('settings.historyOffTitle'), t('settings.historyOffText'), [
      {text: t('common.cancel'), style: 'cancel'},
      {text: t('settings.historyOffDelete'), style: 'destructive', onPress: () => history.set(false, true)},
      {text: t('settings.historyOffKeep'), onPress: () => history.set(false)},
    ], {cancelable: true});
  };

  const addTile = async () => {
    setAddingTile(true);
    try {
      const added = await tile.add();
      notify(t(added ? 'settings.tileAdded' : 'settings.tileNotAdded'), added ? 'ok' : 'info');
    } catch {
      notify(t('settings.tileManual'), 'info');
    } finally {
      setAddingTile(false);
    }
  };

  const openSystem = open => open().catch(() => notify(t('settings.openFailed'), 'info'));
  const openLink = url => openSystem(() => Linking.openURL(url));

  return (
    <Screen>
      <Heading>{t('settings.title')}</Heading>
      {restart.needed && (
        <Banner tone="info" title={t('settings.restartTitle')}
          action={<TextButton label={t('settings.restart')} disabled={restart.busy} onPress={restart.run} />}>
          {t('settings.restartText')}
        </Banner>
      )}

      <Card title={t('settings.account')}>
        <Body>{t('sync.account', account)}</Body>
        {onMove && <Small>{t('account.older')}</Small>}
        {onMove && <TextButton label={t('account.line')} icon="chevron" onPress={onMove} />}
        <TextButton label={t('devices.open')} icon="chevron" onPress={onOpenDevices} />
        <TextButton label={t('signOut.action')} danger onPress={onSignOut} />
      </Card>

      <Card title={t('settings.language')}>
        <Choices
          label={t('settings.language')}
          value={override}
          onChange={changeLanguage}
          options={[
            {value: 'system', label: t('settings.languageSystem')},
            {value: 'vi', label: 'Tiếng Việt'},
            {value: 'en', label: 'English'},
          ]}
        />
      </Card>

      <Card title={t('settings.tile')}>
        <Body muted>{t('settings.tileText')}</Body>
        {tile.canAsk
          ? <Button label={t('settings.tileAdd')} busy={addingTile} onPress={addTile} />
          : <Small>{t('settings.tileManual')}</Small>}
      </Card>

      <Card title={t('settings.history')}>
        <SwitchRow
          label={t('settings.historyKeep')}
          help={t('settings.historyKeepHelp')}
          value={history.enabled}
          onChange={changeHistory}
        />
        {history.enabled && (
          <SwitchRow
            label={t('settings.syncPins')}
            help={t(history.pinsPossible ? 'settings.syncPinsHelp' : 'settings.syncPinsPlain')}
            value={history.syncPins && history.pinsPossible}
            disabled={!history.pinsPossible}
            onChange={history.setSyncPins}
          />
        )}
      </Card>

      <SensitiveSettings sensitive={sensitive} />
      <ClipboardSettings settings={settings} />
      <FileSharingSettings settings={settings} sharing={sharing} />
      <NotificationSettings settings={settings} />

      <TextButton
        label={t('settings.advanced')}
        icon={advancedOpen ? 'down' : 'chevron'}
        accessibilityState={{expanded: advancedOpen}}
        onPress={() => onAdvanced(!advancedOpen)}
      />
      {advancedOpen && (
        <>
          <BackgroundSettings settings={settings}>
            <Small>{t('settings.batteryHelp')}</Small>
            <TextButton label={t('settings.battery')} onPress={() => openSystem(() => notifee.openBatteryOptimizationSettings())} />
            <TextButton label={t('settings.power')} onPress={() => openSystem(() => notifee.openPowerManagerSettings())} />
          </BackgroundSettings>
          <Card title={t('guide.title')}>
            <Body muted>{t('guide.intro')}</Body>
            <TextButton label={t('guide.open')} icon="chevron" onPress={onOpenGuide} />
          </Card>
        </>
      )}

      <Card title={t('settings.about')}>
        <Small>{t('settings.version', {version: APP_VERSION})}</Small>
        {!!updateResult(update, t) && <Small accessibilityLiveRegion="polite">{updateResult(update, t)}</Small>}
        {update.newer && <TextButton label={t('update.open')} onPress={update.onOpen} />}
        <TextButton label={t('update.check')} disabled={update.result === 'checking'} onPress={update.onCheck} />
        <TextButton label={t('report.open')} icon="chevron" onPress={onOpenReport} />
        <TextButton label={t('licences.title')} icon="chevron" onPress={onOpenLicences} />
        <TextButton label={t('settings.help')} onPress={() => openLink(links.help)} />
        <TextButton label={t('settings.server')} onPress={() => openLink(links.server)} />
        <TextButton label={t('settings.source')} onPress={() => openLink(links.source)} />
        {!!links.donate && <TextButton label={t('settings.donate')} onPress={() => openLink(links.donate)} />}
      </Card>
    </Screen>
  );
}
