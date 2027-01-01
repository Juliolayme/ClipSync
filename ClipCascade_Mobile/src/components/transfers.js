// Files on their way to or from another device, on the home screen and on the
// screen for sending. They look the same in both directions.
import {Alert, StyleSheet, View} from 'react-native';
import {Body, Card, Small, TextButton} from './ui';
import {cancelTransfer, dismissTransfer, folderLabel, openReceivedFolder} from '../FileSharing';
import {
  fileNames, isLink, isMoving, isOver, isWaiting, percent, splitTransfers, transferStatus, transferTitle, transferTone, transferWay, waitingTime,
} from '../FileSharingRules';
import {useLanguage, useT} from '../I18n';
import {showLinks} from '../Links';
import {useTheme} from '../theme';

function Progress({transfer, label}) {
  const theme = useTheme();
  const now = percent(transfer);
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

function TransferItem({transfer, first}) {
  const t = useT();
  const theme = useTheme();
  const {language} = useLanguage();
  const title = transferTitle(transfer, t);
  const over = isOver(transfer);
  const way = transferWay(transfer, t);
  const cancel = t(transfer.phase === 'held' ? 'share.heldCancel' : 'common.cancel');

  const openFolder = () => openReceivedFolder(transfer.folder)
    .catch(() => Alert.alert(t('files.openFailedTitle'), `${folderLabel(transfer.folder)}\n\n${t('files.openFailedText')}`));

  return (
    <View style={[styles.item, {borderTopColor: theme.border}, first && styles.first]}>
      <Body style={styles.title}>{title}</Body>
      <Small>{fileNames(transfer, t)}</Small>
      {(isMoving(transfer) || isWaiting(transfer)) && <Progress transfer={transfer} label={title} />}
      <Body
        color={theme[transferTone(transfer)]}
        style={styles.status}
        // Numbers that change all the time would talk over everything else.
        accessibilityLiveRegion={isMoving(transfer) ? 'none' : 'polite'}
      >
        {transferStatus(transfer, t, language, folderLabel)}
      </Body>
      {!!waitingTime(transfer, t) && <Small>{waitingTime(transfer, t)}</Small>}
      {!!way && <Small>{way}</Small>}
      <View style={styles.actions}>
        {!over && transfer.phase !== 'cancelling' && (
          <TextButton
            label={cancel}
            accessibilityLabel={`${cancel}: ${title}`}
            danger
            onPress={() => cancelTransfer(transfer.id)}
          />
        )}
        {over && isLink(transfer) && transfer.outcome === 'done' && (
          <TextButton label={t('links.show')} onPress={() => showLinks(transfer.id)} />
        )}
        {over && !transfer.outgoing && transfer.finishedFiles > 0 && (
          <TextButton label={t('share.openFolder')} onPress={openFolder} />
        )}
        {over && (
          <TextButton
            label={t('share.hide')}
            accessibilityLabel={`${t('share.hide')}: ${title}`}
            onPress={() => dismissTransfer(transfer.id)}
          />
        )}
      </View>
    </View>
  );
}

// The newest on top.
export function TransferList({transfers}) {
  return [...transfers].reverse().map((transfer, index) => <TransferItem key={transfer.id} transfer={transfer} first={index === 0} />);
}

// What is going on now, for the top of a screen, so that nobody has to scroll
// to see it or to cancel it.
export function CurrentTransfers({transfers}) {
  const t = useT();
  const {current} = splitTransfers(transfers);
  if (!current.length) return null;
  return (
    <Card title={t('share.transfers')}>
      <TransferList transfers={current} />
    </Card>
  );
}

const styles = StyleSheet.create({
  item: {borderTopWidth: 1, marginTop: 12, paddingTop: 12},
  first: {borderTopWidth: 0, marginTop: 0, paddingTop: 0},
  title: {fontWeight: '600'},
  status: {marginTop: 4},
  track: {height: 8, borderRadius: 4, marginTop: 8, overflow: 'hidden'},
  bar: {height: 8, borderRadius: 4},
  actions: {flexDirection: 'row', flexWrap: 'wrap', columnGap: 16},
});
