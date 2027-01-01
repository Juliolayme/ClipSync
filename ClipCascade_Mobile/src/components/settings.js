// Groups of settings used both before signing in and on the Settings screen.
// `settings` comes from App.js: {data, set, disabled, limit, folder, certificate}.
import {useEffect, useRef, useState} from 'react';
import {Keyboard, StyleSheet, View} from 'react-native';
import {Sheet, SheetActions} from './Sheet';
import {Body, Card, Field, Group, RowBlock, Small, SwitchRow, TextButton} from './ui';
import {LIMIT_UNITS, NO_LOCAL_LIMIT} from '../ClipboardLimit';
import {downloadDirectoryLabel} from '../DownloadDirectory';
import {folderLabel} from '../FileSharing';
import {useT} from '../I18n';

// A plain function and not a component, so that a group sees each row.
const preference = (settings, field, icon, label, help) => (
  <SwitchRow
    key={field}
    icon={icon}
    label={label}
    help={help}
    value={settings.data[field] === 'true'}
    disabled={settings.disabled}
    onChange={value => settings.set(field, String(value))}
  />
);

function SizeLimit({limit, disabled}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const opener = useRef(null);
  const {draft, error, onChange} = limit;
  const unitLabel = unit =>
    unit === NO_LOCAL_LIMIT ? t('settings.limitNone') : unit === 'Bytes' ? t('settings.limitBytes') : unit;
  const close = () => setOpen(false);
  return (
    <RowBlock icon="image" label={t('settings.limit')} help={t('settings.limitHelp')}>
      {draft.unit !== NO_LOCAL_LIMIT && (
        <Field
          label={t('settings.limitAmount')}
          keyboardType="decimal-pad"
          editable={!disabled}
          value={draft.amount}
          error={error ? t('settings.limitInvalid') : ''}
          onChangeText={amount => {
            if (/^[0-9]*\.?[0-9]*$/.test(amount)) onChange({...draft, amount});
          }}
        />
      )}
      <TextButton
        view={opener}
        label={unitLabel(draft.unit)}
        icon="down"
        accessibilityLabel={`${t('settings.limitUnit')}: ${unitLabel(draft.unit)}`}
        disabled={disabled}
        onPress={() => {
          Keyboard.dismiss();
          setOpen(true);
        }}
      />
      {open && (
        <Sheet title={t('settings.limitUnit')} opener={opener} onClose={close}>
          <SheetActions
            onClose={close}
            actions={[NO_LOCAL_LIMIT, ...Object.keys(LIMIT_UNITS)].map(unit => ({
              label: unitLabel(unit),
              icon: draft.unit === unit ? 'check' : 'file',
              selected: draft.unit === unit,
              onPress: () => onChange({amount: unit === NO_LOCAL_LIMIT ? '' : draft.amount, unit}),
            }))}
          />
        </Sheet>
      )}
    </RowBlock>
  );
}

function DownloadFolder({folder, disabled}) {
  const t = useT();
  const off = disabled || folder.busy;
  return (
    <RowBlock icon="folder" label={t('settings.folder')} help={downloadDirectoryLabel(folder.uri)}>
      <View style={styles.actions}>
        <TextButton
          label={folder.uri ? t('settings.folderChange') : t('settings.folderChoose')}
          disabled={off}
          onPress={folder.choose}
        />
        {!!folder.uri && <TextButton label={t('settings.folderClear')} disabled={off} onPress={folder.clear} />}
      </View>
    </RowBlock>
  );
}

export function ClipboardSettings({settings}) {
  const t = useT();
  return (
    <>
      <Group title={t('settings.clipboard')}>
        {preference(settings, 'send_clipboard', 'send', t('settings.send'), t('settings.sendHelp'))}
        {preference(settings, 'receive_clipboard', 'copy', t('settings.receive'), t('settings.receiveHelp'))}
        {preference(settings, 'enable_image_sharing', 'image', t('settings.images'))}
        {preference(settings, 'enable_file_sharing', 'file', t('settings.files'))}
        <SizeLimit limit={settings.limit} disabled={settings.disabled} />
        <DownloadFolder folder={settings.folder} disabled={settings.disabled} />
      </Group>
      <Small style={styles.note}>{t('settings.sensitiveNote')}</Small>
    </>
  );
}

// `sharing` is {support, name, model, onName}.
export function FileSharingSettings({settings, sharing}) {
  const t = useT();
  const [name, setName] = useState(sharing.name);
  const save = useRef(null);
  save.current = () => sharing.onName(name);
  // Also when the person closes the keyboard or goes to another tab while still typing.
  useEffect(() => {
    const keyboard = Keyboard.addListener('keyboardDidHide', () => save.current());
    return () => {
      keyboard.remove();
      save.current();
    };
  }, []);
  if (sharing.support === 'no') {
    return (
      <Card title={t('settings.sharing')}>
        <Body muted>{t('settings.sharingOldServer')}</Body>
      </Card>
    );
  }
  return (
    <>
      <Group title={t('settings.sharing')}>
        {preference(settings, 'receive_files', 'folder', t('settings.receiveFiles'), t('settings.receiveFilesHelp'))}
        <RowBlock>
          <Field
            label={t('settings.deviceName')}
            help={t('settings.deviceNameHelp')}
            value={name}
            placeholder={sharing.model}
            maxLength={64}
            returnKeyType="done"
            onChangeText={setName}
            onEndEditing={() => save.current()}
          />
        </RowBlock>
      </Group>
      <Small style={styles.note}>{t('settings.receivedFolder', {folder: folderLabel(settings.folder.uri)})}</Small>
    </>
  );
}

export function NotificationSettings({settings}) {
  const t = useT();
  return (
    <Group title={t('settings.notifications')}>
      {preference(settings, 'enable_websocket_status_notification', 'sync', t('settings.notifyConnection'))}
      {preference(settings, 'download_notifications', 'folder', t('settings.notifyDownloads'))}
      {preference(settings, 'update_notifications', 'bell', t('settings.notifyUpdates'), t('settings.notifyUpdatesHelp'))}
    </Group>
  );
}

// children: more rows.
export function BackgroundSettings({settings, children}) {
  const t = useT();
  return (
    <Group title={t('settings.background')}>
      {preference(settings, 'enable_periodic_checks', 'sync', t('settings.periodic'), t('settings.periodicHelp'))}
      {preference(settings, 'relaunch_on_boot', 'phone', t('settings.boot'), t('settings.bootHelp'))}
      {children}
    </Group>
  );
}

// Only shown before signing in: these values take part in the sign-in itself.
export function SecuritySettings({settings}) {
  const t = useT();
  const {data, set, disabled, certificate} = settings;
  // An account with its own key is always encrypted and has no use for these.
  const older = !settings.hasOwnKey;
  return (
    <Group title={t('settings.security')}>
      {older && preference(settings, 'cipher_enabled', 'lock', t('settings.encryption'), t('settings.encryptionHelp'))}
      {older && (
        <RowBlock key="older">
          <Field
            label={t('settings.rounds')}
            help={t('settings.roundsHelp')}
            keyboardType="number-pad"
            editable={!disabled}
            value={data.hash_rounds}
            onChangeText={text => {
              if (/^\d*$/.test(text)) set('hash_rounds', text);
            }}
          />
          <Field
            label={t('settings.salt')}
            help={t('settings.saltHelp')}
            editable={!disabled}
            value={data.salt}
            onChangeText={text => set('salt', text)}
            autoCapitalize="none"
            autoCorrect={false}
          />
        </RowBlock>
      )}
      {older && preference(settings, 'save_password', 'check', t('settings.savePassword'), t('settings.savePasswordHelp'))}
      <RowBlock key="certificate" icon="file" label={t('settings.ca')}>
        <Small numberOfLines={1} ellipsizeMode="middle">
          {data.ssl_ca_bundle ? data.ssl_ca_bundle_name || t('settings.caName') : t('settings.caDefault')}
        </Small>
        <Small>{t('settings.caHelp')}</Small>
        <View style={styles.actions}>
          <TextButton
            label={data.ssl_ca_bundle ? t('settings.caReplace') : t('settings.caImport')}
            disabled={disabled}
            onPress={certificate.add}
          />
          {!!data.ssl_ca_bundle && (
            <TextButton label={t('settings.caRemove')} danger disabled={disabled} onPress={certificate.remove} />
          )}
        </View>
      </RowBlock>
    </Group>
  );
}

const styles = StyleSheet.create({
  note: {marginTop: 8, marginHorizontal: 4},
  actions: {flexDirection: 'row', flexWrap: 'wrap', columnGap: 16},
});
