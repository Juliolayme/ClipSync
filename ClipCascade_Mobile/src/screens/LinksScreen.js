// All links of the account, and what strangers have sent through one: each
// waits here for a yes or a no. The state comes from held/HeldLinks.kt.
import {useEffect, useState} from 'react';
import {Alert, Share, StyleSheet, useWindowDimensions, View} from 'react-native';
import {Banner, Body, Button, Card, Choices, Heading, PageHeader, Pair, Screen, Small, Waiting} from '../components/ui';
import {LinkTimes} from '../components/links';
import ListRow from '../components/ListRow';
import QrPicture from '../components/QrPicture';
import {CurrentTransfers} from '../components/transfers';
import {useFreshHeld} from '../FileSharing';
import {fileNames, formatBytes, isFromLink, isLink} from '../FileSharingRules';
import {useLanguage, useT} from '../I18n';
import {
  DAY, inboxFacts, inboxName, linkFacts, linkName, linkProblem, linksOf, requestFacts, roomChoices, usualRoom,
} from '../LinkRules';
import {answerRequest, copyLink, linkAddress, linksSeen, makeReceiveLink, removeAllLinks, removeLink} from '../Links';

// What others get, once it is here. '' when this phone does not have it.
const useAddress = id => {
  const [address, setAddress] = useState(null);
  useEffect(() => {
    let open = true;
    linkAddress(id).catch(() => null).then(text => { if (open) setAddress(text ?? ''); });
    return () => { open = false; };
  }, [id]);
  return address;
};

const useCopy = (resend, notify) => {
  const t = useT();
  return async address => {
    try {
      const sent = await copyLink(await address, resend);
      notify(t(sent ? 'history.copiedAndSent' : 'history.copiedNotice'), 'ok');
    } catch {
      notify(t('links.copyFailed'), 'danger');
    }
  };
};

/* ---- What somebody has sent ---- */

function Request({request, first}) {
  const t = useT();
  const {language} = useLanguage();
  const name = fileNames(request, t);
  return (
    <Card title={t('links.requestTitle')}>
      <Body style={styles.strong}>{name}</Body>
      <Small>{requestFacts(request, t, language)}</Small>
      <Body style={styles.gap}>{request.from ? t('links.requestFrom', {name: request.from}) : t('links.requestUnnamed')}</Body>
      <Body muted style={styles.gap}>{t('links.stranger')}</Body>
      <Pair>
        <Button
          kind={first ? 'accent' : 'plain'}
          label={t('pair.accept')}
          accessibilityLabel={`${t('pair.accept')}: ${name}`}
          onPress={() => answerRequest(request.id, true)}
        />
        <Button
          label={t('pair.decline')}
          accessibilityLabel={`${t('pair.decline')}: ${name}`}
          onPress={() => answerRequest(request.id, false)}
        />
      </Pair>
    </Card>
  );
}

/* ---- The list ---- */

// A tap shows the link, and the sheet has the rest. One that has ended can do neither.
function Row({entry, name, icon, facts, open, onOpen, onShow, onCopy, onRemove}) {
  const t = useT();
  const lasts = !entry.end && !entry.removing;
  const usable = entry.own && lasts;
  return (
    <ListRow
      icon={icon}
      title={name}
      hint={usable ? t('links.show') : undefined}
      open={open}
      onPress={usable ? () => onShow(entry.id) : undefined}
      onMore={lasts ? () => onOpen(open ? '' : entry.id) : undefined}
      actions={[
        usable && {label: t('links.show'), icon: 'show', onPress: () => onShow(entry.id)},
        usable && {label: t('history.copy'), icon: 'copy', onPress: () => onCopy(linkAddress(entry.id))},
        {label: t('history.delete'), icon: 'trash', danger: true, onPress: () => onRemove(entry)},
      ]}
    >
      <Body style={styles.name}>{name}</Body>
      {facts.map(fact => <Small key={fact}>{fact}</Small>)}
      {entry.removing && <Small accessibilityLiveRegion="polite">{t('links.removing')}</Small>}
    </ListRow>
  );
}

function List({sharing, running, resend, onShow, onNew, onBack, notify}) {
  const t = useT();
  const {language} = useLanguage();
  const [openId, setOpenId] = useState('');
  const problem = linkProblem(sharing, running);
  const {links, inboxes, requests, used, limit} = linksOf(running ? sharing : {});
  const now = Date.now();
  useEffect(() => linksSeen, []);

  const ask = (title, text, action, onPress) => Alert.alert(t(title), t(text), [
    {text: t('common.cancel'), style: 'cancel'},
    {text: t(action), style: 'destructive', onPress},
  ], {cancelable: true});
  const remove = ({id, waiting}) => (waiting > 0
    ? ask('links.removeWaiting', 'links.removeWaitingText', 'history.delete', () => removeLink(id)) : removeLink(id));
  const row = {onOpen: setOpenId, onShow, onCopy: useCopy(resend, notify), onRemove: remove};

  return (
    <Screen>
      <PageHeader title={t('links.title')} onBack={onBack} />
      {problem === 'wait' && <Waiting text={t('shareOff.asking')} />}
      {!!problem && problem !== 'wait' && <Banner tone="warn">{t(`links.problem.${problem}`)}</Banner>}
      {requests.map((request, index) => <Request key={request.id} request={request} first={index === 0} />)}
      <CurrentTransfers transfers={sharing.transfers.filter(transfer => isLink(transfer) || isFromLink(transfer))} />
      {(!problem || links.length > 0) && (
        <>
          <Heading level="section" style={styles.part}>{t('links.downloadTitle')}</Heading>
          {!links.length && <Body muted style={styles.edge}>{t('links.none')}</Body>}
          {links.map(link => (
            <Row key={link.id} entry={link} icon="link" name={linkName(link, t)} facts={linkFacts(link, t, language, now)}
              open={openId === link.id} {...row} />
          ))}
        </>
      )}
      {(!problem || inboxes.length > 0) && (
        <>
          <Heading level="section" style={styles.part}>{t('links.receiveTitle')}</Heading>
          <Body muted style={styles.edge}>{t('links.receiveText')}</Body>
          {inboxes.map(inbox => (
            <Row key={inbox.id} entry={inbox} icon="down" name={inboxName(inbox, t)} facts={inboxFacts(inbox, t, language, now)}
              open={openId === inbox.id} {...row} />
          ))}
          {!problem && <Button icon="plus" label={t('links.receive')} onPress={onNew} />}
        </>
      )}
      {used > 0 && (
        <Small style={[styles.gap, styles.edge]}>{t('links.used', {used: formatBytes(used, language), limit: formatBytes(limit, language)})}</Small>
      )}
      {links.length + inboxes.length > 0 && (
        <Button
          kind="danger"
          label={t('links.removeAll')}
          onPress={() => ask('links.removeAllTitle', 'links.removeAllText', 'links.removeAll', removeAllLinks)}
        />
      )}
    </Screen>
  );
}

/* ---- One link ---- */

function One({id, sharing, resend, onBack, notify}) {
  const t = useT();
  const {language} = useLanguage();
  const {width} = useWindowDimensions();
  const address = useAddress(id);
  const copy = useCopy(resend, notify);
  const {links, inboxes, local} = linksOf(sharing);
  const link = links.find(one => one.id === id);
  const inbox = inboxes.find(one => one.id === id);
  const entry = link ?? inbox;
  const now = Date.now();
  const share = () => Share.share({message: address}).catch(() => notify(t('links.shareFailed'), 'danger'));
  return (
    <Screen>
      <PageHeader title={t(inbox ? 'links.receiveName' : 'links.rowTitle')} onBack={onBack} />
      <Card>
        {!!link && <Body style={styles.strong}>{linkName(link, t)}</Body>}
        {(link ? linkFacts(link, t, language, now) : inbox ? inboxFacts(inbox, t, language, now) : [t('links.ended.gone')])
          .map(fact => <Small key={fact}>{fact}</Small>)}
        {!!entry && !entry.end && !!address && (
          <View>
            <View style={styles.code}>
              <QrPicture text={address} size={Math.min(width - 96, 264)} label={t('links.qrLabel')} />
            </View>
            <Body selectable style={styles.gap}>{address}</Body>
            <Button kind="accent" icon="copy" label={t('history.copy')} onPress={() => copy(address)} />
            <Button icon="share" label={t('links.share')} onPress={share} />
            <Body style={styles.gap}>{t(inbox ? 'links.receiveAnybody' : 'links.anybody')}</Body>
            {local && <Small style={styles.gap}>{t('links.local')}</Small>}
          </View>
        )}
      </Card>
    </Screen>
  );
}

function NewReceiveLink({sharing, onMade, onBack}) {
  const t = useT();
  const {language} = useLanguage();
  const {most: allowed, local} = linksOf(sharing);
  const [seconds, setSeconds] = useState(DAY);
  const [most, setMost] = useState(() => usualRoom(allowed));
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState('');
  const make = async () => {
    setBusy(true);
    setFailed('');
    try {
      onMade(await makeReceiveLink(seconds, most));
    } catch (error) {
      setFailed(['tooMany', 'off'].includes(error?.code) ? error.code : 'offline');
      setBusy(false);
    }
  };
  const sizes = roomChoices(allowed).map(([bytes, isAll]) => {
    const size = formatBytes(bytes, language);
    return {value: bytes, label: isAll ? t('links.receiveAll', {size}) : size};
  });
  return (
    <Screen>
      <PageHeader title={t('links.receiveName')} onBack={onBack} />
      <Card>
        <Body muted>{t('links.receiveText')}</Body>
        <LinkTimes value={seconds} onChange={setSeconds} />
        <Body style={styles.choice}>{t('links.receiveMost')}</Body>
        <Choices label={t('links.receiveMost')} options={sizes} value={most} onChange={setMost} />
        <Body style={styles.choice}>{t('links.receiveAnybody')}</Body>
        {local && <Small style={styles.gap}>{t('links.local')}</Small>}
        {!!failed && <Banner tone="danger">{t(`links.receiveProblem.${failed}`)}</Banner>}
        <Button kind="accent" label={t('links.makeNow')} busy={busy} onPress={make} />
      </Card>
    </Screen>
  );
}

// running  whether sync is on
// show     {id} of a link to show, or '' for all; a new one leads there from wherever the person is
// resend   sends what was just copied to the person's other devices; missing when the server could read it
// back     gets a function while this screen is open
export default function LinksScreen({sharing, running, show, resend, back, onBack, notify}) {
  const [page, setPage] = useState(show.id); // the id of a link, 'new', or '' for all
  const [shown, setShown] = useState(show);
  if (show !== shown) {
    setShown(show);
    setPage(show.id);
  }
  const problem = linkProblem(sharing, running);
  const isNew = page === 'new' && !problem;
  const toList = page ? () => setPage('') : null;
  useFreshHeld();
  useEffect(() => {
    back.current = toList ?? onBack;
    return () => { back.current = null; };
  });

  if (isNew) return <NewReceiveLink sharing={sharing} onMade={setPage} onBack={toList} />;
  if (page && page !== 'new' && running) {
    return <One key={page} id={page} sharing={sharing} resend={resend} onBack={toList} notify={notify} />;
  }
  return (
    <List
      sharing={sharing} running={running} resend={resend}
      onShow={setPage} onNew={() => setPage('new')} onBack={onBack} notify={notify}
    />
  );
}

const styles = StyleSheet.create({
  gap: {marginTop: 8},
  choice: {marginTop: 12},
  strong: {fontWeight: '600'},
  name: {fontWeight: '500'},
  part: {marginTop: 20, marginHorizontal: 4},
  edge: {marginHorizontal: 4},
  code: {marginTop: 16},
});
