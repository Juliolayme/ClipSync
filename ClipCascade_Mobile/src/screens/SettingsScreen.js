import {useState} from 'react';
import {Alert, Linking} from 'react-native';
import notifee from '@notifee/react-native';
import {
  Banner, Body, Choices, Group, Heading, RowBlock, RowButton, Screen, Small, SwitchRow, TextButton,
} from '../components/ui';
import {BackgroundSettings, ClipboardSettings, FileSharingSettings, NotificationSettings} from '../components/settings';
import SensitiveSettings from '../components/sensitive';
import {setLanguage, useLanguage, useT} from '../I18n';
import {setFewerEffects, useEffects} from '../Look';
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
  const effects = useEffects();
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

      <Group title={t('settings.account')}>
        <RowBlock icon="lock" label={t('sync.account', account)} help={onMove && t('account.older')} />
        {onMove && <RowButton icon="lock" label={t('account.line')} more onPress={onMove} />}
        <RowButton icon="computer" label={t('devices.open')} more onPress={onOpenDevices} />
        <RowButton icon="leave" label={t('signOut.action')} danger onPress={onSignOut} />
      </Group>

      <Group title={t('settings.language')}>
        <RowBlock icon="globe">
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
        </RowBlock>
      </Group>

      <Group title={t('settings.display')}>
        <SwitchRow
          icon="show"
          label={t('settings.fewerEffects')}
          help={t(effects.byItself ? 'settings.fewerEffectsSlow' : 'settings.fewerEffectsHelp')}
          value={effects.less}
          onChange={setFewerEffects}
        />
      </Group>

      <Group title={t('settings.tile')}>
        {tile.canAsk
          ? <RowButton icon="send" label={t('settings.tileAdd')} help={t('settings.tileText')} busy={addingTile} onPress={addTile} />
          : <RowBlock icon="send"><Body>{t('settings.tileText')}</Body><Small>{t('settings.tileManual')}</Small></RowBlock>}
      </Group>

      <Group title={t('settings.history')}>
        <SwitchRow
          icon="history"
          label={t('settings.historyKeep')}
          help={t('settings.historyKeepHelp')}
          value={history.enabled}
          onChange={changeHistory}
        />
        {history.enabled && (
          <SwitchRow
            icon="pin"
            label={t('settings.syncPins')}
            help={t(history.pinsPossible ? 'settings.syncPinsHelp' : 'settings.syncPinsPlain')}
            value={history.syncPins && history.pinsPossible}
            disabled={!history.pinsPossible}
            onChange={history.setSyncPins}
          />
        )}
      </Group>

      <SensitiveSettings sensitive={sensitive} />
      <ClipboardSettings settings={settings} />
      <FileSharingSettings settings={settings} sharing={sharing} />
      <NotificationSettings settings={settings} />

      <TextButton
        onWall
        label={t('settings.advanced')}
        icon={advancedOpen ? 'down' : 'chevron'}
        accessibilityState={{expanded: advancedOpen}}
        onPress={() => onAdvanced(!advancedOpen)}
      />
      {advancedOpen && (
        <>
          <BackgroundSettings settings={settings}>
            <RowButton
              icon="play"
              label={t('settings.battery')}
              help={t('settings.batteryHelp')}
              more
              onPress={() => openSystem(() => notifee.openBatteryOptimizationSettings())}
            />
            <RowButton icon="gear" label={t('settings.power')} more onPress={() => openSystem(() => notifee.openPowerManagerSettings())} />
          </BackgroundSettings>
          <Group title={t('guide.title')}>
            <RowButton icon="text" label={t('guide.open')} help={t('guide.intro')} more onPress={onOpenGuide} />
          </Group>
        </>
      )}

      <Group title={t('settings.about')}>
        <RowBlock icon="logo" label={t('settings.version', {version: APP_VERSION})}>
          {!!updateResult(update, t) && <Small accessibilityLiveRegion="polite">{updateResult(update, t)}</Small>}
        </RowBlock>
        {update.newer && <RowButton icon="down" label={t('update.open')} onPress={update.onOpen} />}
        <RowButton icon="sync" label={t('update.check')} disabled={update.result === 'checking'} onPress={update.onCheck} />
        <RowButton icon="text" label={t('settings.help')} more onPress={() => openLink(links.help)} />
        <RowButton icon="alert" label={t('report.open')} more onPress={onOpenReport} />
        <RowButton icon="file" label={t('licences.title')} more onPress={onOpenLicences} />
        <RowButton icon="computer" label={t('settings.server')} more onPress={() => openLink(links.server)} />
        <RowButton icon="link" label={t('settings.source')} more onPress={() => openLink(links.source)} />
        {!!links.donate && <RowButton icon="link" label={t('settings.donate')} more onPress={() => openLink(links.donate)} />}
      </Group>
    </Screen>
  );
}
