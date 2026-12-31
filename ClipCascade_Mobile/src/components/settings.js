// Groups of settings used both before signing in and on the Settings screen.
// `settings` comes from App.js: {data, set, disabled, limit, folder, certificate}.
import {useEffect, useRef, useState} from 'react';
import {Keyboard, Modal, Pressable, ScrollView, StyleSheet, View} from 'react-native';
import {Body, Card, Field, Heading, Small, SwitchRow, TextButton} from './ui';
import {LIMIT_UNITS, NO_LOCAL_LIMIT} from '../ClipboardLimit';
import {downloadDirectoryLabel} from '../DownloadDirectory';
import {folderLabel} from '../FileSharing';
import {useT} from '../I18n';
import {RADIUS, TOUCH, useTheme} from '../theme';

function Preference({settings, field, label, help}) {
  return (
    <SwitchRow
      label={label}
      help={help}
      value={settings.data[field] === 'true'}
      disabled={settings.disabled}
      onChange={value => settings.set(field, String(value))}
    />
  );
}

function SizeLimit({limit, disabled}) {
  const t = useT();
  const theme = useTheme();
  const [open, setOpen] = useState(false);
  const {draft, error, onChange} = limit;
  const unitLabel = unit =>
    unit === NO_LOCAL_LIMIT ? t('settings.limitNone') : unit === 'Bytes' ? t('settings.limitBytes') : unit;
  return (
    <View style={styles.block}>
      <Body>{t('settings.limit')}</Body>
      <Small>{t('settings.limitHelp')}</Small>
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
        label={unitLabel(draft.unit)}
        icon="down"
        accessibilityLabel={`${t('settings.limitUnit')}: ${unitLabel(draft.unit)}`}
        disabled={disabled}
        onPress={() => {
          Keyboard.dismiss();
          setOpen(true);
        }}
      />
      <Modal visible={open} transparent animationType="fade" onRequestClose={() => setOpen(false)}>
        <Pressable style={styles.backdrop} accessibilityLabel={t('common.close')} onPress={() => setOpen(false)}>
          <View
            accessibilityViewIsModal
            style={[styles.menu, {backgroundColor: theme.surface, borderColor: theme.border}]}
          >
            <Heading level="section">{t('settings.limitUnit')}</Heading>
            <ScrollView>
              {[NO_LOCAL_LIMIT, ...Object.keys(LIMIT_UNITS)].map(unit => (
                <Pressable
                  key={unit}
                  accessibilityRole="radio"
                  accessibilityState={{checked: draft.unit === unit}}
                  style={styles.option}
                  onPress={() => {
                    onChange({amount: unit === NO_LOCAL_LIMIT ? '' : draft.amount, unit});
                    setOpen(false);
                  }}
                >
                  <Body color={draft.unit === unit ? theme.link : theme.text}>{unitLabel(unit)}</Body>
                </Pressable>
              ))}
            </ScrollView>
          </View>
        </Pressable>
      </Modal>
    </View>
  );
}

function DownloadFolder({folder, disabled}) {
  const t = useT();
  const off = disabled || folder.busy;
  return (
    <View style={styles.block}>
      <Body>{t('settings.folder')}</Body>
      <Small>{downloadDirectoryLabel(folder.uri)}</Small>
      <View style={styles.actions}>
        <TextButton
          label={folder.uri ? t('settings.folderChange') : t('settings.folderChoose')}
          disabled={off}
          onPress={folder.choose}
        />
        {!!folder.uri && <TextButton label={t('settings.folderClear')} disabled={off} onPress={folder.clear} />}
      </View>
    </View>
  );
}

export function ClipboardSettings({settings}) {
  const t = useT();
  return (
    <Card title={t('settings.clipboard')}>
      <Preference settings={settings} field="send_clipboard" label={t('settings.send')} help={t('settings.sendHelp')} />
      <Preference settings={settings} field="receive_clipboard" label={t('settings.receive')} help={t('settings.receiveHelp')} />
      <Preference settings={settings} field="enable_image_sharing" label={t('settings.images')} />
      <Preference settings={settings} field="enable_file_sharing" label={t('settings.files')} />
      <Small>{t('settings.sensitiveNote')}</Small>
      <SizeLimit limit={settings.limit} disabled={settings.disabled} />
      <DownloadFolder folder={settings.folder} disabled={settings.disabled} />
    </Card>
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
    <Card title={t('settings.sharing')}>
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
      <Preference settings={settings} field="receive_files" label={t('settings.receiveFiles')} help={t('settings.receiveFilesHelp')} />
      <Small>{t('settings.receivedFolder', {folder: folderLabel(settings.folder.uri)})}</Small>
    </Card>
  );
}

export function NotificationSettings({settings}) {
  const t = useT();
  return (
    <Card title={t('settings.notifications')}>
      <Preference settings={settings} field="enable_websocket_status_notification" label={t('settings.notifyConnection')} />
      <Preference settings={settings} field="download_notifications" label={t('settings.notifyDownloads')} />
      <Preference settings={settings} field="update_notifications" label={t('settings.notifyUpdates')} help={t('settings.notifyUpdatesHelp')} />
    </Card>
  );
}

export function BackgroundSettings({settings, children}) {
  const t = useT();
  return (
    <Card title={t('settings.background')}>
      <Preference settings={settings} field="enable_periodic_checks" label={t('settings.periodic')} help={t('settings.periodicHelp')} />
      <Preference settings={settings} field="relaunch_on_boot" label={t('settings.boot')} help={t('settings.bootHelp')} />
      {children}
    </Card>
  );
}

// Only shown before signing in: these values take part in the sign-in itself.
export function SecuritySettings({settings}) {
  const t = useT();
  const {data, set, disabled, certificate} = settings;
  return (
    <Card title={t('settings.security')}>
      {/* An account with its own key is always encrypted and has no use for these. */}
      {!settings.hasOwnKey && (
        <>
          <Preference settings={settings} field="cipher_enabled" label={t('settings.encryption')} help={t('settings.encryptionHelp')} />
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
          <Preference settings={settings} field="save_password" label={t('settings.savePassword')} help={t('settings.savePasswordHelp')} />
        </>
      )}
      <View style={styles.block}>
        <Body>{t('settings.ca')}</Body>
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
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  block: {marginTop: 12},
  actions: {flexDirection: 'row', flexWrap: 'wrap', columnGap: 16},
  backdrop: {flex: 1, justifyContent: 'center', padding: 24, backgroundColor: 'rgba(0, 0, 0, 0.5)'},
  menu: {borderWidth: 1, borderRadius: RADIUS, padding: 16, maxHeight: '90%', width: '100%', maxWidth: 400, alignSelf: 'center'},
  option: {minHeight: TOUCH, justifyContent: 'center', paddingVertical: 8},
});
