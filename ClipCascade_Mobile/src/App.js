import {useCallback, useEffect, useRef, useState} from 'react';
import {
  AccessibilityInfo,
  ActivityIndicator,
  Alert,
  Animated,
  AppState,
  BackHandler,
  DeviceEventEmitter,
  Easing,
  Linking,
  NativeModules,
  PermissionsAndroid,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import notifee from '@notifee/react-native';
import {pbkdf2} from '@react-native-module/pbkdf2';
import {Buffer} from 'buffer';
import {pick, errorCodes, isErrorWithCode} from '@react-native-documents/picker';
import {sha3_512} from 'js-sha3';
import {DOMParser} from 'react-native-html-parser';

import {forgetUnreadableData, getDataFromAsyncStorage, setDataInAsyncStorage} from './AsyncStorageManagement';
import StartForegroundService from './StartForegroundService';
import {stopServiceRun} from './ServiceLifecycle';
import {serviceStatus} from './ServiceStatus';
import {discoverServer} from './ServerDiscovery';
import {accountServer, checkLogin, noteLogin, noteOlderLogin, readNote} from './Account';
import {Move, Secrets, checkFields, signInToAccount} from './AccountSignIn';
import {serversToOffer} from './ServerFinder';
import {mayBePlain, parseServerAddress} from './ServerAddress';
import {authenticateSession} from './LoginSession';
import {loginFailureReason, isWorthRetrying} from './LoginErrors';
import {parseLinkCode} from './LinkCode';
import {signInWithLink} from './LinkSession';
import {NO_LOCAL_LIMIT, formatClipboardLimit, parseClipboardLimit} from './ClipboardLimit';
import {APP_VERSION} from './AppVersion';
import {openInitialDownloadNotification} from './DownloadNotifications';
import {
  getDownloadDirectory, clearDownloadDirectory, chooseDownloadDirectory, resolveDownloadDirectory,
} from './DownloadDirectory';
import {
  checkForUpdates, checkNow, openDownloadPage, presentUpdate, remindLater, setUpdateFocused, setUpdatesWanted, skipUpdate,
  subscribeToUpdates,
} from './UpdateChecker';
import {
  DEVICE_PREFERENCE_FIELDS, isValidClipboardLimit, readSensitiveMode, saveClipboardLimit, saveDeviceName, saveDevicePreference,
  saveSensitiveMode,
  waitForPreferenceWrites,
} from './DevicePreferences';
import {clearHistory, measured, refreshHistory, showSensitive, useUndo} from './ClipboardHistory';
import {noteSignIn, noteStatus} from './FaultReport';
import {fileErrorKey} from './FileErrors';
import {forgetHeldBack, useHeldBack} from './HeldBack';
import {deviceNameChanged, offerContent, phoneModel, useFileSharing} from './FileSharing';
import {forgetReceiveLinks, showLinks, takeWantedLinks} from './Links';
import {recentTransfers} from './FileSharingRules';
import {linksOf} from './LinkRules';
import {forgetArrivals, pauseSync, resumeSync, usePause} from './Pause';
import {describeTransfer} from './ShareRules';
import {canShareByCode, checkSharing, closeSharing, isSharing, sendToSomeone, takeNews, useShare} from './ShareSession';
import {refreshLanguage, useT} from './I18n';
import {has, PageEnd, refreshEdges, useEdges, useStill} from './Look';
import {FONT, TOUCH, useTheme} from './theme';
import Icon from './components/Icon';
import {hasCamera} from './components/CodeScanner';
import {Drop, Enter, GlassHost, Pane, Press} from './components/Glass';
import {UndoNote} from './components/history';
import {MyLinks} from './components/links';
import {closeSheet, SheetHost, useSheetOpen} from './components/Sheet';
import {Body, Heading} from './components/ui';
import SignInScreen from './screens/SignInScreen';
import LinkScreen from './screens/LinkScreen';
import LinksScreen from './screens/LinksScreen';
import ScanScreen from './screens/ScanScreen';
import HomeScreen from './screens/HomeScreen';
import NewPasswordScreen from './screens/NewPasswordScreen';
import SendFilesScreen from './screens/SendFilesScreen';
import HistoryScreen from './screens/HistoryScreen';
import SettingsScreen from './screens/SettingsScreen';
import ShareOffScreen from './screens/ShareOffScreen';
import ShareScreen from './screens/ShareScreen';
import BackgroundGuideScreen from './screens/BackgroundGuideScreen';
import DevicesScreen from './screens/DevicesScreen';
import FaultReportScreen from './screens/FaultReportScreen';
import LicencesScreen from './screens/LicencesScreen';

const isCancel = error =>
  isErrorWithCode(error) && error.code === errorCodes.OPERATION_CANCELED;

/*
 * ClipCascade files to copy into a React Native 0.80.2 project named ClipCascade.
 * Paths are relative to ClipCascade_Mobile/src; copy folder entries recursively.
 * Keep the generated project boilerplate and local debug signing setup.
 * Merge the listed build configuration with your local signing configuration.
 * Apply the non-secret settings from android/gradle.properties.ci to the new
 * project's gradle.properties, including newArchEnabled=false and hermesEnabled=true.
 * Install package.json dependencies after copying. Private signing files are excluded.
 *
 * Shared JavaScript app code
 * (folder) components/
 * (folder) screens/
 * (folder) share/
 * (folder) assets/
 * (file) Account.js
 * (file) AccountNotes.js
 * (file) AccountServer.js
 * (file) AccountSignIn.js
 * (file) App.js
 * (file) AppVersion.js
 * (file) AsyncStorageManagement.js
 * (file) BinaryProtocol.js
 * (file) ClipboardHistory.js
 * (file) ClipboardLimit.js
 * (file) ClipboardPreparation.js
 * (file) DevicePreferences.js
 * (file) DownloadDirectory.js
 * (file) DownloadNotifications.js
 * (file) FaultReport.js
 * (file) FaultRules.js
 * (file) FileErrors.js
 * (file) FileSharing.js
 * (file) FileSharingRules.js
 * (file) FileTransfer.js
 * (file) HeadlessTask.js
 * (file) HeldBack.js
 * (file) HistoryMarks.js
 * (file) HistoryRules.js
 * (file) I18n.js
 * (file) InboundFiles.js
 * (file) LinkCleaner.js
 * (file) LinkCode.js
 * (file) LinkRules.js
 * (file) Links.js
 * (file) LinkSession.js
 * (file) LoginErrors.js
 * (file) LoginSession.js
 * (file) Look.js
 * (file) Pause.js
 * (file) RelayRecipients.js
 * (file) SealedLine.js
 * (file) SensitiveRules.js
 * (file) ServerAddress.js
 * (file) ServerDiscovery.js
 * (file) ServiceLifecycle.js
 * (file) ServiceStatus.js
 * (file) ShareRules.js
 * (file) ShareSession.js
 * (file) ShareTools.js
 * (file) SignedInDevices.js
 * (file) SnippetRules.js
 * (file) Snippets.js
 * (file) StartForegroundService.js
 * (file) StompShutdown.js
 * (file) StompSocket.js
 * (file) Strings.js
 * (file) SyncStatus.js
 * (file) theme.js
 * (file) TransferLimits.js
 * (file) UpdateChecker.js
 * (file) WebSocketStatus.js
 * (file) index.js
 *
 * Android native code
 * (file) android/app/src/main/aidl/com/clipcascade/IPermissionGrantService.aidl
 * (folder) android/app/src/main/aidl/com/clipcascade/reading/
 * (file) android/app/src/main/java/com/clipcascade/AppLanguage.kt
 * (file) android/app/src/main/java/com/clipcascade/AppToolsModule.kt
 * (file) android/app/src/main/java/com/clipcascade/AsyncStorageBridge.kt
 * (file) android/app/src/main/java/com/clipcascade/BootReceiver.kt
 * (file) android/app/src/main/java/com/clipcascade/ClipboardContent.kt
 * (file) android/app/src/main/java/com/clipcascade/ClipboardFloatingActivity.kt
 * (file) android/app/src/main/java/com/clipcascade/ClipboardListenerModule.kt
 * (file) android/app/src/main/java/com/clipcascade/ClipboardListenerPackage.kt
 * (file) android/app/src/main/java/com/clipcascade/ClipboardObservations.kt
 * (file) android/app/src/main/java/com/clipcascade/EncryptedFolder.kt
 * (file) android/app/src/main/java/com/clipcascade/HeadlessTaskService.kt
 * (file) android/app/src/main/java/com/clipcascade/HistoryModule.kt
 * (file) android/app/src/main/java/com/clipcascade/HistoryStore.kt
 * (file) android/app/src/main/java/com/clipcascade/MainActivity.kt
 * (file) android/app/src/main/java/com/clipcascade/MainApplication.kt
 * (file) android/app/src/main/java/com/clipcascade/NativeBridgeModule.kt
 * (file) android/app/src/main/java/com/clipcascade/NativeBridgePackage.kt
 * (file) android/app/src/main/java/com/clipcascade/NativeStompSocket.kt
 * (file) android/app/src/main/java/com/clipcascade/PendingShares.kt
 * (file) android/app/src/main/java/com/clipcascade/PermissionGrantService.kt
 * (file) android/app/src/main/java/com/clipcascade/ProtectedStorage.kt
 * (file) android/app/src/main/java/com/clipcascade/QuickSend.kt
 * (file) android/app/src/main/java/com/clipcascade/QuickSendActivity.kt
 * (file) android/app/src/main/java/com/clipcascade/QuickSendTileService.kt
 * (file) android/app/src/main/java/com/clipcascade/ScheduleService.kt
 * (file) android/app/src/main/java/com/clipcascade/ServerRequests.kt
 * (file) android/app/src/main/java/com/clipcascade/ServerTls.kt
 * (file) android/app/src/main/java/com/clipcascade/ServerTlsModule.kt
 * (file) android/app/src/main/java/com/clipcascade/ServiceRunRegistry.kt
 * (file) android/app/src/main/java/com/clipcascade/ShizukuPermissionsModule.kt
 * (file) android/app/src/main/java/com/clipcascade/SnippetsModule.kt
 *
 * (folder) android/app/src/main/java/com/clipcascade/files/
 * (folder) android/app/src/main/java/com/clipcascade/find/
 * (folder) android/app/src/main/java/com/clipcascade/held/
 * (folder) android/app/src/main/java/com/clipcascade/keys/
 * (folder) android/app/src/main/java/com/clipcascade/link/
 * (folder) android/app/src/main/java/com/clipcascade/look/
 * (folder) android/app/src/main/java/com/clipcascade/pause/
 * (folder) android/app/src/main/java/com/clipcascade/reading/
 * (folder) android/app/src/main/java/com/clipcascade/report/
 * (folder) android/app/src/main/java/com/clipcascade/scan/
 * (folder) android/app/src/main/java/com/clipcascade/share/
 *
 * App identity and dependencies
 * (file) package.json
 * (file) app.json
 *
 * Android resources and build configuration
 * (file) android/app/src/main/AndroidManifest.xml
 * (folder) android/app/src/main/assets/
 * (folder) android/app/src/main/res/
 * (file) android/app/build.gradle
 * (file) android/build.gradle
 * (file) android/settings.gradle
 * (folder) android/reading/ (also takes ClipCascade_Desktop/src/tessdata of this repository)
 * (file) android/gradle.properties.ci
 *
 */

const MAX_LOGIN_ATTEMPTS = 3;
const FETCH_TIMEOUT = 5000; // 5 seconds
// The original project, for credit and for donations to its author.
const GITHUB_URL = 'https://github.com/Sathvik-Rao/ClipCascade';
const HELP_URL = 'https://github.com/Juliolayme/ClipSync/blob/main/README.md';
const METADATA_URL = 'https://raw.githubusercontent.com/Sathvik-Rao/ClipCascade/main/metadata.json';

const LOOK_NEARBY_MS = [0, 30000, 60000, 90000, 120000]; // after the form has opened

// Before Android 10 nobody can ask for more time to read, so everybody gets more.
const NOTICE_MS = Platform.Version < 29 ? 8000 : 5000;

// The sync service reads these once, when it starts.
const NEEDS_SYNC_RESTART = new Set(['enable_websocket_status_notification']);

const DEFAULTS = {
  cipher_enabled: 'true',
  server_url: '',
  ssl_ca_bundle: '',
  ssl_ca_bundle_name: '',
  websocket_url: '',
  username: '',
  hashed_password: '',
  accountKeyId: '', // the name of the account's own key, see Account.js
  csrf_token: '',
  maxsize: '',
  hash_rounds: '664937',
  salt: '',
  save_password: 'false',
  max_clipboard_size_local_limit_bytes: '',
  relaunch_on_boot: 'false',
  enable_websocket_status_notification: 'false',
  update_notifications: 'true',
  download_notifications: 'true',
  enable_periodic_checks: 'true',
  send_clipboard: 'true',
  receive_clipboard: 'true',
  enable_image_sharing: 'true',
  enable_file_sharing: 'true',
  receive_files: 'true',
  file_device_name: '',
  server_mode: 'P2S',
  stun_url: '',
};

/*
 * Virtual/Helper Async Storage Fields:
 *
 * downloadFiles, filesAvailableToDownload, dirPath, wsStatusMessage, p2pStatusMessage, echo, wsIsRunning,
 * wsConnected (whether the server connection is up: 'true', 'lost' or 'false'),
 * sync_requested (user intent, preserved across unexpected service failures),
 * enableWSButton, password, wsForegroundServiceTerminated,
 * plain_server_accepted (the unprotected address on the internet a person agreed to)
 */

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

const fetchTimeout = async (input, init) => {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT);
  try {
    return await fetch(input, {...init, signal: controller.signal});
  } finally {
    clearTimeout(timer);
  }
};

// The login page is HTML; its hidden field carries the CSRF token.
const parseCsrfToken = html => {
  const inputs = new DOMParser().parseFromString(html, 'text/html').getElementsByTagName('input');
  for (let i = 0; i < inputs.length; i++) {
    if (inputs[i].getAttribute('name') === '_csrf') {
      return inputs[i].getAttribute('value');
    }
  }
  return '';
};

// An empty limit means no limit, so say that instead of an empty box.
const limitDraft = (bytes, display) => {
  const draft = formatClipboardLimit(bytes, display);
  return draft.amount === '' ? {amount: '', unit: NO_LOCAL_LIMIT} : draft;
};

// What an account that has not moved sends when it signs in.
const fastForm = password => sha3_512(password).toLowerCase();

const isNetworkError = error =>
  error?.name === 'AbortError' || /Network request/.test(error?.message || '');

// Generate a PBKDF2 hash to create an encryption key.
const deriveKey = (data, password) => new Promise((resolve, reject) => {
  pbkdf2(
    Buffer.from(password, 'utf8'),
    Buffer.from([data.username, password, data.salt].join(''), 'utf8'),
    Number(data.hash_rounds),
    32,
    'sha256',
    (error, key) => (error ? reject(error) : resolve(key.toString('base64'))),
  );
});

// Floats over the page, which scrolls through behind the glass. onHeight hears how much room that takes.
function TabBar({tab, tabs, onChange, onHeight}) {
  const t = useT();
  const theme = useTheme();
  const edges = useEdges();
  const covered = useSheetOpen();
  return (
    <View
      testID="tabs"
      importantForAccessibility={covered ? 'no-hide-descendants' : 'auto'}
      pointerEvents="box-none"
      style={[styles.tabs, {paddingBottom: edges.bottom + 8, paddingLeft: edges.left + 16, paddingRight: edges.right + 16}]}
      onLayout={({nativeEvent}) => onHeight(nativeEvent.layout.height)}
    >
      <Pane kind="glass" corner={34} accessibilityRole="tablist" style={styles.tabPane}>
        <Drop at={Math.max(0, tabs.findIndex(([name]) => name === tab))} count={tabs.length} gap={5} corner={29} kind="drop" />
        {tabs.map(([name, icon]) => {
          const selected = tab === name;
          const color = selected ? theme.link : theme.muted;
          return (
            <Press
              key={name}
              accessibilityRole="tab"
              accessibilityState={{selected}}
              onPress={() => onChange(name)}
              style={styles.tab}
            >
              <Icon name={icon} color={color} />
              <Text maxFontSizeMultiplier={1.5} style={[styles.tabLabel, {color}]}>{t(`tab.${name}`)}</Text>
            </Press>
          );
        })}
      </Pane>
    </View>
  );
}

const NOTICE_ICONS = {info: 'bell', ok: 'check', warn: 'alert', danger: 'alert'};

function Notice({notice, onClose}) {
  const theme = useTheme();
  const still = useStill();
  const pop = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    if (!notice) return;
    pop.setValue(still ? 1 : 0);
    if (!still) Animated.timing(pop, {toValue: 1, duration: 350, easing: Easing.bezier(0.25, 1.3, 0.4, 1), useNativeDriver: true}).start();
  }, [notice, pop, still]);
  if (!notice) return null;
  const color = notice.tone === 'info' ? theme.link : theme[notice.tone];
  return (
    <Animated.View
      style={{transform: [
        {translateY: pop.interpolate({inputRange: [0, 1], outputRange: [16, 0]})},
        {scale: pop.interpolate({inputRange: [0, 1], outputRange: [0.9, 1]})},
      ]}}
    >
      <Pressable accessibilityRole="alert" accessibilityLiveRegion="polite" onPress={onClose} style={styles.notice}>
        <Pane kind="glass" corner={26} style={styles.noticePane}>
          <Icon name={NOTICE_ICONS[notice.tone]} color={color} size={22} />
          <Body style={styles.noticeText}>{notice.text}</Body>
        </Pane>
      </Pressable>
    </Animated.View>
  );
}

// The page and the wall. Out of reach for a screen reader while a sheet lies over it.
function Page({children}) {
  const edges = useEdges();
  const covered = useSheetOpen();
  return (
    <GlassHost style={styles.content} importantForAccessibility={covered ? 'no-hide-descendants' : 'auto'}>
      <View style={[styles.content, {paddingTop: edges.top, paddingLeft: edges.left, paddingRight: edges.right}]}>{children}</View>
      {/* What scrolls fades out below the clock and behind Android's lower bar. */}
      <View pointerEvents="none" style={StyleSheet.absoluteFill}>
        <Pane kind="top" corner={0} style={[styles.edge, {top: edges.top, height: 14}]} />
        {edges.bottom > 0 && <Pane kind="bottom" corner={edges.bottom} style={[styles.edge, {bottom: 0, height: edges.bottom + 18}]} />}
      </View>
    </GlassHost>
  );
}

const TABS = [['home', 'sync'], ['history', 'history'], ['share', 'share'], ['settings', 'gear']];

// Main App
export default function App() {
  const {NativeBridgeModule, AppTools} = NativeModules;
  const t = useT();
  const theme = useTheme();
  const edges = useEdges();
  const [tabsHeight, setTabsHeight] = useState(100); // until it is measured

  // 'loading' | 'signIn' | 'main' | 'failed'
  const [phase, setPhase] = useState('loading');
  const [loadingText, setLoadingText] = useState('start.loading');
  // Android can take the screens away and bring them back while two devices are connected.
  const [tab, setTab] = useState(() => (isSharing() ? 'share' : 'home'));
  const [guideOpen, setGuideOpen] = useState(false);
  const [devicesOpen, setDevicesOpen] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);
  const [licencesOpen, setLicencesOpen] = useState(false);
  const [sendOpen, setSendOpen] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [notice, setNotice] = useState(null);

  // Without a text: the one that is shown goes.
  const notify = useCallback((text, tone = 'info') => setNotice(text ? {text, tone} : null), []);
  useEffect(() => {
    if (!notice) return undefined;
    let timer;
    let active = true;
    // Longer for people who asked Android for more time to read messages.
    AccessibilityInfo.getRecommendedTimeoutMillis(NOTICE_MS).catch(() => NOTICE_MS).then(duration => {
      if (active) timer = setTimeout(() => setNotice(null), duration);
    });
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [notice]);

  const isMountedRef = useRef(true);
  const loginInProgressRef = useRef(false);
  const syncChangeInProgressRef = useRef(false);

  // A code from the computer, see LinkScreen.js. `linkUnderWay` cancels the
  // sign-in that the person has agreed to.
  const [link, setLink] = useState(null);
  const linkUnderWay = useRef(null);
  const linkShownRef = useRef(false);
  const closeLink = useCallback(() => {
    linkUnderWay.current?.abort();
    linkUnderWay.current = null;
    setLink(null);
  }, []);

  const [canScan] = useState(hasCamera);
  const [scanning, setScanning] = useState(false);
  const scanShownRef = useRef(false);
  // Closes the form for a new password.
  const newPasswordRef = useRef(null);
  const shareBack = useRef(null);
  const historyBack = useRef(null);
  const linksBack = useRef(null);

  const [data, setData] = useState(DEFAULTS);
  const [historyEnabled, setHistoryEnabled] = useState(true);
  const [syncPins, setSyncPins] = useState(true);
  const [sensitiveMode, setSensitiveMode] = useState('hide');
  const [historyFilter, setHistoryFilter] = useState('all');
  const [clipboardLimitDraft, setClipboardLimitDraft] = useState(limitDraft(''));
  const [clipboardLimitError, setClipboardLimitError] = useState(false);
  const [donateUrl, setDonateUrl] = useState('');

  /* Going back */
  useEffect(() => {
    const subscription = BackHandler.addEventListener('hardwareBackPress', () => {
      if (closeSheet()) return true;
      if (newPasswordRef.current) {
        newPasswordRef.current();
        return true;
      }
      if (linkShownRef.current) {
        closeLink();
        return true;
      }
      if (scanShownRef.current) {
        setScanning(false);
        return true;
      }
      if (phase === 'signIn' && reportOpen) {
        setReportOpen(false);
        return true;
      }
      if (phase !== 'main') return false;
      if (linksBack.current) {
        linksBack.current();
        return true;
      }
      if (tab === 'share' && shareBack.current) {
        shareBack.current();
        return true;
      }
      if (tab === 'history' && historyBack.current) {
        historyBack.current();
        return true;
      }
      if (tab === 'settings' && guideOpen) {
        setGuideOpen(false);
        return true;
      }
      if (tab === 'settings' && devicesOpen) {
        setDevicesOpen(false);
        return true;
      }
      if (tab === 'settings' && reportOpen) {
        setReportOpen(false);
        return true;
      }
      if (tab === 'settings' && licencesOpen) {
        setLicencesOpen(false);
        return true;
      }
      if (tab !== 'home') {
        setTab('home');
        return true;
      }
      if (sendOpen) {
        setSendOpen(false);
        return true;
      }
      return false; // Android closes the screen; sync keeps running.
    });
    return () => subscription.remove();
  }, [phase, tab, guideOpen, devicesOpen, reportOpen, licencesOpen, sendOpen, closeLink]);

  /* Newer versions */
  const openDownloads = () => openDownloadPage().catch(() => notify(t('update.openFailed')));
  const [update, setUpdate] = useState({});
  useEffect(() => {
    setUpdateFocused(true);
    const unsubscribe = subscribeToUpdates(setUpdate);
    // The sync service may have asked already: they share one answer.
    checkForUpdates();
    const timer = setInterval(() => checkForUpdates(), 60000);
    const state = AppState.addEventListener('change', value => {
      if (value === 'active') {
        setUpdateFocused(true);
        checkForUpdates();
        presentUpdate();
      }
    });
    const focus = AppState.addEventListener('focus', () => {
      setUpdateFocused(true);
      presentUpdate();
    });
    const blur = AppState.addEventListener('blur', () => setUpdateFocused(false));
    return () => {
      unsubscribe();
      clearInterval(timer);
      state.remove();
      focus.remove();
      blur.remove();
    };
  }, []);

  useEffect(() => {
    refreshLanguage();
    refreshEdges();
    openInitialDownloadNotification();
  }, []);

  /* Saved settings */
  const readSavedData = async () => {
    const saved = {...DEFAULTS};
    for (const key in saved) {
      const value = await getDataFromAsyncStorage(key);
      // null means the key was never saved
      if (value !== null) saved[key] = value;
    }
    if (saved.save_password === 'true' && saved.cipher_enabled !== 'true') {
      await getDataFromAsyncStorage('password'); // Migrate a saved login even when the cookie is still valid.
    } else {
      await setDataInAsyncStorage('password', '');
    }
    return saved;
  };

  const saveData = async values => {
    for (const key in values) {
      await setDataInAsyncStorage(key, values[key] ?? '');
    }
  };

  /* Sync service */
  const [running, setRunning] = useState('false');
  const [connection, setConnection] = useState('false');
  const [otherKey, setOtherKey] = useState(false);
  const [syncMessage, setSyncMessage] = useState('');
  const [directMessage, setDirectMessage] = useState('');
  const [isChangingSync, setIsChangingSync] = useState(false);
  const [needsRestart, setNeedsRestart] = useState(false);

  const [filesAvailable, setFilesAvailable] = useState(false);
  const [availableFileCount, setAvailableFileCount] = useState(0);
  const [fileDownloadStatus, setFileDownloadStatus] = useState('');
  const [isDownloadingFiles, setIsDownloadingFiles] = useState(false);
  const [downloadDirectory, setDownloadDirectory] = useState('');

  const clearFiles = async () => {
    await setDataInAsyncStorage('filesAvailableToDownload', 'false');
    await setDataInAsyncStorage('downloadFiles', 'false');
    await setDataInAsyncStorage('dirPath', '');
    if ((await getDataFromAsyncStorage('fileDownloadInProgress')) !== 'true') {
      await setDataInAsyncStorage('fileDownloadStatus', '');
      setFileDownloadStatus('');
    }
    await notifee.cancelNotification('ClipCascade_Download_Files_Notification_Id');
    setFilesAvailable(false);
  };

  const pollServiceFlags = async () => {
    let previous = null;
    const POLL_KEYS = [
      'wsIsRunning',
      'wsConnected',
      'wsStatusMessage',
      'server_mode',
      'p2pStatusMessage',
      'filesAvailableToDownload',
      'availableFileCount',
      'fileDownloadStatus',
      'fileDownloadInProgress',
      'downloadFiles',
      'server_url',
      'server_moved',
      'otherKey',
    ];

    while (isMountedRef.current) {
      const latest = JSON.parse(NativeBridgeModule.getFlagsSync(POLL_KEYS));
      setAvailableFileCount(Number(latest.availableFileCount) || 0);
      setFileDownloadStatus(latest.fileDownloadStatus || '');
      setIsDownloadingFiles(latest.fileDownloadInProgress === 'true' || latest.downloadFiles === 'true');

      if (latest.server_moved === 'true') {
        await setDataInAsyncStorage('server_moved', 'false');
        setData(previous => ({...previous, server_url: latest.server_url}));
        notify(t('sync.serverMoved', {address: latest.server_url.replace(/^https?:\/\//, '')}));
      }

      // Let the action handler display progress while starting/stopping. Apply
      // the next snapshot afterwards, including unexpected service exits.
      if (!syncChangeInProgressRef.current) {
        const status = serviceStatus(latest);
        setRunning(status.running);
        setConnection(latest.wsConnected || 'false');
        setOtherKey(latest.otherKey === 'true' && status.running === 'true');
        if (!previous || status.running !== previous.running || status.message !== previous.message) {
          setSyncMessage(current =>
            status.running === 'false' && current.startsWith('❌') &&
              !status.message.startsWith('❌') ? current : status.message,
          );
        }
        setDirectMessage(status.p2pMessage);
        setFilesAvailable(status.filesAvailable);
        previous = status;
      }
      // Nobody looks at the screen in the background; the service works alone.
      await sleep(AppState.currentState === 'background' ? 2000 : 300);
    }
  };

  const applySync = async on => {
    if ((await getDataFromAsyncStorage('enableWSButton')) !== 'true') return;
    await setDataInAsyncStorage('enableWSButton', 'false');
    try {
      setSyncMessage('');
      setDirectMessage('');
      await clearFiles();
      if (on) {
        await setDataInAsyncStorage('wsStatusMessage', '');
        await setDataInAsyncStorage('p2pStatusMessage', '');
        await setDataInAsyncStorage('wsConnected', 'false');
        const result = await StartForegroundService();
        if (result[0] === false) throw result[1];
      } else {
        setSendOpen(false);
        await stopServiceRun(NativeBridgeModule);
      }
      await NativeBridgeModule.clearImageCache();
      setConnection('false');
      setRunning(String(on));
      setNeedsRestart(false);
    } finally {
      await setDataInAsyncStorage('enableWSButton', 'true');
    }
  };

  // steps: [true] starts, [false] stops, [false, true] restarts.
  const changeSync = async (...steps) => {
    if (syncChangeInProgressRef.current) return;
    syncChangeInProgressRef.current = true;
    setIsChangingSync(true);
    try {
      if (steps.includes(true) && Platform.Version >= 33) {
        // Asked here, where the reason is clear. Sync also works without it.
        await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS).catch(() => {});
      }
      for (const on of steps) await applySync(on);
    } catch (error) {
      setRunning((await getDataFromAsyncStorage('wsIsRunning')) || 'false');
      noteStatus('wsStatusMessage', '❌ Error: ' + error);
      setSyncMessage('❌ Error: ' + error);
    } finally {
      syncChangeInProgressRef.current = false;
      setIsChangingSync(false);
    }
  };

  /* Pausing sync on this phone */
  const pause = usePause();
  const startPause = async minutes => {
    try {
      await pauseSync(minutes);
    } catch {
      notify(t('pause.notSaved'), 'warn');
    }
  };

  /* Sending files to one device */
  const sharing = useFileSharing();
  const canSendFiles = running === 'true' && sharing.support === 'yes';

  // Files shared from another app wait there for a device to be chosen.
  useEffect(() => {
    if (!sharing.shared) return;
    setLinks(null);
    setTab('home');
    setSendOpen(true);
  }, [sharing.shared]);

  // The links for people without an account, over the tab that they were opened on: {id}, or null.
  const [links, setLinks] = useState(null);
  useEffect(() => {
    const show = () => {
      const wanted = takeWantedLinks();
      if (!wanted) return;
      setTab(current => (current === 'share' ? current : 'home'));
      setLinks(wanted);
    };
    const subscription = DeviceEventEmitter.addListener('LINKS_WANTED', show);
    show();
    return () => subscription.remove();
  }, []);

  /* Sharing with somebody else by a code, docs/v1/SHARE.md */
  const share = useShare();
  const canShare = share.support === 'yes' || !!share.session;
  const sharePhase = share.session?.phase;
  const openShare = () => {
    setLinks(null);
    setTab('share');
  };
  const checkShare = useCallback(() => checkSharing(data.server_url), [data.server_url]);

  useEffect(() => {
    if (phase !== 'main' || !data.server_url) return undefined;
    checkSharing(data.server_url);
    const subscription = AppState.addEventListener('change', state => {
      if (state !== 'active') return;
      checkSharing(data.server_url);
      // The notification about it leads here.
      if (takeNews()) openShare();
    });
    return () => subscription.remove();
  }, [phase, data.server_url]);
  // Somebody waits for a yes or a no.
  useEffect(() => { if (sharePhase === 'asking') openShare(); }, [sharePhase]);
  // The person looks at something else in the app. What came stays in the list.
  const latestItem = share.items[0];
  const latestSeen = useRef(null);
  useEffect(() => {
    if (!latestItem || latestSeen.current === latestItem.key) return;
    latestSeen.current = latestItem.key;
    if (latestItem.mine || tab === 'share') return;
    const {transfer, text} = latestItem;
    notify(transfer
      ? t('pair.saidOffer', {name: share.session?.other?.name || t('pair.someone'), what: describeTransfer(transfer, t)})
      : t('pair.saidText', {text: text.slice(0, 100)}));
  }, [latestItem, tab, share.session, notify, t]);

  // While sync is on, its service takes what other apps share. Otherwise this does.
  const mayTakeShares = phase === 'main' && running !== 'true' && !isChangingSync && share.support === 'yes';
  useEffect(() => {
    if (!mayTakeShares) return undefined;
    const take = async () => {
      const content = await NativeBridgeModule.takePendingShare();
      if (!content) return;
      if (content.origin !== 'share') AppTools.finishSend(content.requestId, 'notRunning');
      else if (await canShareByCode()) offerContent(content);
    };
    const subscription = DeviceEventEmitter.addListener('SHARE_AVAILABLE', take);
    take();
    return () => subscription.remove();
  }, [mayTakeShares, NativeBridgeModule, AppTools]);

  const sendByCode = content => {
    sendToSomeone(content);
    setSendOpen(false);
    openShare();
  };

  // Up to Android 9, saving to Downloads needs a permission. The first files
  // may arrive while nobody is there to answer, so ask as soon as it matters.
  const needsStorage = canSendFiles && Platform.Version < 29 && data.receive_files === 'true' && !downloadDirectory;
  useEffect(() => {
    if (needsStorage) {
      PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.WRITE_EXTERNAL_STORAGE).catch(() => {});
    }
  }, [needsStorage]);

  const changeDeviceName = async name => {
    if (name.trim() === data.file_device_name) return;
    try {
      await saveDeviceName(name);
      setData(previous => ({...previous, file_device_name: name.trim()}));
      deviceNameChanged();
    } catch {
      notify(t('settings.saveFailed'), 'danger');
    }
  };

  /* Sending what was just copied */
  const [isSending, setIsSending] = useState(false);

  const sendClipboard = async (confirmed = false) => {
    setIsSending(true);
    let result;
    try {
      result = await AppTools.sendClipboard(confirmed, 'clipboard');
    } catch {
      result = 'failed';
    } finally {
      setIsSending(false);
    }
    if (result === 'sensitive' || result === 'maybeSensitive') {
      Alert.alert(t('send.sensitiveTitle'), t(result === 'sensitive' ? 'send.sensitiveText' : 'sensitive.askText'), [
        {text: t('common.cancel'), style: 'cancel'},
        {text: t('send.sensitiveConfirm'), onPress: () => sendClipboard(true)},
      ], {cancelable: true});
      return;
    }
    notify(t(`send.result.${result}`), result === 'sent' ? 'ok' : 'warn');
  };

  // Something copied from the history goes to the other devices as well.
  const resendFromHistory = useCallback(async () => {
    try {
      return await AppTools.sendClipboard(true, 'history');
    } catch {
      return 'failed';
    }
  }, [AppTools]);

  /* Signing in and out */
  const [password, setPassword] = useState('');
  const [isLoggingIn, setIsLoggingIn] = useState(false);
  const [loginFailure, setLoginFailure] = useState(null);
  const ended = link?.step === 'ended' ? link.reason : '';
  // For a fault report.
  useEffect(() => { if (loginFailure) noteSignIn(loginFailure.reason); }, [loginFailure]);
  useEffect(() => { if (ended) noteSignIn(ended, true); }, [ended]);
  const refusals = useRef({account: '', count: 0});
  // What "Remember the password" kept, after this phone was signed out. It
  // never signs in by itself: that would undo a sign-out on another device.
  const [remembered, setRemembered] = useState(null);
  // Only for the account and the server it was kept for.
  const rememberedHash = remembered && data.server_url === remembered.server_url && data.username === remembered.username
    && data.cipher_enabled !== 'true' ? remembered.passwordHash : '';

  const keptPassword = async ({server_url, username, save_password, cipher_enabled}) => {
    if (save_password !== 'true' || cipher_enabled === 'true') return null;
    const passwordHash = await getDataFromAsyncStorage('password');
    return passwordHash ? {server_url, username, passwordHash} : null;
  };

  // 'valid' | 'invalid' | 'unknown' (the server could not be asked)
  const checkSession = async saved => {
    if (!saved.server_url) return 'invalid';
    try {
      const response = await fetchTimeout(saved.server_url + '/validate-session', {method: 'GET'});
      if (response.status >= 500) return 'unknown';
      return response.ok && (await response.text()) === 'OK' ? 'valid' : 'invalid';
    } catch {
      return 'unknown';
    }
  };

  const fetchCsrfToken = async serverUrl => {
    try {
      const response = await fetchTimeout(serverUrl + '/csrf-token', {method: 'GET'});
      const body = await response.json();
      return (response.ok && body.token) || '';
    } catch {
      return '';
    }
  };

  // What a new session needs to know about its server.
  const readServer = async values => {
    const csrfToken = await fetchCsrfToken(values.server_url);
    return discoverServer({...values, csrf_token: csrfToken}, fetchTimeout);
  };

  // The end of every sign-in: keeps the account and opens the first screen.
  // `key`: {id, keyId} for an account with its own key.
  const finishSignIn = async (values, passwordHash, key = null) => {
    refusals.current = {account: '', count: 0};
    if (values.enable_periodic_checks === 'false') {
      await NativeBridgeModule.stopWorkManager();
    }
    const remember = !key && values.save_password === 'true' && values.cipher_enabled !== 'true';
    await setDataInAsyncStorage('password', remember ? passwordHash : '');
    setPassword('');
    setRemembered(null);
    values = {...values, accountKeyId: '', ...(key && {hashed_password: ''})};
    await saveData(values);
    // The key comes last and in one step. Without it the next connection asks for a new sign-in.
    if (key) {
      await NativeModules.AccountKey.keep(key.id);
      values.accountKeyId = key.keyId;
    } else {
      await NativeModules.AccountKey.forgetKey();
    }
    await noteLogin(values.username, values.server_url, key?.keyId);
    setAccountCheck(null);
    setData(values);
    setSyncMessage('');
    setDirectMessage('');
    setReportOpen(false);
    setTab('home');
    setPhase('main');
  };

  // One attempt. Returns the new settings, or why it did not work. `asked` has what belongs to
  // this sign-in as a whole: the secrets of the password and what the person said to questions.
  const attemptSignIn = async (values, passwordHash, plainPassword, {secrets, answers}) => {
    let key = null;
    try {
      const result = await signInToAccount({
        server: accountServer(values.server_url),
        username: values.username,
        password: plainPassword,
        rememberedForm: passwordHash,
        note: await readNote(values.username),
        answers,
        secrets,
        native: NativeModules.AccountKey,
        fastForm,
        questions: accountQuestions(secrets),
        signIn: form => authenticateSession({
          fetchRequest: fetchTimeout,
          serverUrl: values.server_url,
          username: values.username,
          password: form,
          parseCsrfToken,
        }),
      });
      if (!result.v) return result;
      if (result.v === 2) key = {id: result.id, keyId: result.keyId};
      values = await readServer(values);
    } catch (error) {
      if (isNetworkError(error)) return {failure: {reason: 'network'}};
      if (error?.status) return {failure: {reason: 'page', status: error.status}};
      return {failure: {reason: 'notClipCascade', message: String(error?.message || error)}};
    }
    if (key) return {values, key};
    if (values.cipher_enabled !== 'true') return {values: {...values, hashed_password: ''}};
    try {
      return {values: {...values, hashed_password: await deriveKey(values, plainPassword)}};
    } catch {
      return {failure: {reason: 'encryptionKey'}};
    }
  };

  const failSignIn = (failure, account, probe) => {
    if (failure.reason === 'credentials') {
      refusals.current = refusals.current.account === account
        ? {account, count: refusals.current.count + 1} : {account, count: 1};
    }
    setLoginFailure({
      reason: loginFailureReason({...failure, probe, refusals: refusals.current.count}),
      minutes: failure.minutes,
      // The reason already explains the common cases; the rest helps support.
      technical: ['page', 'submit', 'unverified', 'notClipCascade'].includes(failure.reason) ? failure.message : '',
    });
  };

  // Signing in over plain http:// on the internet shows the sign-in to anyone
  // on the way. Asked once for each address.
  const agreesToPlain = async address => {
    if ((await getDataFromAsyncStorage('plain_server_accepted')) === address) return true;
    const agreed = await new Promise(resolve => {
      Alert.alert(t('login.plainTitle'), t('login.plainText', {server: address}), [
        {text: t('common.cancel'), style: 'cancel', onPress: () => resolve(false)},
        {text: t('login.plainAction'), onPress: () => resolve(true)},
      ], {cancelable: true, onDismiss: () => resolve(false)});
    });
    if (agreed) await setDataInAsyncStorage('plain_server_accepted', address);
    return agreed;
  };

  // Another device than before answers at an address where this phone was signed in.
  const agreesToStranger = address => new Promise(resolve => {
    Alert.alert(t('login.strangerTitle'), t('login.strangerText', {server: address.replace(/^http:\/\//, '')}), [
      {text: t('common.cancel'), style: 'cancel', onPress: () => resolve(false)},
      {text: t('login.strangerAction'), onPress: () => resolve(true)},
    ], {cancelable: true, onDismiss: () => resolve(false)});
  });

  const ask = (title, text, action) => new Promise(resolve => {
    Alert.alert(t(title), t(text), [
      {text: t('common.cancel'), style: 'cancel', onPress: () => resolve(false)},
      {text: t(action), onPress: () => resolve(true)},
    ], {cancelable: true, onDismiss: () => resolve(false)});
  });

  // {submit, close, replaced}: the form for a new password, over everything else.
  const [newPassword, setNewPassword] = useState(null);
  const [makingKey, setMakingKey] = useState(false);
  const newSecrets = () => new Secrets(NativeModules.AccountKey, setMakingKey);

  // What only a person can decide during a sign-in, docs/v1/KEYS.md, section 6.
  const accountQuestions = secrets => ({
    older: () => ask('login.olderWayTitle', 'login.olderWayText', 'login.anyway'),
    unprotected: () => ask('login.olderWayTitle', 'login.unprotectedText', 'login.anyway'),
    newKey: () => ask('login.boxTitle', 'login.boxText', 'login.boxAction'),
    newPassword: (typed, replacement) => new Promise(resolve => {
      const end = result => {
        setNewPassword(null);
        resolve(result);
      };
      setNewPassword({
        replaced: true,
        close: () => end(null),
        submit: async fields => {
          const wrong = await checkFields({next: fields.next, repeated: fields.repeated}, NativeModules.AccountKey, typed);
          if (wrong) return wrong;
          const result = await replacement.submit(fields.next, secrets);
          if (result.done) end(result.otherPassword ? typed : fields.next);
          return result;
        },
      });
    }),
  });

  // Tries again only while the server may still answer.
  const signInAt = async (values, passwordHash, underWay, plain = '') => {
    await NativeModules.ServerTlsModule.configure(values.server_url, values.ssl_ca_bundle);
    let result;
    let probe;
    for (let attempt = 1; attempt <= MAX_LOGIN_ATTEMPTS; attempt++) {
      probe = undefined;
      result = await attemptSignIn(values, passwordHash, password, underWay);
      if (!result.failure || !isWorthRetrying(result.failure)) break;
      probe = await NativeModules.ServerTlsModule.probe(values.server_url);
      if (!['ok', 'timeout'].includes(probe) || (plain && mayBePlain(plain, probe))) break;
    }
    return {...result, probe};
  };

  // Nothing of an earlier sign-in goes to the server that a person has chosen
  // now, and nothing is expected of it: it can be one that was set up anew.
  const forgetSession = async () => {
    await NativeModules.HomeServer.forget();
    await NativeBridgeModule.clearCookies();
  };

  // Servers in this network, while the sign-in form is open.
  const [nearby, setNearby] = useState([]);
  useEffect(() => {
    if (phase !== 'signIn') return undefined;
    let open = true;
    const timers = LOOK_NEARBY_MS.map(delay => setTimeout(async () => {
      if (AppState.currentState === 'background') return;
      const found = await NativeModules.HomeServer.nearby().catch(() => []);
      if (!open || !found.length) return;
      setNearby(known => [...found, ...known.filter(({url}) => !found.some(server => server.url === url))].slice(0, 4));
    }, delay));
    return () => {
      open = false;
      timers.forEach(clearTimeout);
      setNearby([]);
    };
  }, [phase]);

  const signIn = async () => {
    if (loginInProgressRef.current) return;
    const source = data;
    const username = source.username.trim();
    if (!source.server_url || !username || (!password && !rememberedHash)) {
      setLoginFailure({reason: 'missing'});
      return;
    }
    const address = parseServerAddress(source.server_url);
    if (!address) {
      setLoginFailure({reason: 'address'});
      return;
    }
    if (clipboardLimitError || !isValidClipboardLimit(source.max_clipboard_size_local_limit_bytes)) {
      setLoginFailure({reason: 'limit'});
      return;
    }
    if (!hasOwnKey && source.cipher_enabled === 'true' && !(Number(source.hash_rounds) > 0)) {
      setLoginFailure({reason: 'encryptionKey'});
      return;
    }

    loginInProgressRef.current = true;
    setIsLoggingIn(true);
    setLoginFailure(null);
    const underWay = {secrets: newSecrets(), answers: {}};
    try {
      await waitForPreferenceWrites();
      let serverUrl = address.url;
      // Nobody typed https:// here, so the app may offer http:// after it failed.
      const guessed = address.plain !== '' && address.plain !== serverUrl;
      if (address.plain === serverUrl && !(await agreesToPlain(serverUrl))) return;
      const there = await NativeModules.HomeServer.checkAt(serverUrl);
      if (there === 'unreachable') {
        failSignIn({reason: 'network'}, '', await NativeModules.ServerTlsModule.probe(serverUrl));
        return;
      }
      if (there === 'stranger') {
        // A remembered password is for the server it was kept for. Only one that is typed now can go to another.
        if (!password) {
          setLoginFailure({reason: 'stranger'});
          return;
        }
        if (!(await agreesToStranger(serverUrl))) return;
      }
      if (there === 'proven') {
        await NativeBridgeModule.clearCookies(); // Everything that follows still waits for its proof.
      } else {
        await forgetSession();
      }
      const passwordHash = password ? fastForm(password) : rememberedHash;
      const values = {...source, server_url: serverUrl, username};
      setData(previous => ({...previous, username, ...(guessed ? {} : {server_url: serverUrl})}));

      let result = await signInAt(values, passwordHash, underWay, guessed ? address.plain : '');
      if (guessed && result.failure && mayBePlain(address.plain, result.probe)
        && (await NativeModules.ServerTlsModule.probe(address.plain)) === 'ok') {
        if (!(await agreesToPlain(address.plain))) {
          setLoginFailure({reason: 'notSecure'});
          return;
        }
        serverUrl = address.plain;
        result = await signInAt({...values, server_url: serverUrl}, passwordHash, underWay);
      }
      if (result.address) { // The same place, with https:// in place of http://
        serverUrl = result.address;
        result = await signInAt({...values, server_url: serverUrl}, passwordHash, underWay);
      }

      // The server let this phone in, but nobody will use that sign-in.
      if (result.signedIn) await dropSession(serverUrl);
      if (result.cancelled) return;

      if (result.failure) {
        if (result.failure.reason === 'credentials') {
          setPassword('');
          if (!password) setRemembered(null); // It has changed since.
        }
        if (result.failure.reason === 'accountChanged') setRemembered(null);
        failSignIn(result.failure, `${username}@${serverUrl}`, result.probe);
        return;
      }
      if (!result.values) throw new Error('No sign-in');
      await finishSignIn(result.values, passwordHash, result.key);
    } catch (error) {
      setLoginFailure({reason: 'unknown', technical: String(error?.message || error)});
    } finally {
      underWay.secrets.forget();
      loginInProgressRef.current = false;
      setIsLoggingIn(false);
    }
  };

  const tellSignOut = (serverUrl, csrfToken) => {
    const form = new URLSearchParams();
    form.append('_csrf', csrfToken);
    return fetchTimeout(serverUrl + '/logout', {
      method: 'POST',
      headers: {'Content-Type': 'application/x-www-form-urlencoded'},
      body: form.toString(),
    });
  };

  const dropSession = async address => {
    const csrfToken = await fetchCsrfToken(address);
    if (csrfToken) await tellSignOut(address, csrfToken).catch(() => {});
    await NativeBridgeModule.clearCookies().catch(() => {});
  };

  /* Signing in with a code from the computer, docs/v1/LINK.md */

  // The way in for the text of every code, wherever it was scanned. Anybody
  // can make one, so this only shows a question.
  const openLink = text => {
    const code = parseLinkCode(text);
    setScanning(false);
    if (linkUnderWay.current) {
      if (code?.id !== link?.code?.id) notify(t('link.busy'));
      return;
    }
    setLink(code ? {step: 'question', code} : {step: 'ended', reason: 'incomplete'});
  };
  const openScanned = text => {
    if (!parseLinkCode(text)) return false;
    AccessibilityInfo.announceForAccessibility(t('scan.found'));
    openLink(text);
    return true;
  };
  const openLinkRef = useRef(openLink);
  openLinkRef.current = openLink;
  useEffect(() => {
    const take = async () => {
      const text = await NativeModules.DeviceLink.take();
      if (text !== null && isMountedRef.current) openLinkRef.current(text);
    };
    const subscription = DeviceEventEmitter.addListener('LINK_AVAILABLE', take);
    take();
    return () => {
      subscription.remove();
      linkUnderWay.current?.abort();
    };
  }, []);

  // The settings of a normal sign-in, with the account from the code.
  const readLinkedAccount = async ({address, account: linked}) => {
    const session = await checkSession({server_url: address});
    if (session !== 'valid') return {reason: session === 'invalid' ? 'unverified' : 'interrupted'};
    const note = await readNote(linked.username);
    // There is no password here to change, so that is left to a device with a keyboard.
    if (linked.id && note?.replaced.includes(linked.keyId)) return {reason: 'replacedKey'};
    if (!linked.id && note?.v === 2) return {reason: 'olderCode'};
    try {
      return {
        key: linked.id ? {id: linked.id, keyId: linked.keyId} : null,
        values: await readServer({
          ...data,
          server_url: address,
          username: linked.username,
          ...(!linked.id && {
            cipher_enabled: String(linked.encryption),
            hashed_password: linked.key,
            salt: linked.salt,
            hash_rounds: String(linked.hashRounds),
          }),
          websocket_url: '', // of the server before; never a guess for this one
        }),
      };
    } catch (error) {
      return {reason: isNetworkError(error) ? 'interrupted' : 'notClipCascade'};
    }
  };

  const agreeToLink = async () => {
    const {code} = link;
    if (loginInProgressRef.current) return;
    loginInProgressRef.current = true;
    const cancel = new AbortController();
    linkUnderWay.current = cancel;
    // After Cancel the screen may belong to something else already.
    const show = next => { if (!cancel.signal.aborted) setLink(next); };
    setIsLoggingIn(true);
    setLoginFailure(null);
    show({step: 'connecting', code});
    let result;
    let done = false;
    try {
      await waitForPreferenceWrites();
      result = await signInWithLink({
        code,
        name: data.file_device_name || phoneModel(),
        signal: cancel.signal,
        crypto: NativeModules.DeviceLink,
        tls: NativeModules.ServerTlsModule,
        certificate: data.ssl_ca_bundle,
        clearCookies: forgetSession,
        forgetKey: NativeModules.AccountKey.forget,
        agreesToPlain,
        onNumber: number => show({step: 'number', code, number}),
      });
      let {reason} = result;
      if (!reason) {
        const read = await readLinkedAccount(result);
        reason = cancel.signal.aborted ? 'cancelled' : read.reason;
        result.mayBeSignedIn = true;
        if (!reason) {
          await finishSignIn(read.values, '', read.key);
          done = true;
        }
      }
      show(reason && reason !== 'cancelled' ? {step: 'ended', reason} : null);
    } catch {
      show({step: 'ended', reason: 'unknown'});
    } finally {
      if (linkUnderWay.current === cancel) linkUnderWay.current = null;
      if (!done && result?.mayBeSignedIn) {
        await dropSession(result.address);
      }
      if (result?.account?.id) NativeModules.AccountKey.forget(result.account.id); // Also when it is kept by now.
      loginInProgressRef.current = false;
      setIsLoggingIn(false);
    }
    // The person has just said yes on both devices, so there is nothing left to press.
    if (done) changeSync(true);
  };

  // Signing out always works on the phone, even when the server is gone:
  // otherwise nobody could switch to another server address.
  // `again`: the server has ended the sign-in already, and the person is about to sign in anew.
  const signOut = async ({again = false} = {}) => {
    if (syncChangeInProgressRef.current) return;
    syncChangeInProgressRef.current = true;
    setIsChangingSync(true);
    try {
      await stopServiceRun(NativeBridgeModule);
      setRunning('false');
      // Sync may have found the server at another address a moment ago.
      const saved = {...data, server_url: (await getDataFromAsyncStorage('server_url')) || data.server_url};
      const kept = again ? await keptPassword(saved) : null;
      if (!kept) await setDataInAsyncStorage('password', '');
      let told = false;
      try {
        await tellSignOut(saved.server_url, await getDataFromAsyncStorage('csrf_token'));
        told = true;
      } catch {
        // Handled below: the phone forgets the session either way.
      }
      await setDataInAsyncStorage('csrf_token', '');
      await setDataInAsyncStorage('hashed_password', '');
      await NativeModules.AccountKey.forgetKey();
      await forgetReceiveLinks();
      await setDataInAsyncStorage('accountKeyId', '');
      await setDataInAsyncStorage('wsStatusMessage', '');
      await forgetSession();
      setAccountCheck(null);
      setData(previous => ({...previous, server_url: saved.server_url, csrf_token: '', hashed_password: '', accountKeyId: ''}));
      setSyncMessage('');
      setLoginFailure(null);
      setNeedsRestart(false);
      setRemembered(kept);
      setGuideOpen(false);
      setDevicesOpen(false);
      setReportOpen(false);
      setSendOpen(false);
      setLinks(null);
      closeSharing();
      setAdvancedOpen(false);
      setPhase('signIn');
      if (!told) notify(t('signOut.offline'), 'info');
    } catch {
      notify(t('signOut.failed'), 'danger');
    } finally {
      syncChangeInProgressRef.current = false;
      setIsChangingSync(false);
    }
  };

  const confirmSignOut = () => Alert.alert(t('signOut.title'), t('signOut.text'), [
    {text: t('common.cancel'), style: 'cancel'},
    {text: t('signOut.action'), style: 'destructive', onPress: () => signOut()},
  ], {cancelable: true});

  /* The protection of the account, docs/v1/KEYS.md */

  // {says, canMove}, see Account.js. While sync is on, its service finds out about changes itself.
  const [accountCheck, setAccountCheck] = useState(null);
  const answers = connection === 'true';
  useEffect(() => {
    if (phase !== 'main' || !data.server_url) return undefined;
    let current = true;
    const look = async () => {
      const found = await checkLogin(data.server_url).catch(() => null);
      // Without an answer it stays as it was.
      if (current && found && found.says !== 'unknown') setAccountCheck(found);
    };
    look();
    const subscription = AppState.addEventListener('change', state => { if (state === 'active') look(); });
    return () => {
      current = false;
      subscription.remove();
    };
  }, [phase, data.server_url, data.accountKeyId, answers]);

  const [hasOwnKey, setHasOwnKey] = useState(false);
  useEffect(() => {
    let current = true;
    const address = parseServerAddress(data.server_url);
    readNote(data.username.trim()).then(note => {
      if (current) setHasOwnKey(note?.v === 2 && [address?.url, address?.plain].some(url => note.keys.has(url)));
    }).catch(() => {});
    return () => { current = false; };
  }, [phase, data.server_url, data.username]);

  // Changing the account to a key of its own.
  const openMove = () => {
    const secrets = newSecrets();
    const {server_url, username} = data;
    const move = new Move({
      server: accountServer(server_url),
      username,
      native: NativeModules.AccountKey,
      secrets,
      fastForm,
      // The answer was lost, but the account has moved with the password that was typed here.
      finish: async next => signInToAccount({
        server: accountServer(server_url),
        username,
        password: next,
        hasMoved: true,
        note: await readNote(username),
        answers: {},
        secrets,
        native: NativeModules.AccountKey,
        fastForm,
        questions: accountQuestions(secrets),
        signIn: async form => {
          await NativeBridgeModule.clearCookies();
          return authenticateSession({fetchRequest: fetchTimeout, serverUrl: server_url, username, password: form, parseCsrfToken});
        },
      }),
    });
    const close = () => {
      setNewPassword(null);
      secrets.forget();
    };
    const submit = async fields => {
      const wrong = await checkFields(fields, NativeModules.AccountKey);
      if (wrong) return wrong;
      let result;
      try {
        result = await move.submit(fields.current, fields.next);
      } catch (error) {
        if (!isNetworkError(error)) throw error;
        result = {failure: {reason: 'network'}};
      }
      if (result.id) await finishMove(result);
      if (result.id || result.other) close();
      if (result.other) {
        await signOut({again: true});
        setLoginFailure({reason: 'movedElsewhere'});
      }
      return result;
    };
    setNewPassword({close, submit});
  };

  const finishMove = async ({id, keyId}) => {
    const wasRunning = (await getDataFromAsyncStorage('wsIsRunning')) === 'true';
    // This also closes all direct connections. What the person wanted stays: sync goes on afterwards.
    await stopServiceRun(NativeBridgeModule, undefined, false);
    const csrfToken = await fetchCsrfToken(data.server_url);
    if (csrfToken) await setDataInAsyncStorage('csrf_token', csrfToken);
    await NativeModules.AccountKey.keep(id);
    await noteLogin(data.username, data.server_url, keyId);
    setAccountCheck(null);
    setData(previous => ({...previous, hashed_password: '', accountKeyId: keyId, csrf_token: csrfToken || previous.csrf_token}));
    setSyncMessage('');
    if (wasRunning) changeSync(true);
    notify(t('newKey.done'), 'ok');
  };

  // Why the server refused a form with a new password.
  const failureText = failure => t(`login.error.${loginFailureReason(failure)}`, {minutes: failure.minutes});

  /* Start */
  useEffect(() => {
    // True when a sync service from before this screen is alive and answers.
    const isServiceAlive = async () => {
      if ((await getDataFromAsyncStorage('wsIsRunning')) !== 'true') return false;
      setLoadingText('start.checkingSync');
      await setDataInAsyncStorage('echo', 'ping');
      for (let i = 0; i < 35; i++) { // 3500 ms
        await sleep(100);
        if ((await getDataFromAsyncStorage('echo')) === 'pong') return true;
      }
      // Missing a heartbeat is not proof the old run has stopped.
      // Wait for its native ownership release before enabling a restart.
      await stopServiceRun(NativeBridgeModule, undefined, false);
      // Do not overwrite a headless run that claimed ownership meanwhile.
      if (!NativeBridgeModule.resetIdleServiceStateSync()) return true;
      setSyncMessage('');
      setDirectMessage('');
      await clearFiles();
      return false;
    };

    const init = async () => {
      try {
        await setDataInAsyncStorage('enableWSButton', 'true');
        isMountedRef.current = true;
        pollServiceFlags();

        const signInLost = await forgetUnreadableData();
        await noteOlderLogin();
        const saved = await readSavedData();
        setData(saved);
        setHistoryEnabled((await getDataFromAsyncStorage('history_enabled')) !== 'false');
        setSyncPins((await getDataFromAsyncStorage('sync_pins')) !== 'false');
        setSensitiveMode(await readSensitiveMode());
        refreshHistory(); // What should have left the history while the app was closed leaves it now.
        const clipboardLimitDisplay = await getDataFromAsyncStorage('clipboard_limit_display');
        setClipboardLimitDraft(limitDraft(saved.max_clipboard_size_local_limit_bytes, clipboardLimitDisplay));
        setDownloadDirectory((await getDownloadDirectory()) || '');
        await NativeModules.ServerTlsModule.configure(saved.server_url, saved.ssl_ca_bundle);

        const alive = await isServiceAlive();
        // Android ended the app while sync was on, for example for an update.
        // Only the person turns sync off, so opening the app takes it up again.
        const syncRequested = (await getDataFromAsyncStorage('sync_requested')) === 'true';
        if (alive && signInLost) await stopServiceRun(NativeBridgeModule);
        if (alive && !signInLost) {
          setRunning('true');
          setPhase('main');
        } else {
          setRunning('false');
          await setDataInAsyncStorage('p2pStatusMessage', '');
          setLoadingText('start.checkingSignIn');
          // A cookie alone is not enough: the encryption key is gone as well.
          // The key goes with a sign-in that has ended, and only a new one brings it back.
          const keyGone = !!saved.accountKeyId && !(await NativeModules.AccountKey.hasKey());
          let session = signInLost || keyGone ? 'invalid' : await checkSession(saved);
          // The page of a hotel or a router in place of the server must not cost the key.
          if (session === 'invalid' && saved.accountKeyId && !signInLost && !keyGone
            && (await checkLogin(saved.server_url)).says === 'unknown') session = 'unknown';
          // Without a network nobody can tell; the saved sign-in may be fine.
          if (session === 'valid' || (session === 'unknown' && saved.csrf_token)) {
            setPhase('main');
            if (syncRequested) changeSync(true);
          } else {
            await setDataInAsyncStorage('wsStatusMessage', '');
            await NativeModules.AccountKey.forgetKey();
            setPhase('signIn');
            if (signInLost) setLoginFailure({reason: 'signInLost'});
            else if (keyGone) setLoginFailure({reason: 'accountChanged'});
            else if (saved.csrf_token) setLoginFailure({reason: 'signedOut'});
            setRemembered(await keptPassword(saved));
          }
        }

        try {
          const response = await fetchTimeout(METADATA_URL);
          if (response.ok) setDonateUrl((await response.json())?.funding || '');
        } catch {
          // The support link is optional.
        }
      } catch (error) {
        console.warn('Could not start', error);
        setPhase('failed');
      }
    };
    init();

    return () => {
      isMountedRef.current = false;
      const clearStatusMessage = async () => {
        if ((await getDataFromAsyncStorage('wsIsRunning')) === 'false') {
          await setDataInAsyncStorage('wsStatusMessage', '');
          await setDataInAsyncStorage('p2pStatusMessage', '');
        }
      };
      clearStatusMessage().catch(() => {});
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* Settings */
  const changeSetting = (field, value) => {
    if (loginInProgressRef.current) return;
    setData(previous => ({...previous, [field]: value}));
    if (!DEVICE_PREFERENCE_FIELDS.has(field)) return;
    if (running === 'true' && NEEDS_SYNC_RESTART.has(field)) setNeedsRestart(true);
    saveDevicePreference(field, value)
      .then(async () => {
        if (field === 'enable_periodic_checks') {
          if (value === 'true') {
            await NativeBridgeModule.startWorkManager();
          } else {
            await NativeBridgeModule.stopWorkManager();
          }
        }
        if (field === 'enable_websocket_status_notification' && value === 'false') {
          await notifee.cancelNotification('ClipCascade_WebSocket_Status_Notification_Id');
        }
        if (field === 'update_notifications') {
          await setUpdatesWanted(value === 'true');
        }
      })
      .catch(async () => {
        notify(t('settings.saveFailed'), 'danger');
        const stored = await getDataFromAsyncStorage(field);
        setData(current => ({...current, [field]: stored ?? DEFAULTS[field]}));
      });
  };

  const changeHistory = async (enabled, deleteItems = false) => {
    setHistoryEnabled(enabled);
    try {
      await saveDevicePreference('history_enabled', String(enabled));
      if (deleteItems) {
        await clearHistory();
        notify(t('history.cleared'), 'ok');
      }
    } catch {
      setHistoryEnabled((await getDataFromAsyncStorage('history_enabled')) !== 'false');
      notify(t('settings.saveFailed'), 'danger');
    }
  };

  // Pinned items never leave this phone in the clear.
  const pinsPossible = !!data.accountKeyId || data.cipher_enabled === 'true';
  const changeSyncPins = async enabled => {
    setSyncPins(enabled);
    try {
      await saveDevicePreference('sync_pins', String(enabled));
    } catch {
      setSyncPins(!enabled);
      notify(t('settings.saveFailed'), 'danger');
    }
  };

  // From the next copy on. Only "like other content" also changes what is there: it is shown.
  const changeSensitiveMode = async mode => {
    const before = sensitiveMode;
    setSensitiveMode(mode);
    try {
      await saveSensitiveMode(mode);
      if (mode === 'normal') await showSensitive();
    } catch {
      setSensitiveMode(await readSensitiveMode().catch(() => before));
      notify(t('settings.saveFailed'), 'danger');
    }
  };

  const changeClipboardLimit = draft => {
    if (loginInProgressRef.current) return;
    setClipboardLimitDraft(draft);
    let bytes;
    try {
      bytes = parseClipboardLimit(draft.amount, draft.unit);
    } catch {
      setClipboardLimitError(true);
      return;
    }
    setClipboardLimitError(false);
    if (running === 'true' && bytes !== data.max_clipboard_size_local_limit_bytes) setNeedsRestart(true);
    setData(previous => ({...previous, max_clipboard_size_local_limit_bytes: bytes}));
    saveClipboardLimit(bytes, draft).catch(() => notify(t('settings.saveFailed'), 'danger'));
  };

  const importCertificate = async () => {
    try {
      const [file] = await pick({allowMultiSelection: false, type: ['*/*']});
      const pem = await NativeModules.ServerTlsModule.importBundle(file.uri);
      setData(previous => ({
        ...previous,
        ssl_ca_bundle: pem,
        ssl_ca_bundle_name: file.name || t('settings.caName'),
      }));
      notify(t('settings.caImported'), 'ok');
    } catch (error) {
      if (!isCancel(error)) notify(t('settings.caFailed'), 'danger');
    }
  };

  const addTile = async () => {
    const result = await AppTools.requestAddTile();
    return result === 'added' || result === 'already';
  };

  /* Files from other devices */
  const [isChoosingFolder, setIsChoosingFolder] = useState(false);
  const folderActionInProgress = useRef(false);

  const withFolder = async action => {
    if (folderActionInProgress.current || isDownloadingFiles) return;
    folderActionInProgress.current = true;
    setIsChoosingFolder(true);
    try {
      await action();
    } catch (error) {
      if (!isCancel(error)) Alert.alert(t('files.failedTitle'), t(fileErrorKey(error)));
    } finally {
      folderActionInProgress.current = false;
      setIsChoosingFolder(false);
    }
  };

  const downloadFiles = () => withFolder(async () => {
    if ((await getDataFromAsyncStorage('filesAvailableToDownload')) !== 'true') {
      setFilesAvailable(false);
      return;
    }
    const uri = await resolveDownloadDirectory();
    setDownloadDirectory((await getDownloadDirectory()) || '');
    const queued = t('files.queued');
    await setDataInAsyncStorage('dirPath', uri);
    await setDataInAsyncStorage('fileDownloadStatus', queued);
    await setDataInAsyncStorage('downloadFiles', 'true');
    setFileDownloadStatus(queued);
    setIsDownloadingFiles(true);
  });

  const canUndo = useUndo();
  const heldBack = useHeldBack();

  /* View */
  const settings = {
    data,
    set: changeSetting,
    disabled: isLoggingIn,
    hasOwnKey,
    limit: {draft: clipboardLimitDraft, error: clipboardLimitError, onChange: changeClipboardLimit},
    folder: {
      uri: downloadDirectory,
      busy: isChoosingFolder || isDownloadingFiles,
      choose: () => withFolder(async () => setDownloadDirectory(await chooseDownloadDirectory())),
      clear: () => withFolder(async () => {
        await clearDownloadDirectory();
        setDownloadDirectory('');
      }),
    },
    certificate: {
      add: importCertificate,
      remove: () => setData(previous => ({...previous, ssl_ca_bundle: '', ssl_ca_bundle_name: ''})),
    },
  };
  const account = {username: data.username, server: data.server_url.replace(/^https?:\/\//, '')};

  // A code that arrives early waits for the start, or for a sign-in under way.
  const linkShown = !!link && (phase === 'signIn' || phase === 'main') && !(link.step === 'question' && isLoggingIn);
  linkShownRef.current = linkShown;
  const scanShown = scanning && !linkShown && phase === 'signIn';
  scanShownRef.current = scanShown;

  const myLinks = <MyLinks sharing={sharing} onOpen={() => showLinks()} />;
  const linksOver = (behind = null) => (
    <>
      {behind && <View style={links ? styles.behind : styles.content}>{behind}</View>}
      {links && (
        <Enter style={styles.content}>
          <LinksScreen
            sharing={sharing}
            running={running === 'true'}
            show={links}
            // As for pinned items: the server must not read what opens the files.
            resend={pinsPossible ? async () => (await resendFromHistory()) === 'sent' : undefined}
            back={linksBack}
            onBack={() => setLinks(null)}
            notify={notify}
          />
        </Enter>
      )}
    </>
  );

  let content;
  if (newPassword) {
    content = (
      <NewPasswordScreen
        replaced={newPassword.replaced}
        making={makingKey}
        onSubmit={newPassword.submit}
        onClose={newPassword.close}
        failureText={failureText}
        back={newPasswordRef}
      />
    );
  } else if (linkShown) {
    content = (
      <LinkScreen
        link={link}
        signedIn={phase === 'main'}
        account={account}
        busy={isChangingSync}
        onAgree={agreeToLink}
        onSignOut={() => signOut()}
        onClose={closeLink}
      />
    );
  } else if (scanShown) {
    content = (
      <ScanScreen
        text={t('link.scanText')}
        foreignText={t('link.scanForeign')}
        refusedText={t('link.scanRefused')}
        onCode={openScanned}
        onClose={() => setScanning(false)}
      />
    );
  } else if (phase === 'signIn' && reportOpen) {
    content = <FaultReportScreen server={parseServerAddress(data.server_url)?.url} onBack={() => setReportOpen(false)} notify={notify} />;
  } else if (phase === 'signIn') {
    content = (
      <SignInScreen
        form={data}
        onChange={changeSetting}
        password={password}
        remembered={!!rememberedHash}
        onPassword={value => { if (!loginInProgressRef.current) setPassword(value); }}
        busy={isLoggingIn}
        failure={loginFailure}
        making={makingKey}
        onSubmit={() => signIn()}
        onScan={canScan ? () => setScanning(true) : undefined}
        onOpenReport={() => setReportOpen(true)}
        settings={settings}
        nearby={serversToOffer(nearby, data.server_url)}
      />
    );
  } else if (phase !== 'main') {
    content = (
      <View style={styles.loading}>
        <Pane kind="accent" corner={25} style={styles.mark}><Icon name="logo" color={theme.onAccent} size={40} /></Pane>
        <Heading level="page">ClipCascade</Heading>
        <Body muted style={styles.loadingText}>{t(phase === 'failed' ? 'start.failed' : loadingText)}</Body>
        {phase === 'loading' && <ActivityIndicator size="large" color={theme.link} />}
      </View>
    );
  } else if (tab === 'history') {
    content = (
      <HistoryScreen
        enabled={historyEnabled}
        syncPins={syncPins && pinsPossible}
        onEnable={() => changeHistory(true)}
        notify={notify}
        resend={resendFromHistory}
        filter={historyFilter}
        onFilter={setHistoryFilter}
        back={historyBack}
      />
    );
  } else if (tab === 'settings') {
    content = guideOpen ? <BackgroundGuideScreen onBack={() => setGuideOpen(false)} /> : devicesOpen ? (
      <DevicesScreen server={data.server_url} fetchRequest={fetchTimeout} onSignIn={() => signOut({again: true})} onBack={() => setDevicesOpen(false)} />
    ) : reportOpen ? (
      <FaultReportScreen onBack={() => setReportOpen(false)} notify={notify} />
    ) : licencesOpen ? (
      <LicencesScreen onBack={() => setLicencesOpen(false)} notify={notify} />
    ) : (
      <SettingsScreen
        settings={settings}
        account={account}
        history={{enabled: historyEnabled, set: changeHistory, syncPins, setSyncPins: changeSyncPins, pinsPossible}}
        sensitive={{mode: sensitiveMode, set: changeSensitiveMode}}
        sharing={{support: sharing.support, name: data.file_device_name, model: phoneModel(), onName: changeDeviceName}}
        tile={{canAsk: Platform.Version >= 33, add: addTile}}
        restart={{needed: needsRestart && running === 'true', busy: isChangingSync, run: () => changeSync(false, true)}}
        update={{...update, onCheck: checkNow, onOpen: openDownloads}}
        links={{help: HELP_URL, source: GITHUB_URL, server: data.server_url, donate: donateUrl}}
        notify={notify}
        onSignOut={confirmSignOut}
        onMove={accountCheck?.canMove ? openMove : undefined}
        onOpenDevices={() => setDevicesOpen(true)}
        onOpenGuide={() => setGuideOpen(true)}
        onOpenReport={() => setReportOpen(true)}
        onOpenLicences={() => setLicencesOpen(true)}
        advancedOpen={advancedOpen}
        onAdvanced={setAdvancedOpen}
      />
    );
  } else if (tab === 'share' && links) {
    content = linksOver();
  } else if (tab === 'share' && !canShare) {
    content = <ShareOffScreen support={share.support} silent={share.silent} links={myLinks} onCheck={checkShare} />;
  } else if (tab === 'share') {
    content = (
      <ShareScreen
        canScan={canScan}
        plain={data.server_url.startsWith('http://')}
        links={myLinks}
        notify={notify}
        back={shareBack}
      />
    );
  } else if (sendOpen && (canSendFiles || share.support === 'yes')) {
    // It stays where it is behind the links, with the files that are chosen.
    content = linksOver(
      <SendFilesScreen
        sharing={sharing}
        toDevices={canSendFiles}
        running={running === 'true'}
        onByCode={share.support === 'yes' ? sendByCode : undefined}
        onLinks={() => showLinks()}
        onBack={() => setSendOpen(false)}
        notify={notify}
      />
    );
  } else if (links) {
    content = linksOver();
  } else {
    content = (
      <HomeScreen
        sync={{running, connection, message: syncMessage, direct: directMessage, changing: isChangingSync}}
        onToggle={() => changeSync(running !== 'true')}
        pause={{
          ...pause,
          historyOff: !historyEnabled,
          onStart: startPause,
          onResume: () => resumeSync().catch(() => {}),
          onShow: () => {
            forgetArrivals();
            setTab('history');
          },
          onSeen: forgetArrivals,
        }}
        heldBack={{kind: heldBack, onClose: forgetHeldBack}}
        onSignIn={() => signOut({again: true})}
        protection={{
          onMove: accountCheck?.canMove ? openMove : undefined,
          problem: running !== 'true' && ['changed', 'olderServer'].includes(accountCheck?.says) ? accountCheck.says : '',
          readable: !data.accountKeyId && data.cipher_enabled !== 'true',
          otherKey: otherKey || !!sharing.otherKey,
        }}
        sending={isSending}
        onSend={() => sendClipboard()}
        files={{
          visible: running === 'true' &&
            (filesAvailable || isDownloadingFiles || isChoosingFolder || fileDownloadStatus !== ''),
          available: filesAvailable,
          count: availableFileCount,
          choosing: isChoosingFolder,
          saving: isDownloadingFiles,
          status: fileDownloadStatus,
          onSave: downloadFiles,
        }}
        sharing={{
          available: canSendFiles,
          all: sharing,
          transfers: recentTransfers(sharing.transfers),
          onOpen: () => setSendOpen(true),
          // Somebody has sent something, and a notification can be missed.
          waiting: linksOf(sharing).requests.length > 0 && myLinks,
        }}
        account={account}
        update={{...update, current: APP_VERSION, onOpen: openDownloads, onLater: remindLater, onSkip: skipUpdate}}
        notify={notify}
        resend={resendFromHistory}
        onHistory={() => setTab('history')}
        onDevices={() => {
          // Another page of the settings may still be open from before.
          setGuideOpen(false);
          setReportOpen(false);
          setLicencesOpen(false);
          setDevicesOpen(true);
          setTab('settings');
        }}
      />
    );
  }

  const hasTabs = phase === 'main' && !linkShown && !newPassword;
  // While somebody types, the keyboard takes enough room already.
  const showsTabs = hasTabs && !edges.keyboard;
  const pageEnd = showsTabs ? Math.max(tabsHeight, edges.bottom) : edges.bottom;
  // Which page this is, so that a new one comes in and the same one stays.
  const pageName = newPassword ? 'password' : linkShown ? 'link' : scanShown ? 'scan' : phase !== 'main' ? `${phase} ${reportOpen}`
    : tab === 'settings' ? `settings ${guideOpen} ${devicesOpen} ${reportOpen} ${licencesOpen}` : tab === 'home' ? `home ${sendOpen}` : tab;

  // Only for measuring.
  const tappedAt = useRef(0);
  useEffect(() => {
    const since = tappedAt.current;
    tappedAt.current = 0;
    if (since) requestAnimationFrame(() => requestAnimationFrame(() => measured(`change the tab to ${tab}`, since, 1)));
  }, [tab]);
  const kept = useRef(new Map()).current;
  const isKept = has('keep') && ['home false', 'history', 'settings false false false false'].includes(pageName);
  if (isKept) kept.set(pageName, content);

  return (
    <View style={styles.app}>
      <PageEnd.Provider value={pageEnd}>
        <Page>
          {[...kept].map(([name, page]) => (
            <View key={name} style={name === pageName ? styles.content : styles.behind}>
              <Enter isOn={name === pageName} style={styles.content}>{page}</Enter>
            </View>
          ))}
          {!isKept && <Enter key={pageName} style={styles.content}>{content}</Enter>}
        </Page>
      </PageEnd.Provider>
      {showsTabs && (
        <TabBar
          tab={tab}
          tabs={TABS}
          onHeight={setTabsHeight}
          onChange={name => {
            if (name === tab && !links) setSendOpen(false);
            setLinks(null);
            tappedAt.current = performance.now();
            setTab(name);
          }}
        />
      )}
      {/* Above the tabs or Android's own bar. */}
      <View testID="notice" pointerEvents="box-none" style={[styles.notes, {bottom: pageEnd + 12, left: edges.left + 16, right: edges.right + 16}]}>
        <Notice notice={notice} onClose={() => setNotice(null)} />
        {phase === 'main' && tab === 'history' && canUndo && <UndoNote notify={notify} />}
      </View>
      <SheetHost />
    </View>
  );
}

const styles = StyleSheet.create({
  app: {flex: 1},
  content: {flex: 1},
  behind: {display: 'none'},
  edge: {position: 'absolute', left: 0, right: 0},
  loading: {flex: 1, alignItems: 'center', justifyContent: 'center', padding: 24},
  mark: {width: 76, height: 76, alignItems: 'center', justifyContent: 'center', marginBottom: 12},
  loadingText: {marginTop: 8, marginBottom: 24, textAlign: 'center'},
  notes: {position: 'absolute', alignItems: 'center', gap: 8},
  notice: {maxWidth: 560},
  noticePane: {minHeight: TOUCH, flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 18, paddingVertical: 11},
  noticeText: {flexShrink: 1, fontWeight: '500'},
  tabs: {position: 'absolute', left: 0, right: 0, bottom: 0, alignItems: 'center'},
  tabPane: {flexDirection: 'row', width: '100%', maxWidth: 520, minHeight: 68, padding: 5},
  tab: {flex: 1, minHeight: 58, alignItems: 'center', justifyContent: 'center', gap: 2, paddingVertical: 4},
  tabLabel: {fontFamily: FONT, includeFontPadding: false, fontSize: 13, lineHeight: 18, fontWeight: '600', textAlign: 'center'},
});
