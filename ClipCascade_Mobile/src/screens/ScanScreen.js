// Scanning a QR code: why the camera is needed, Android's question, the picture.
// What a code has to look like is up to the caller, so that every feature with
// a code can use this screen.
import {useCallback, useEffect, useRef, useState} from 'react';
import {AppState, Linking, PermissionsAndroid, ScrollView, StyleSheet, View} from 'react-native';
import {Banner, Body, Button, Heading, Screen} from '../components/ui';
import CodeScanner from '../components/CodeScanner';
import {useT} from '../I18n';
import {useEdges} from '../Look';

const CAMERA = PermissionsAndroid.PERMISSIONS.CAMERA;
const FOREIGN_MS = 4000; // how long the note stays after the last look at another code

function Permission({step, refusedText, onAsk, onClose}) {
  const t = useT();
  const first = step === 'why';
  return (
    <Screen>
      <Heading>{t('scan.action')}</Heading>
      {first ? <Body muted>{t('scan.why')}</Body> : (
        <>
          <Banner tone="warn">{refusedText}</Banner>
          {step === 'blocked' && <Body style={styles.advice}>{t('scan.blocked')}</Body>}
        </>
      )}
      {step === 'blocked' ? (
        <Button kind="accent" label={t('scan.settings')} onPress={() => Linking.openSettings().catch(console.warn)} />
      ) : (
        <Button kind="accent" label={first ? t('scan.continue') : t('scan.askAgain')} onPress={onAsk} />
      )}
      <Button label={first ? t('common.cancel') : t('common.close')} onPress={onClose} />
    </Screen>
  );
}

// Where to hold the code. White between black lines shows on every picture.
function Frame({size}) {
  const side = Math.min(size.width, size.height) * 0.72;
  return (
    <View pointerEvents="none" style={[StyleSheet.absoluteFill, styles.middle]}>
      <View style={[styles.frameEdge, {width: side, height: side}]}>
        <View style={styles.frame}>
          <View style={[styles.frameEdge, styles.fill]} />
        </View>
      </View>
    </View>
  );
}

function Picture({text, foreignText, onCode, onClose}) {
  const t = useT();
  const edges = useEdges();
  const [area, setArea] = useState({width: 0, height: 0});
  const [picture, setPicture] = useState({width: 0, height: 0});
  const [hasTorch, setHasTorch] = useState(false);
  const [torch, setTorch] = useState(false);
  const [foreign, setForeign] = useState(false);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const found = useRef(false);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);

  const read = code => {
    if (found.current) return;
    if (onCode(code)) {
      found.current = true;
      return;
    }
    setForeign(true);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setForeign(false), FOREIGN_MS);
  };
  const ready = camera => {
    setFailed(false);
    setHasTorch(camera.torch);
  };
  const tryAgain = () => {
    setFailed(false);
    setAttempt(value => value + 1);
  };

  // Beside each other when the screen is wider than high, so that the picture stays large enough.
  const wide = area.width > area.height;
  return (
    <View
      style={[styles.fill, wide && styles.row]}
      onLayout={({nativeEvent}) => setArea(nativeEvent.layout)}
    >
      <View
        style={styles.picture}
        accessible
        accessibilityRole="image"
        accessibilityLabel={t('scan.picture')}
        onLayout={({nativeEvent}) => setPicture(nativeEvent.layout)}
      >
        <CodeScanner
          key={attempt}
          style={StyleSheet.absoluteFill}
          torch={torch}
          onCode={read}
          onReady={ready}
          onFailed={() => setFailed(true)}
        />
        {!failed && <Frame size={picture} />}
      </View>
      <ScrollView style={wide ? styles.beside : styles.below} contentContainerStyle={[styles.panel, {paddingBottom: edges.bottom + 16}]}>
        <Heading level="page">{t('scan.action')}</Heading>
        <Body muted>{text}</Body>
        {failed && <Banner tone="danger">{t('scan.failed')}</Banner>}
        {foreign && !failed && <Banner tone="warn">{foreignText}</Banner>}
        {failed && <Button kind="accent" label={t('scan.tryAgain')} onPress={tryAgain} />}
        {hasTorch && !failed && (
          <Button label={t(torch ? 'scan.torchOff' : 'scan.torchOn')} onPress={() => setTorch(value => !value)} />
        )}
        <Button label={t('common.cancel')} onPress={onClose} />
      </ScrollView>
    </View>
  );
}

// text         where to point the camera
// foreignText  said when the code is for something else. What it contains is never shown.
// refusedText  how to go on without the camera
// onCode       gets the text of each code and answers whether it was the right one.
//              Then the caller takes this screen away, which closes the camera.
export default function ScanScreen({text, foreignText, refusedText, onCode, onClose}) {
  // 'checking' | 'why' | 'refused' | 'blocked' (Android no longer asks) | 'camera'
  const [step, setStep] = useState('checking');

  const check = useCallback(async () => {
    const allowed = await PermissionsAndroid.check(CAMERA).catch(() => false);
    setStep(before => {
      if (allowed) return 'camera';
      return before === 'checking' || before === 'camera' ? 'why' : before;
    });
  }, []);
  useEffect(() => {
    check();
    // Back from the settings, where it may have been allowed or taken back.
    const subscription = AppState.addEventListener('change', state => { if (state === 'active') check(); });
    return () => subscription.remove();
  }, [check]);

  const ask = async () => {
    const {GRANTED, NEVER_ASK_AGAIN} = PermissionsAndroid.RESULTS;
    const answer = await PermissionsAndroid.request(CAMERA).catch(() => null);
    setStep(answer === GRANTED ? 'camera' : answer === NEVER_ASK_AGAIN ? 'blocked' : 'refused');
  };

  if (step === 'checking') return <Screen />;
  if (step === 'camera') return <Picture text={text} foreignText={foreignText} onCode={onCode} onClose={onClose} />;
  return <Permission step={step} refusedText={refusedText} onAsk={ask} onClose={onClose} />;
}

const styles = StyleSheet.create({
  fill: {flex: 1},
  row: {flexDirection: 'row'},
  picture: {flex: 1, backgroundColor: '#000000', overflow: 'hidden'},
  middle: {alignItems: 'center', justifyContent: 'center'},
  frame: {flex: 1, borderWidth: 3, borderColor: '#ffffff', borderRadius: 9},
  frameEdge: {borderWidth: 1, borderColor: '#000000', borderRadius: 10},
  below: {flexGrow: 0, maxHeight: '55%'},
  beside: {flexGrow: 0, width: '45%'},
  panel: {padding: 16},
  advice: {marginTop: 12},
});
