// Making a link for the chosen files, and the way to all links. For the screen
// for sending; the links themselves are on screens/LinksScreen.js.
import {useState} from 'react';
import {StyleSheet, View} from 'react-native';
import {Body, Button, Choices, Group, RowButton, Small} from './ui';
import {DAY, DOWNLOADS, TIMES, linkProblem, linksOf} from '../LinkRules';
import {useT} from '../I18n';

export function LinkTimes({value, onChange}) {
  const t = useT();
  return (
    <View style={styles.choice}>
      <Body>{t('links.lasts')}</Body>
      <Choices label={t('links.lasts')} options={TIMES.map(([seconds, key]) => ({value: seconds, label: t(key)}))} value={value} onChange={onChange} />
    </View>
  );
}

// The button that leads to all links says when something waits there.
export function MyLinks({sharing, onOpen}) {
  const t = useT();
  const {requests} = linksOf(sharing);
  return (
    <Group>
      <RowButton icon="link" label={t('links.title')} more onPress={onOpen}
        help={requests.length > 0 ? t('links.waiting', {count: requests.length}) : undefined} />
    </Group>
  );
}

function Choice({sharing, onMake}) {
  const t = useT();
  const [seconds, setSeconds] = useState(DAY);
  const [downloads, setDownloads] = useState(0);
  return (
    <View>
      <LinkTimes value={seconds} onChange={setSeconds} />
      <View style={styles.choice}>
        <Body>{t('links.downloads')}</Body>
        <Choices
          label={t('links.downloads')}
          options={DOWNLOADS.map(count => ({value: count, label: count ? String(count) : t('links.noLimit')}))}
          value={downloads}
          onChange={setDownloads}
        />
      </View>
      <Body style={styles.choice}>{t('links.anybody')}</Body>
      {linksOf(sharing).local && <Small style={styles.help}>{t('links.local')}</Small>}
      <Button label={t('links.makeNow')} onPress={() => onMake(seconds, downloads)} />
    </View>
  );
}

// `chosen`: whether there is something to make a link for. onMake(seconds, downloads)
export function NewLink({sharing, running, chosen, onMake}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const problem = linkProblem(sharing, running);
  const possible = chosen && !problem;
  const make = (...choice) => {
    setOpen(false);
    onMake(...choice);
  };
  return (
    <View>
      <Button
        icon="link"
        label={t('links.make')}
        disabled={!possible}
        accessibilityState={{disabled: !possible, expanded: open && possible}}
        onPress={() => setOpen(value => !value)}
      />
      {(!problem || problem === 'wait') && <Small style={styles.help}>{t('links.makeHelp')}</Small>}
      {!!problem && problem !== 'wait' && <Body style={styles.help}>{t(`links.problem.${problem}`)}</Body>}
      {open && possible && <Choice sharing={sharing} onMake={make} />}
    </View>
  );
}

const styles = StyleSheet.create({
  help: {marginTop: 4, marginHorizontal: 4},
  choice: {marginTop: 12},
});
