import {
  NativeEventEmitter,
  NativeModules,
  DeviceEventEmitter,
} from 'react-native';

import notifee, { AndroidImportance, AndroidStyle } from '@notifee/react-native';
import { Client } from '@stomp/stompjs';
import * as encoding from 'text-encoding'; //do not remove this (polyfills for TextEncoder/TextDecoder stompjs)
import { xxHash32 } from 'js-xxhash';
import AesGcmCrypto from 'react-native-aes-gcm-crypto';
import { Buffer } from 'buffer';
import {
  RTCPeerConnection,
  RTCIceCandidate,
  RTCSessionDescription,
} from 'react-native-webrtc';
import {discoverServer} from './ServerDiscovery';
import {ServerFinder} from './ServerFinder';
import {checkForUpdates} from './UpdateChecker';
import {copyText, recordHistory, refreshHistory} from './ClipboardHistory';
import {forgetHeldBack, holdBack, mustAsk, readHeldBack} from './HeldBack';
import {countArrival, isPaused, onPauseChanged, readPause, RESUME_ACTION} from './Pause';
import {t} from './I18n';
import {downloadDirectoryLabel} from './DownloadDirectory';
import {syncDetail} from './SyncStatus';
import {webSocketErrorMessage, webSocketCloseMessage} from './WebSocketStatus';
import {isClipboardSyncEnabled, isTypeSharingEnabled} from './DevicePreferences';
import {readClipboardStream, readClipboardBytes, fileUris, encodeFiles, deliverPendingShare} from './FileTransfer';
import {fileErrorKey} from './FileErrors';
import {noteStatus} from './FaultReport';
import {acquireServiceRun, serviceRun} from './ServiceLifecycle';
import {deactivateStompClient} from './StompShutdown';
import {StompSocket} from './StompSocket';
import * as binary from './BinaryProtocol';
import {normalizeInboundPayload} from './InboundFiles';
import {RelayRecipients} from './RelayRecipients';
import {offerContent, offerSharedFiles, startFileSharing, stopFileSharing} from './FileSharing';
import {startPinSync} from './PinSync';
import {checkLogin, noteLogin, noteOlderLogin, savedKeyId} from './Account';
import {SealedLine, SEALED_HEADER, SEALED_ROOM, dropped, droppedWhy} from './SealedLine';
import {canShareByCode} from './ShareSession';
import {normalizeReceiveLimit, receiveLimitHeader, allowsContentSize, metadataContentSize,
  receiveCapabilityMessage, readReceiveCapability, base64ContentSize} from './TransferLimits';
import {fragmentClipboard, yieldClipboardEvents, ClipboardJobs, ClipboardSuperseded,
  isClipboardSuperseded, sendSharedClipboardFragments, acceptsClipboardFragment,
  ClipboardRevisionGate, ClipboardEchoes, encryptedClipboardEchoKey, serializeClipboardMessages,
  acceptClipboardObservation} from './ClipboardPreparation';

import {
  getDataFromAsyncStorage,
  getMultipleDataFromAsyncStorage,
} from './AsyncStorageManagement';

function cleanupClipboardListeners() {
  DeviceEventEmitter.removeAllListeners('SHARE_AVAILABLE');
  DeviceEventEmitter.removeAllListeners('SHARED_TEXT');
  DeviceEventEmitter.removeAllListeners('SHARED_IMAGE');
  DeviceEventEmitter.removeAllListeners('SHARED_FILES');
  DeviceEventEmitter.removeAllListeners('onClipboardChange');
}

// What the person has to know all the time about the protection of the account, docs/v1/KEYS.md, sections 6 and 9.
const accountWarning = hasOwnKey => {
  const flags = JSON.parse(NativeModules.NativeBridgeModule.getFlagsSync(['wsStatusMessage']));
  const kind = syncDetail(flags.wsStatusMessage || '')?.kind;
  if (['accountChanged', 'olderServer'].includes(kind) || (hasOwnKey && kind === 'signInExpired')) return t(`sync.detail.${kind}`);
  return '';
};
const isReadable = hasOwnKey => !hasOwnKey && JSON.parse(NativeModules.NativeBridgeModule.getFlagsSync(['cipher_enabled'])).cipher_enabled === 'false';

// The lasting notification: whether sync is on or paused, and what came meanwhile.
const SYNC_NOTIFICATION = 'ClipCascade_Sync';
const syncNotification = (channelId, hasOwnKey) => {
  const {paused, until, kept, lost} = readPause();
  const state = !paused ? t('notify.syncOn') : until ? t('notify.pausedUntil', {time: until}) : t('notify.paused');
  const came = kept + lost;
  // A warning in place of the state, because then nothing is synced.
  const warning = accountWarning(hasOwnKey);
  const text = [warning || state, readHeldBack() && t('sensitive.notSent'), came && t('notify.cameWhilePaused', {count: came}), !warning && isReadable(hasOwnKey) && t('account.notEncrypted')]
    .filter(Boolean).join('. ').replace(/\.\. /g, '. ');
  return {
    id: SYNC_NOTIFICATION,
    title: 'ClipCascade',
    body: text,
    android: {
      // Without this Android shows only the first line of it.
      ...(text.length > 60 && {style: {type: AndroidStyle.BIGTEXT, text}}),
      channelId,
      ongoing: true,
      onlyAlertOnce: true,
      smallIcon: 'ic_small_icon',
      color: 'gray',
      pressAction: {id: 'default', launchActivity: 'default'},
      actions: paused ? [{title: t('pause.resume'), pressAction: {id: RESUME_ACTION}}] : [],
    },
  };
};

module.exports = async (inputData = null) => {
  const bridge = NativeModules.NativeBridgeModule;
  let runId;
  try {
    runId = await acquireServiceRun(bridge);
  } catch (error) {
    return [false, error];
  }
  const run = serviceRun(bridge, runId);
  const setDataInAsyncStorage = (key, value) => {
    noteStatus(key, value);
    return run.setData(key, value);
  };
  // Signing in, out and moving stop this service first, so this cannot change while it runs.
  let keyId;
  try {
    keyId = await savedKeyId();
  } catch (error) {
    // Not known which kind of account it is. As one of the older way it could send what others can read.
    bridge.requestServiceRunStopSync(runId, false);
    bridge.releaseServiceRunSync(runId);
    return [false, error];
  }
  const hasOwnKey = keyId !== '';
  await noteOlderLogin().catch(() => {});
  let runnerStarted = false;
  let shownNotification = '';
  // Constants
  const SUBSCRIPTION_DESTINATION = '/user/queue/cliptext';
  const SEND_DESTINATION = '/app/cliptext';
  const RECONNECT_WS_TIMER = 10000; // 10 seconds
  const HEARTBEAT_INTERVAL = 20000; // 20 seconds
  const FRAGMENT_SIZE = 15360; // 15 KiB
  const FRAGMENT_TTL_MS = 60000; // drop partial fragment buffers idle for 60s
  const P2P_CONNECTION_TIMEOUT_MS = 90000;

  // forground service
  notifee.registerForegroundService(async notification => {
    // Notifee may deliver another start event for an existing notification.
    if (!bridge.activateServiceRunSync(runId)) return;
    runnerStarted = true;
    let transportCleanupFailed = false;
    const { ClipboardListener } = NativeModules;
    const serviceController = new AbortController();
    let heartbeatStopped = false;
    let heartbeatPending = false;
    // Android shows this one for as long as the service runs. It is changed in
    // place, never shown again after the service has ended.
    let notificationWork = Promise.resolve();
    const showPause = () => {
      const next = syncNotification('ClipCascade', hasOwnKey);
      if (heartbeatStopped || !run.isCurrent() || JSON.stringify(next) === shownNotification) return;
      shownNotification = JSON.stringify(next);
      notificationWork = notificationWork.then(() => notifee.displayNotification(next))
        .catch(() => { console.warn('Could not change the notification'); });
    };
    const pauseListener = onPauseChanged(showPause);
    // Discovery, transfers, and retry delays must not block liveness checks.
    const heartbeatTimer = setInterval(async () => {
      if (heartbeatStopped || heartbeatPending) return;
      heartbeatPending = true;
      try {
        showPause(); // A pause can also run out, and a warning can come or go.
        const flags = JSON.parse(NativeModules.NativeBridgeModule.getFlagsSync([
          'wsIsRunning', 'echo',
        ]));
        if (!run.isCurrent() || flags.wsIsRunning !== 'true') {
          serviceController.abort();
        } else if (flags.echo === 'ping') {
          await setDataInAsyncStorage('echo', 'pong');
        }
      } catch (error) {
        console.warn('Could not check foreground service flags', error);
      } finally {
        heartbeatPending = false;
      }
    }, 1000);
    const waitForRetry = (delay = RECONNECT_WS_TIMER) => new Promise(resolve => {
      const signal = serviceController.signal;
      const finish = () => {
        clearTimeout(timer);
        signal.removeEventListener('abort', finish);
        resolve();
      };
      const timer = setTimeout(finish, delay);
      signal.addEventListener('abort', finish);
      if (signal.aborted) finish();
    });
    const serverFinder = new ServerFinder(NativeModules.HomeServer);
    let clipboardStarted = false;
    const stopClipboard = async () => {
      if (clipboardStarted) {
        await ClipboardListener.stopListening();
        clipboardStarted = false;
      }
    };
    const runTransport = async () => {
      let cleanupTransport = async () => {};
      try {
        if (!run.isCurrent()) return false;
        let restarting = false;
        let transportStopped = false;
        const track = callback => run.track((...args) => !transportStopped && callback(...args));
        const { NativeBridgeModule, AppTools } = NativeModules;
        // Restore trust before either WebSocket mode starts, including headless boot.
        await NativeModules.ServerTlsModule.configure(
          await getDataFromAsyncStorage('server_url'),
          (await getDataFromAsyncStorage('ssl_ca_bundle')) || '',
        );
        if (!run.isCurrent()) return false;
        if (!clipboardStarted) {
          // Request native log access while monitoring is being started, before
          // network discovery can delay it. Transport changes reuse this reader.
          ClipboardListener.startListening();
          clipboardStarted = true;
        }
        const clipboardJobs = new ClipboardJobs(() => NativeBridgeModule.cancelClipboardReadsSync());
        const clipboardRevisions = new ClipboardRevisionGate();
        const sentEchoes = new ClipboardEchoes();
        let localClipboardEpoch = 0;
        let cancelIncoming = () => {};
        const checkClipboardJob = generation => {
          clipboardJobs.check(generation);
          if (!run.isCurrent() || transportStopped) throw new ClipboardSuperseded();
        };
        // While sync is paused, what arrives never touches the clipboard. So it
        // takes the place of nothing, and nothing takes its place: it does not
        // stop what somebody sends with a tap, nor the other way round.
        const checkArrival = generation => {
          if (!isPaused()) checkClipboardJob(generation);
          else if (!run.isCurrent() || transportStopped) throw new ClipboardSuperseded();
        };
        const patiently = async task => {
          for (let attempt = 1; ; attempt++) {
            try {
              return await task();
            } catch (error) {
              if (attempt === 3 || !isClipboardSuperseded(error) || !isPaused() || !run.isCurrent() || transportStopped) throw error;
            }
          }
        };
        // Nothing may be both lost and unsaid.
        const countIfLost = error => {
          if (isClipboardSuperseded(error) && isPaused() && run.isCurrent() && !transportStopped) countArrival(false);
        };
        const clearShareFailure = async generation => {
          checkArrival(generation);
          if (!isShareTransportReady()) return;
          const flags = JSON.parse(NativeBridgeModule.getFlagsSync(['wsStatusMessage']));
          const message = flags.wsStatusMessage || '';
          if (message.startsWith('❌ Share failed:') || message.startsWith('✅ Connected - ⏳ Loading ')) {
            // A newer clipboard action supersedes the old share's result.
            // Leave unrelated connection and clipboard errors untouched.
            await setDataInAsyncStorage('wsStatusMessage', '✅ Connected');
          }
        };
        const textEncoder = new encoding.TextEncoder();
        const textDecoder = new encoding.TextDecoder();

        await setDataInAsyncStorage('fileDownloadInProgress', 'false');
        await setDataInAsyncStorage('fileDownloadStatus', '');
        // wsStatusMessage also carries notes about single items, so whether the
        // server connection is up has its own flag: 'true', 'lost' or 'false'.
        await setDataInAsyncStorage('wsConnected', 'false');
        await setDataInAsyncStorage('otherKey', 'false');
        const connectionLost = async () => {
          if ((await getDataFromAsyncStorage('wsConnected')) === 'true') {
            await setDataInAsyncStorage('wsConnected', 'lost');
          }
        };

        let previous_clipboard_content_hash = '';
        let last_sent_hash = '';
        let wasPaused = isPaused();
        let block_image_once = false;
        let files_in_memory = null;
        let websocket_status_notification_toggle = false;
        let p2pMsg = null; // p2p status message

        let stompClient = null;
        let stompSocket = null;
        let wsSignalingClient = null;
        let sendClipBoardP2S = null;
        let sendClipBoardP2P = null;
        let stopServicesP2S = null;
        let stopServicesP2P = null;
        let isShareTransportReady = () => false;
        let getP2PStatusMessage = null;
        let isP2PStatusMsgChanged = false;
        let attachmentLoading = null;

        // Discover in the service too: Android can start it without the app UI.
        const keys = [
          'server_url', 'websocket_url', 'cipher_enabled', 'maxsize',
          'server_mode', 'stun_url', 'enable_websocket_status_notification',
          'max_clipboard_size_local_limit_bytes',
        ];
        let settings = await getMultipleDataFromAsyncStorage(keys);
        let leavePeers = async () => {};
        // Everything the app sends waits for the same proof (find/HomeServer.kt). This also looks where the server is.
        const {HomeServer} = NativeModules;
        // Before anything goes to the server: is the login of this phone still the one that it knows?
        const checkAccount = async address => {
          const {says} = await checkLogin(address);
          if (says === 'go') {
            if (hasOwnKey) noteLogin(await getDataFromAsyncStorage('username'), address, keyId).catch(() => {});
            return;
          }
          if (says === 'unknown') throw new Error('Network request failed');
          if (hasOwnKey || says !== 'signedOut') {
            await leavePeers();
            await stopFileSharing();
            // The direct connections are closed, so nothing needs the key any more.
            if (hasOwnKey && says !== 'olderServer') await NativeModules.AccountKey.forgetKey();
          }
          if (says === 'changed') throw new Error('The key of the account has changed');
          if (says === 'olderServer') throw new Error('The server does not know the key of the account');
          // Signed out: what follows says so.
        };
        const refreshSettings = async () => {
          const isOver = () => !run.isCurrent() || serviceController.signal.aborted || transportStopped;
          let latest = settings;
          while (run.isCurrent() && !serviceController.signal.aborted && !transportStopped && (await getDataFromAsyncStorage('wsIsRunning')) === 'true') {
            try {
              const moved = await serverFinder.beforeConnecting();
              if (isOver()) return null;
              if (moved) {
                await HomeServer.moveTo(moved);
                latest = {...latest, server_url: moved};
              }
              await checkAccount(latest.server_url);
              if (isOver()) return null;
              const next = await discoverServer(latest, fetch, serviceController.signal);
              if (!run.isCurrent() || serviceController.signal.aborted || transportStopped || (await getDataFromAsyncStorage('wsIsRunning')) !== 'true') return null;
              for (const key of ['server_mode', 'websocket_url', 'stun_url', 'maxsize']) {
                await setDataInAsyncStorage(key, next[key]);
              }
              // The server answers, so files can connect now as well.
              if (run.isCurrent()) {
                startFileSharing();
                startPinSync();
                refreshHistory(); // What should have left the history meanwhile.
              }
              serverFinder.connected().catch(() => {}); // Nothing waits for it.
              return next;
            } catch (error) {
              if (!run.isCurrent() || serviceController.signal.aborted || transportStopped) return null;
              const message = '❌ ' + error.message + '; retrying…';
              await setDataInAsyncStorage('wsStatusMessage', message);
              // Signed out: nothing goes on directly either, whether or not the others have noticed.
              if (syncDetail(message)?.kind === 'signInExpired') await leavePeers();
              await waitForRetry();
            }
          }
          return null;
        };
        settings = await refreshSettings();
        if (!settings || !run.isCurrent()) {
          return false;
        }
        const {
          server_url, websocket_url, cipher_enabled, maxsize: maxsizeStr, server_mode,
          stun_url, enable_websocket_status_notification,
          max_clipboard_size_local_limit_bytes: maxClipboardLimitStr,
        } = settings;
        const prepareReconnect = async () => {
          const next = await refreshSettings();
          if (!next || !run.isCurrent() || transportStopped) return false;
          // Rebuild the service's transport state when any server setting changes.
          restarting = ['server_mode', 'websocket_url', 'stun_url', 'maxsize']
            .some(key => next[key] !== settings[key]);
          return !restarting;
        };

        const maxsize = Number(maxsizeStr);
        // Blank/legacy zero means no local cap. Server limits are separate.
        const localReceiveLimit = normalizeReceiveLimit(Number(maxClipboardLimitStr) === 0 ? null : maxClipboardLimitStr);
        const max_clipboard_size_local_limit_bytes = localReceiveLimit ?? -1;

        // encrption
        const encrypt = async (plainText, onEncrypted = () => {}) => {
          try {
            const encryptedData = await AesGcmCrypto.encrypt(
              plainText,
              false,
              await getDataFromAsyncStorage('hashed_password'),
            );
            const envelope = {
              nonce: Buffer.from(encryptedData.iv, 'hex').toString('base64'),
              ciphertext: encryptedData.content,
              tag: Buffer.from(encryptedData.tag, 'hex').toString('base64'),
            };
            onEncrypted(envelope);
            return JSON.stringify(envelope);
          } catch (e) {
            throw new Error('Failed to encrypt: ' + e);
          }
        };

        // decryption
        const decrypt = async encryptedData => {
          try {
            const plainText = await AesGcmCrypto.decrypt(
              encryptedData['ciphertext'],
              await getDataFromAsyncStorage('hashed_password'),
              Buffer.from(encryptedData['nonce'], 'base64').toString('hex'),
              Buffer.from(encryptedData['tag'], 'base64').toString('hex'),
              false,
            );
            return plainText;
          } catch (e) {
            throw new Error('Failed to decrypt: ' + e);
          }
        };

        // The installed AES library's binary API requires whole-payload Base64.
        // Use a bounded, file-backed native cipher for CCB1 instead.
        const cryptBinary = async (raw, decrypting, nonce = new Uint8Array(0), tag = new Uint8Array(0)) => {
          const generation = clipboardJobs.generation;
          const checkCurrent = () => checkClipboardJob(generation);
          checkCurrent();
          const id = await NativeBridgeModule.beginClipboardCipher(
            await getDataFromAsyncStorage('hashed_password'), decrypting, Array.from(nonce), Array.from(tag));
          try {
            for (let offset = 0; offset < raw.length; offset += 32768) {
              checkCurrent();
              await NativeBridgeModule.appendClipboardCipher(id, binary.toBase64(raw.subarray(offset, offset + 32768)));
              await yieldClipboardEvents();
            }
            checkCurrent();
            const envelope = await NativeBridgeModule.finishClipboardCipher(id);
            const content = await readClipboardStream(envelope.id, NativeBridgeModule, checkCurrent);
            checkCurrent();
            return decrypting ? content : binary.concat([new Uint8Array([binary.fromBase64(envelope.nonce).length]),
              binary.fromBase64(envelope.nonce), binary.fromBase64(envelope.tag), content]);
          } catch (error) {
            checkCurrent();
            throw error;
          } finally {
            await NativeBridgeModule.abortClipboardCipher(id);
          }
        };
        const encryptBinary = raw => cryptBinary(raw, false);
        const decryptBinary = raw => {
          const n = raw[0];
          if (!Number.isInteger(n) || n < 8 || n > 32 || raw.length < 1 + n + 16) throw new Error('Invalid encrypted binary payload');
          return cryptBinary(raw.subarray(1 + n + 16), true, raw.subarray(1, 1 + n), raw.subarray(1 + n, 1 + n + 16));
        };
        // The connection that sealed packets go over, for an account with its own key.
        let line = null;
        const useLine = next => {
          line?.close();
          line = next;
        };
        // Everything that is not a packet for this connection is left out. Only another key is told, once.
        const leaveOut = async (why, from = line) => {
          if (from?.leaveOut(why)) await setDataInAsyncStorage('otherKey', 'true');
        };
        const openSealed = async (message, from) => {
          if (!from || message.sealed !== 2 || message.encrypted !== true) throw dropped('form');
          if (localReceiveLimit !== null && message.payload.length > localReceiveLimit + SEALED_ROOM) throw new Error('Binary content exceeds receive limit');
          const generation = clipboardJobs.generation;
          const content = await from.open(message.type, message.payload, () => checkClipboardJob(generation));
          return binary.decodeContent(content, message.type, null, localReceiveLimit, true, n => notifySkippedFiles(n, 'receiving'), SEALED_HEADER);
        };
        const frameOf = data => {
          try {
            return typeof data === 'string' ? JSON.parse(data) : binary.decodeFrame(data);
          } catch (error) {
            throw hasOwnKey ? dropped('form') : error;
          }
        };
        const sealedFrame = (part, type, metadata) => binary.pack({type, metadata, encrypted: true, sealed: 2}, part);
        const notifySkippedFiles = (count, action) => {
          if (!count || count <= 0) return;
          console.warn(`Skipped ${count} unsafe ${count === 1 ? 'file' : 'files'} while ${action}.`);
          (async () => {
            try {
              const channelId = await notifee.createChannel({
                id: 'clipcascade_file_warnings',
                name: t('notify.channelWarnings'),
                importance: AndroidImportance.DEFAULT,
              });
              await notifee.displayNotification({
                id: 'ClipCascade_Skipped_Files_Notification_Id',
                title: t('notify.skipped'),
                body: t('files.skipped', {count}),
                android: {
                  channelId,
                  smallIcon: 'ic_small_icon',
                  pressAction: {id: 'default'},
                },
              });
            } catch (err) {
              console.error('Failed to display skipped-files notification:', err);
            }
          })();
        };
        const decodeBinary = async message => {
          if (message.encrypted !== (cipher_enabled === 'true')) throw new Error('Encryption settings differ between devices');
          return binary.decodeContent(
            message.payload,
            message.type,
            message.encrypted ? decryptBinary : null,
            localReceiveLimit,
            true,
            n => notifySkippedFiles(n, 'receiving'),
          );
        };
        let relayRecipientCache = new RelayRecipients();
        const relayRecipients = async () => {
          const cached = relayRecipientCache.get();
          if (cached) return cached;
          const controller = new AbortController();
          const timer = setTimeout(() => controller.abort(), 3000);
          try {
            const response = await fetch(server_url.replace(/\/+$/, '') + '/clipbinary/recipients',
              {credentials: 'include', signal: controller.signal, headers: {Accept: 'application/json'}});
            const fallback = response.ok ? binary.recipients(await response.json()) : null;
            return relayRecipientCache.get() || fallback;
          } catch (_) { return null; }
          finally { clearTimeout(timer); }
        };

        // hash clipboard content
        const hashCB = async (input, kind = 'text') => {
          const generation = clipboardJobs.generation;
          const [header, parts] = binary.contentParts(input, kind);
          let hash = xxHash32(textEncoder.encode(JSON.stringify(header)), 0);
          // Fixed chunk boundaries make the hash independent of transport fragments.
          for (const part of parts) {
            for (let offset = 0; offset < part.length; offset += 65536) {
              hash = xxHash32(part.subarray(offset, offset + 65536), hash);
              if (offset % (1024 * 1024) === 0) {
                await yieldClipboardEvents();
                checkClipboardJob(generation);
              }
            }
          }
          return String(hash);
        };

        //check if clipboard content changed
        const newCB = async hcb => {
          return previous_clipboard_content_hash !== hcb;
        };
        // While sync is paused only an echo of what was just sent is no news.
        const isNewArrival = async hcb => (isPaused() ? last_sent_hash !== hcb : newCB(hcb));

        const calculateBase64DecodedLength = async base64Str => {
          return base64ContentSize(base64Str);
        };

        // fragment string into chunks
        const fragmentString = async (str, fragmentSize, checkCurrent) => {
          return fragmentClipboard(str, fragmentSize, textEncoder, textDecoder, checkCurrent);
        };

        // generate uuid
        const generateUuid = async () => {
          return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
            const r = (Math.random() * 16) | 0;
            const v = c === 'x' ? r : (r & 0x3) | 0x8;
            return v.toString(16);
          });
        };

        const p2pStatusMessageChanged = async () => {
          isP2PStatusMsgChanged = true;
        };

        const loadClipboardAttachment = async (content, type, generation, onSize) => {
          const checkCurrent = () => checkClipboardJob(generation);
          checkCurrent();
          const loading = {generation, message: type === 'files' ? 'Loading files…' : 'Loading image…'};
          attachmentLoading = loading;
          const message = `✅ Connected - ⏳ ${loading.message}`;
          try {
            checkCurrent();
            if (server_mode === 'P2P') {
              // Peer/transfer progress has its own field. The dashboard uses
              // wsStatusMessage to determine whether signaling is connected.
              await p2pStatusMessageChanged();
            } else {
              await setDataInAsyncStorage('wsStatusMessage', message);
            }
            checkCurrent();
            return type === 'files'
              ? await encodeFiles(content, NativeBridgeModule, checkCurrent, onSize, true)
              : await readClipboardBytes(content, NativeBridgeModule, checkCurrent);
          } finally {
            if (attachmentLoading === loading) attachmentLoading = null;
            if (generation === clipboardJobs.generation && run.isCurrent() && !transportStopped) {
              if (server_mode === 'P2P') {
                await p2pStatusMessageChanged();
              } else {
                // Preserve connection errors or newer updates made during the read.
                const flags = JSON.parse(NativeBridgeModule.getFlagsSync(['wsStatusMessage']));
                if (flags.wsStatusMessage === message) {
                  await setDataInAsyncStorage('wsStatusMessage', '✅ Connected');
                }
              }
            }
          }
        };

        const measureClipboardContent = async (clipContent, type, direction) => {
          let clipContentByteLength = 0;
          if (type === 'text') {
            clipContentByteLength = Buffer.byteLength(clipContent, 'utf8');
          } else if (type === 'image') {
            if (
              direction.toLowerCase() === 'outbound' &&
              typeof clipContent === 'string'
            ) {
              clipContentByteLength = Number(
                await NativeBridgeModule.getFileSize(clipContent),
              );
            } else if (direction.toLowerCase() === 'inbound') {
              clipContentByteLength = typeof clipContent === 'string'
                ? await calculateBase64DecodedLength(clipContent) : clipContent.length;
            }
          } else if (type === 'files') {
            if (
              direction.toLowerCase() === 'outbound' &&
              (typeof clipContent === 'string' || Array.isArray(clipContent))
            ) {
              const file_paths = fileUris(clipContent);
              for (const file_path of file_paths) {
                clipContentByteLength += Number(
                  await NativeBridgeModule.getFileSize(file_path),
                );
              }
            } else if (direction.toLowerCase() === 'inbound') {
              let files = typeof clipContent === 'string' ? JSON.parse(clipContent) : clipContent;
              for (const file in files) {
                clipContentByteLength += typeof files[file] === 'string'
                  ? await calculateBase64DecodedLength(files[file]) : files[file].length;
              }
            }
          } else {
            return false;
          }

          return clipContentByteLength;
        };

        // Both modes use original content bytes, excluding encoding overhead.
        const validateClipboardSize = async (clipContent, type, direction, measuredSize = null) => {
          const clipContentByteLength = measuredSize ?? await measureClipboardContent(clipContent, type, direction);
          if (!Number.isSafeInteger(clipContentByteLength) || clipContentByteLength < 0) return false;
          if (server_mode === 'P2S') {
            if (
              (maxsize < 0 || clipContentByteLength <= maxsize) &&
              allowsContentSize(localReceiveLimit, clipContentByteLength)
            ) {
              return true;
            }
            await setDataInAsyncStorage(
              'wsStatusMessage',
              '⚠️ ' +
                direction +
                ' clipboard ignored: size (' +
                clipContentByteLength +
                ' bytes) exceeds limits; Server max size (' +
                maxsize +
                ' bytes) or Local max size (' +
                max_clipboard_size_local_limit_bytes +
                ' bytes)',
            );
          } else if (server_mode === 'P2P') {
            if (
              max_clipboard_size_local_limit_bytes < 0 ||
              clipContentByteLength <= max_clipboard_size_local_limit_bytes
            ) {
              return true;
            }

            p2pMsg =
              '⚠️ ' +
              direction +
              ' clipboard ignored: size (' +
              clipContentByteLength +
              ' bytes) exceeds limits; Local max size (' +
              max_clipboard_size_local_limit_bytes +
              ' bytes)';
            await p2pStatusMessageChanged();
          }

          return false;
        };

        // What became of one send, for the person who asked for it and for the
        // copy history. status: 'sent' | 'noDevice' | 'tooLarge' | 'typeOff' |
        // 'sendOff' | 'superseded'.
        const newSendOutcome = () => ({status: 'sent', content: null});
        const recordSentItem = (type, outcome, sensitive = false) => {
          if (outcome.content !== null && ['sent', 'noDevice'].includes(outcome.status)) {
            recordHistory({type, content: outcome.content, source: 'local', sensitive});
          }
          outcome.content = null;
        };

        //clipboard monitor
        const clipboardListener = new NativeEventEmitter(ClipboardListener);
        // start clipboard listening
        // clipboard listener callback
        const clipboardOnChange = clipboardListener.addListener(
          'onClipboardChange',
          track(async params => {
            try {
              if (params && params.content && params.type) {
                // Read just before the pause began, or by something that did not ask.
                if (isPaused()) return;
                if (!acceptClipboardObservation(clipboardRevisions, params)) return;
                // Marked by the app it was copied from, for example a password
                // manager. Only an explicit tap on Send may share it.
                if (params.sensitive === true) return;
                // The same for what only looks like a code or a key, if the person wants that.
                forgetHeldBack();
                if (params.type === 'text' && await holdBack(params.content)) return;
                const outcome = {...newSendOutcome(), automatic: true};
                await sendClipBoard(params.content, params.type, outcome);
                recordSentItem(params.type, outcome);
              }
            } catch (e) {
              await setDataInAsyncStorage(
                'wsStatusMessage',
                '❌ Outbound Error: ' + e,
              );
            }
          }),
        );

        // Files that wait to be saved go when something newer takes their place.
        // While sync is paused only other files do that.
        const makeWayFor = async type => {
          if (isPaused()) {
            if (type !== 'files' || files_in_memory === null) return;
            countArrival(false);
          }
          await clearFiles();
        };

        // What arrives while sync is paused. Files are offered for saving as always.
        const keepForLater = async (type, content) =>
          countArrival(await recordHistory({type, content, source: 'remote', whilePaused: true}));

        const clearFiles = async (expensiveCall = false) => {
          const generation = clipboardJobs.generation;
          files_in_memory = null;
          if (!expensiveCall) {
            // A finished download belongs to the previous clipboard item.
            // Keep active saving progress visible until that batch finishes.
            const downloadInProgress = await getDataFromAsyncStorage('fileDownloadInProgress');
            clipboardJobs.check(generation);
            if (downloadInProgress !== 'true') {
              await setDataInAsyncStorage('fileDownloadStatus', '');
              clipboardJobs.check(generation);
            }
            await notifee.cancelNotification(
              'ClipCascade_Download_Files_Notification_Id',
            );
            clipboardJobs.check(generation);
            await setDataInAsyncStorage('filesAvailableToDownload', 'false');
            clipboardJobs.check(generation);
            await setDataInAsyncStorage('downloadFiles', 'false');
            clipboardJobs.check(generation);
            await setDataInAsyncStorage('dirPath', '');
            clipboardJobs.check(generation);
          }
        };

        const showFilesDownloadNotification = async files => {
          const generation = clipboardJobs.generation;
          const count = Object.keys(typeof files === 'string' ? JSON.parse(files) : files).length;
          await setDataInAsyncStorage('availableFileCount', String(count));
          clipboardJobs.check(generation);
          // Display a silent notification
          await notifee.displayNotification({
            id: 'ClipCascade_Download_Files_Notification_Id',
            title: t('notify.files', {count}),
            android: {
              channelId: 'ClipCascade',
              smallIcon: 'ic_small_icon',
              color: 'gray',
              pressAction: {
                id: 'default',
                launchActivity: 'default',
              },
            },
          });
        };

        const showWebSocketStatusNotification = async (
          msg,
          timeout = 10000,
        ) => {
          await notifee.displayNotification({
            id: 'ClipCascade_WebSocket_Status_Notification_Id',
            title: msg,
            android: {
              channelId: 'ClipCascade_Connection_Status',
              smallIcon: 'ic_small_icon',
              pressAction: {
                id: 'default',
                launchActivity: 'default',
              },
              timeoutAfter: timeout === -1 ? undefined : timeout,
            },
          });
        };

        if (server_mode === 'P2S') {
          // websocket stomp client
          stompClient = new Client({
            brokerURL: websocket_url,
            webSocketFactory: () => {
              stompSocket = new StompSocket(websocket_url, NativeBridgeModule, DeviceEventEmitter);
              return stompSocket;
            },
            connectHeaders: {'x-clipcascade-recipient-updates': '1', 'x-clipcascade-binary': 'ccb1', 'x-clipcascade-no-self-echo': 'true',
              'x-clipcascade-receive-limit': receiveLimitHeader(localReceiveLimit)},
            beforeConnect: async () => {
              relayRecipientCache.reset();
              if (!(await track(prepareReconnect)()) && stompClient) {
                // Do not await deactivate inside beforeConnect: it can wait on
                // this very connection attempt. The poll loop completes cleanup.
                void stompClient.deactivate();
                return;
              }
              if (hasOwnKey && stompClient) {
                useLine(await SealedLine.open().catch(() => null)); // Without one nothing is sent or taken.
                stompClient.connectHeaders = {...stompClient.connectHeaders, 'x-clipcascade-session': line?.name ?? ''};
              }
            },
            reconnectDelay: RECONNECT_WS_TIMER,
            connectionTimeout: 5000,
            heartbeatIncoming: HEARTBEAT_INTERVAL,
            heartbeatOutgoing: 0,
            // The native transport sends small binary writes, preserving NUL
            // bytes without one oversized React Native/OkHttp send.
            forceBinaryWSFrames: false,
            // appendMissingNULLonIncoming: true, // https://stomp-js.github.io/api-docs/latest/classes/Client.html#appendMissingNULLonIncoming
            onConnect: track(async () => {
              const recipientCache = relayRecipientCache = new RelayRecipients();
              const ownLine = line;
              await setDataInAsyncStorage('otherKey', 'false');
              await setDataInAsyncStorage('wsStatusMessage', '✅ Connected');
              await setDataInAsyncStorage('wsConnected', 'true');

              // Subscribe to a topic
              const receiveClipboardMessage = track(serializeClipboardMessages(async (message, parsedBody) => {
                let generation = clipboardJobs.generation;
                try {
                  if (!(await isClipboardSyncEnabled('receive_clipboard'))) {
                    return;
                  }

                  if (message && (message.isBinaryBody || message.body)) {
                    const isBinary = message.headers?.['content-type']?.split(';')[0] === binary.CONTENT_TYPE;
                    if (hasOwnKey && !isBinary) throw dropped('form');
                    const body = isBinary ? frameOf(message.binaryBody) : parsedBody;
                    if (!allowsContentSize(localReceiveLimit, metadataContentSize(body.metadata))) {
                      await setDataInAsyncStorage('wsStatusMessage', '⚠️ Incoming clipboard ignored: original content exceeds the local size limit.');
                      return;
                    }
                    let cb = isBinary ? body.payload : String(body.payload);
                    const type_ = body.type ?? 'text';

                    //decrypt
                    if (hasOwnKey) {
                      cb = await patiently(() => openSealed(body, ownLine));
                      // The table of numbers is never shortened, so then it takes a new connection.
                      if (ownLine.isFull) stompSocket.close();
                    } else if (isBinary) {
                      cb = await patiently(() => decodeBinary(body));
                    } else if (cipher_enabled === 'true') {
                      try {
                        const envelope = JSON.parse(cb);
                        if (sentEchoes.consume(encryptedClipboardEchoKey(type_, envelope))) return;
                        cb = await decrypt(envelope);
                      } catch (error) {
                        throw new Error(
                          `Encryption must be enabled on all devices if enabled. JSON parsing failed: ${error.message}`,
                        );
                      }
                    }

                    // Validate & sanitize legacy JSON files before hash, size check, notification, and files_in_memory
                    cb = normalizeInboundPayload(cb, type_, isBinary, n => notifySkippedFiles(n, 'receiving'));

                    // hash clipboard content
                    const hcb = await patiently(() => hashCB(cb, type_));
                    checkArrival(generation);
                    if (await isNewArrival(hcb)) {
                      if (!isPaused()) generation = clipboardJobs.cancel();
                      await makeWayFor(type_);
                      checkArrival(generation);
                      await clearShareFailure(generation);
                      checkArrival(generation);
                      previous_clipboard_content_hash = isPaused() ? '' : hcb;

                      // validate clipboard size
                      if (await validateClipboardSize(cb, type_, 'Inbound')) {
                        if (!(await isClipboardSyncEnabled('receive_clipboard'))) {
                          return;
                        }
                        checkArrival(generation);
                        if (!isPaused()) await NativeBridgeModule.discardPendingShare();
                        checkArrival(generation);
                        // set clipboard content
                        if (type_ !== 'files' && isPaused()) {
                          await keepForLater(type_, cb);
                        } else if (type_ === 'text') {
                          await copyText(cb);
                          forgetHeldBack();
                          recordHistory({type: type_, content: cb, source: 'remote'});
                        } else if (type_ === 'image') {
                          block_image_once = true;
                          await NativeBridgeModule.copyBase64ImageToClipboardUsingCache(
                            binary.legacyContent(cb, type_),
                          );
                          recordHistory({type: type_, content: cb, source: 'remote'});
                        } else if (type_ === 'files') {
                          await showFilesDownloadNotification(cb);
                          checkArrival(generation);

                          files_in_memory = cb;
                          await setDataInAsyncStorage(
                            'filesAvailableToDownload',
                            'true',
                          );
                        }
                      }
                    }
                    await clearShareFailure(generation);
                  }
                } catch (e) {
                  if (droppedWhy(e)) {
                    await leaveOut(droppedWhy(e), ownLine);
                    return;
                  }
                  countIfLost(e);
                  if (isClipboardSuperseded(e)) return;
                  await setDataInAsyncStorage(
                    'wsStatusMessage',
                    '❌ Inbound Error: ' + e,
                  );
                }
              }, () => localClipboardEpoch));
              stompClient.subscribe(SUBSCRIPTION_DESTINATION, track(message => {
                if (recipientCache !== relayRecipientCache || !stompClient?.connected) return;
                // Membership controls bypass clipboard serialization and receive preferences.
                let parsedBody;
                if (message.headers?.['content-type']?.split(';')[0] !== binary.CONTENT_TYPE) {
                  try {
                    parsedBody = JSON.parse(message.body);
                    if (recipientCache.accept(parsedBody)) return;
                  } catch (_) { return; }
                }
                return receiveClipboardMessage(message, parsedBody);
              }));

              if (enable_websocket_status_notification === 'true') {
                if (websocket_status_notification_toggle == true) {
                  websocket_status_notification_toggle = false;
                  await showWebSocketStatusNotification(
                    t('notify.connectionBack'),
                  );
                } else {
                  await notifee.cancelNotification(
                    'ClipCascade_WebSocket_Status_Notification_Id',
                  );
                }
              }
            }),
            onDisconnect: track(async () => {
              relayRecipientCache.reset();
              block_image_once = false;
              await setDataInAsyncStorage('wsStatusMessage', 'Disconnected');
              await connectionLost();
            }),
            onStompError: track(async frame => {
              block_image_once = false;
              await setDataInAsyncStorage(
                'wsStatusMessage',
                '❌ STOMP Error: ' + JSON.stringify(frame, null, 2),
              );
            }),
            onWebSocketError: track(async event => {
              block_image_once = false;
              await setDataInAsyncStorage(
                'wsStatusMessage',
                webSocketErrorMessage(event),
              );
            }),
            onWebSocketClose: track(async event => {
              relayRecipientCache.reset();
              block_image_once = false;
              await connectionLost();
              await setDataInAsyncStorage(
                'wsStatusMessage',
                webSocketCloseMessage(event),
              );
              if (
                enable_websocket_status_notification === 'true' &&
                websocket_status_notification_toggle == false &&
                (await getDataFromAsyncStorage('wsIsRunning')) === 'true'
              ) {
                websocket_status_notification_toggle = true;
                await showWebSocketStatusNotification(
                  t('notify.connectionLost'),
                  -1,
                );
              }
            }),
          });

          isShareTransportReady = () => run.isCurrent() && !!stompClient?.connected;

          // start websocket stomp connection
          stompClient.activate();

          // send clipboard content P2S
          sendClipBoardP2S = async (clipContent, type_ = 'text', generation, outcome) => {
            const sendingSocket = stompSocket;
            const checkCurrent = () => {
              checkClipboardJob(generation);
              if (outcome.automatic && isPaused()) throw new ClipboardSuperseded();
              if (sendingSocket !== stompSocket || (sendingSocket && sendingSocket.readyState !== 1)) {
                throw new ClipboardSuperseded();
              }
            };
            try {
              await makeWayFor('sent');
              checkCurrent();
              if (!stompClient?.connected) return false;
              if (stompClient && stompClient.connected) {
                const socket = stompSocket;
                if (!socket) return false;
                // Finish an already-started STOMP frame before publishing
                // another. Superseded waiters must not prepare more files.
                await socket.flush();
                checkCurrent();
                if (!(await isTypeSharingEnabled(type_))) {
                  outcome.status = 'typeOff';
                  return true;
                }

                let contentSizeBytes = await measureClipboardContent(clipContent, type_, 'Outbound');
                outcome.status = 'tooLarge';
                if (await validateClipboardSize(clipContent, type_, 'Outbound', contentSizeBytes)) {
                  checkCurrent();
                  const plan = await relayRecipients();
                  checkCurrent();
                  // Load original bytes once for this recipient snapshot.
                  if (type_ === 'image' || type_ === 'files') {
                    clipContent = await loadClipboardAttachment(clipContent, type_, generation, size => { contentSizeBytes = size; });
                  }

                  checkCurrent();
                  if (type_ === 'image') contentSizeBytes = clipContent.length;
                  if (!(await validateClipboardSize(clipContent, type_, 'Outbound', contentSizeBytes))) return true;
                  checkCurrent();
                  // The server lists every connection of this account, this phone
                  // included. Without a plan (older servers) nobody knows.
                  const others = hasOwnKey && line ? plan?.named.filter(({session}) => session !== line.name).slice(0, 256) : null;
                  if (hasOwnKey && !others) return false;
                  outcome.status = hasOwnKey ? (others.length ? 'sent' : 'noDevice')
                    : plan && plan.binary.length + plan.legacy.length <= 1 ? 'noDevice' : 'sent';
                  outcome.content = clipContent;
                  // clipboard content hash
                  let sendSkippedNotified = false;
                  const onSendSkipped = n => {
                    if (!sendSkippedNotified) {
                      sendSkippedNotified = true;
                      notifySkippedFiles(n, 'sending');
                    }
                  };
                  if (type_ === 'files') {
                    clipContent = binary.originalContent(clipContent, type_, true, onSendSkipped);
                  }
                  const hcb = await hashCB(clipContent, type_);
                  // Legacy servers still echo. Plaintext hashes cannot tell
                  // an echo apart from another device's genuine resend.
                  let echoKey = null;
                  checkCurrent();
                  if (await newCB(hcb)) {
                    if (block_image_once) {
                      block_image_once = false;
                    } else if (hasOwnKey) {
                      if (others.length) {
                        const content = await binary.encodeContent(clipContent, type_, null, undefined, checkCurrent, onSendSkipped, SEALED_HEADER);
                        await line.inOrder(async () => {
                          const packet = await line.seal(type_, others.map(({session}) => session), content, checkCurrent);
                          if (!(await isClipboardSyncEnabled('send_clipboard'))) outcome.status = 'sendOff';
                          // A large item can take a while to get ready.
                          else if (!(await isTypeSharingEnabled(type_))) outcome.status = 'typeOff';
                          checkCurrent();
                          if (outcome.status !== 'sent') return;
                          stompClient.publish({
                            destination: '/app/clipbinary',
                            headers: {'content-type': binary.CONTENT_TYPE, 'x-clipcascade-recipients': others.map(({id}) => id).join(',')},
                            binaryBody: sealedFrame(packet, type_, {contentSizeBytes}),
                          });
                        });
                        await socket.flush();
                        checkCurrent();
                      }
                      if (outcome.status !== 'sent' && outcome.status !== 'noDevice') return true;
                      await setDataInAsyncStorage('wsStatusMessage', '✅ Connected');
                      previous_clipboard_content_hash = last_sent_hash = hcb;
                    } else {

                      checkCurrent();
                      const encrypted = cipher_enabled === 'true';
                      const messages = [];
                      if (plan?.binary.length) {
                        try {
                          const raw = await binary.encodeContent(
                            clipContent, type_, encrypted ? encryptBinary : null, undefined, checkCurrent, onSendSkipped);
                          checkCurrent();
                          messages.push({destination: '/app/clipbinary',
                            headers: {'content-type': binary.CONTENT_TYPE, 'x-clipcascade-recipients': plan.binary.join(',')},
                            binaryBody: binary.encodeFrame(raw, type_, {contentSizeBytes}, encrypted)});
                        } catch (error) {
                          if (error.message !== 'Binary header too large') throw error;
                          plan.legacy.push(...plan.binary);
                          plan.binary = [];
                        }
                      }
                      if (!plan || plan.legacy.length) {
                        const safeLegacyPayload = type_ === 'files'
                          ? binary.originalContent(clipContent, type_, true, onSendSkipped)
                          : clipContent;
                        let prepared = binary.legacyContent(safeLegacyPayload, type_);
                        if (encrypted) prepared = await encrypt(prepared, envelope => { echoKey = encryptedClipboardEchoKey(type_, envelope); });
                        messages.push({destination: SEND_DESTINATION,
                          headers: plan ? {'x-clipcascade-recipients': plan.legacy.join(',')} : {},
                          body: JSON.stringify({payload: String(prepared), type: type_, metadata: {contentSizeBytes}})});
                      }
                      await setDataInAsyncStorage('wsStatusMessage', '✅ Connected');
                      for (const message of messages) {
                        checkCurrent();
                        if (!(await isClipboardSyncEnabled('send_clipboard'))) {
                          outcome.status = 'sendOff';
                          return true;
                        }
                        // A large item can take a while to get ready.
                        if (!(await isTypeSharingEnabled(type_))) {
                          outcome.status = 'typeOff';
                          return true;
                        }
                        if (!run.isCurrent() || transportStopped) return false;
                        if (message.body && echoKey !== null) sentEchoes.remember(echoKey);
                        try { stompClient.publish(message); }
                        catch (error) {
                          if (message.body && echoKey !== null) sentEchoes.consume(echoKey);
                          throw error;
                        }
                        await socket.flush();
                      }
                      // A frame already submitted can still be echoed by an
                      // older server, even if newer clipboard work supersedes
                      // us while the transport drains. Keep its nonce tracked.
                      await socket.flush();
                      checkCurrent();
                      previous_clipboard_content_hash = last_sent_hash = hcb;
                    }
                  }
                }
              }
              return true;
            } catch (e) {
              if (isClipboardSuperseded(e)) throw e;
              block_image_once = false;
              throw e;
            }
          };

          // stop events and connection P2S
          stopServicesP2S = async () => {
            relayRecipientCache.reset();
            transportStopped = true;
            clipboardJobs.cancel();
            cancelIncoming();
            files_in_memory = null;
            // 1) Stop clipboard listening
            try {
              if (!restarting) await stopClipboard();
              if (clipboardOnChange) {
                clipboardOnChange.remove();
              }
            } catch (e) {
              // no-op
            }

            // 2) Deactivate STOMP client safely
            if (stompClient) {
              // Remove stomp event handlers
              stompClient.onConnect = () => {};
              stompClient.onDisconnect = () => {};
              stompClient.onStompError = () => {};
              stompClient.onWebSocketError = () => {};
              stompClient.onWebSocketClose = () => {};

              // Allow a graceful disconnect, then discard an unresponsive socket.
              // Keep ownership until the old STOMP callbacks are detached.
              try {
                await deactivateStompClient(stompClient);
              } catch (error) {
                transportCleanupFailed = true;
                throw error;
              }
            }
            stompClient = null;
            useLine(null);

            await setDataInAsyncStorage('wsStatusMessage', '✅ Disconnected');
            await setDataInAsyncStorage('wsConnected', 'false');
            cleanupClipboardListeners();
          };
          cleanupTransport = stopServicesP2S;
        } else if (server_mode === 'P2P') {
          // p2p variables
          let myPeerId = null; // Your assigned peer ID from server
          let peers = new Set(); // Current set of known peer IDs in the "room"
          let peerConnections = {}; // Map: peerId -> RTCPeerConnection
          let dataChannels = {};
          const peerReceiveLimits = new Map(); // Map: peerId -> original-content byte limit (null means unlimited)
          isShareTransportReady = () => run.isCurrent() && Object.values(dataChannels).some(channel => channel.readyState === 'open');
          let liveConnectionsCount = 0; // Track open DataChannels
          let pendingPeerList = null;
          let p2pShuttingDown = false;
          let signalingStopped = false;
          let signalingReconnectTimer = null;
          const peerOpChains = {};
          const peerRetryAttempts = {};
          const peerConnectionDeadlines = {};
          const pendingIce = new WeakMap();
          const dataChannelHeartbeatTimers = {};
          const keepalive = () => receiveCapabilityMessage(localReceiveLimit, line?.name);
          // The first message of the other device says its name, and nothing is sent to it before that. It can come in
          // before react-native-webrtc has made the channel here (PeerConnectionObserver.onDataChannel listens first and
          // tells JavaScript later), and is lost then. The next one would come 20 s later. So it is kept by channel.
          const earlyNames = new Map();
          const earlyListener = hasOwnKey && DeviceEventEmitter.addListener('dataChannelReceiveMessage', ({reactTag, type, data}) => {
            if (type !== 'text' || !data.includes('"_cc_keepalive"')) return;
            earlyNames.delete(reactTag);
            earlyNames.set(reactTag, data);
            if (earlyNames.size > 64) earlyNames.delete(earlyNames.keys().next().value);
          });

          // Fragment variables
          let sendingFragmentId = '';
          const discardedFragments = new Map();
          const discardFragment = id => {
            discardedFragments.delete(id);
            discardedFragments.set(id, true);
            if (discardedFragments.size > 1024) discardedFragments.delete(discardedFragments.keys().next().value);
          };
          let receivingFragments = {}; // Map: fragmentId -> array of strings (ordered)
          let sendingFragmentStats = null;
          let receivingFragmentStats = null;

          getP2PStatusMessage = async () => {
            let msg = '📊';
            msg += ` Peers: ${liveConnectionsCount}`;
            if (attachmentLoading?.generation === clipboardJobs.generation) {
              msg += ` | ${attachmentLoading.message}`;
            }
            if (sendingFragmentStats != null) {
              msg += ` | Sending: ${sendingFragmentStats}`;
            }
            if (receivingFragmentStats != null) {
              msg += ` | Receiving: ${receivingFragmentStats}`;
            }
            if (p2pMsg != null) {
              msg += ` | ${p2pMsg}`;
            }
            return msg;
          };

          const resetSendingFragmentId = async () => {
            sendingFragmentId = '';
            sendingFragmentStats = null;
            await resetP2PMsg();
          };

          const clearReceiving = () => {
            Object.keys(receivingFragments).forEach(discardFragment);
            receivingFragments = {};
            receivingFragmentStats = null;
          };
          cancelIncoming = () => {
            sendingFragmentId = '';
            sendingFragmentStats = null;
            clearReceiving();
          };
          const dropPeerFragments = peerId => {
            peerReceiveLimits.delete(peerId);
            for (const [fid, entry] of Object.entries(receivingFragments)) {
              if (entry.peerId === peerId) {
                discardFragment(fid);
                delete receivingFragments[fid];
              }
            }
            if (!Object.keys(receivingFragments).length) receivingFragmentStats = null;
          };
          const resetReceivingFragments = async () => {
            clearReceiving();
            receivingFragmentStats = null;
            await resetP2PMsg();
          };

          // Drop partial fragment buffers idle for FRAGMENT_TTL_MS so a peer
          // that disconnects mid-transfer can't leak memory forever.
          const pruneStaleReceivingFragments = () => {
            const now = Date.now();
            let pruned = 0;
            for (const fid of Object.keys(receivingFragments)) {
              const entry = receivingFragments[fid];
              if (entry && typeof entry.lastReceivedAt === 'number'
                  && (now - entry.lastReceivedAt) > FRAGMENT_TTL_MS) {
                discardFragment(fid);
                delete receivingFragments[fid];
                pruned += 1;
              }
            }
            if (pruned > 0 && Object.keys(receivingFragments).length === 0) {
              receivingFragmentStats = null;
            }
          };

          const resetP2PMsg = async () => {
            p2pMsg = null;
            await p2pStatusMessageChanged();
          };

          const syncLiveConnectionsCount = async () => {
            liveConnectionsCount = Object.values(dataChannels).filter(
              c => c && c.readyState === 'open',
            ).length;
            isP2PStatusMsgChanged = true;
            await p2pStatusMessageChanged();
          };

          const runSerializedPeerOp = (peerId, op) => {
            const prev = peerOpChains[peerId] || Promise.resolve();
            const next = prev.then(() => op()).catch(error => {
              console.warn('P2P operation failed for peer', peerId, error);
            });
            peerOpChains[peerId] = next;
            return next;
          };

          const startDataChannelHeartbeat = (remotePeerId, channel) => {
            if (dataChannelHeartbeatTimers[remotePeerId]) {
              clearInterval(dataChannelHeartbeatTimers[remotePeerId]);
            }
            dataChannelHeartbeatTimers[remotePeerId] = setInterval(() => {
              try {
                pruneStaleReceivingFragments();
                if (run.isCurrent() && channel.readyState === 'open') {
                  channel.send(keepalive());
                }
              } catch (e) {
                // no-op
              }
            }, HEARTBEAT_INTERVAL);
          };

          async function cleanupPeerConnections() {
            p2pShuttingDown = true;
            peerReceiveLimits.clear();
            clipboardJobs.cancel();
            cancelIncoming();
            for (const id of Object.keys(peerConnectionDeadlines)) {
              cancelPeerConnectionDeadline(id);
            }
            try {
              for (const id of Object.keys(dataChannelHeartbeatTimers)) {
                clearInterval(dataChannelHeartbeatTimers[id]);
                delete dataChannelHeartbeatTimers[id];
              }
              for (const [, dc] of Object.entries(dataChannels)) {
                if (dc) {
                  try {
                    dc.onopen = null;
                    dc.onmessage = null;
                    dc.onclose = null;
                    dc.onerror = null;
                    dc.close();
                  } catch (e) {
                    // no-op
                  }
                }
              }
              dataChannels = {};

              for (const [, pc] of Object.entries(peerConnections)) {
                if (pc) {
                  try {
                    pc.onicecandidate = null;
                    pc.ondatachannel = null;
                    pc.onconnectionstatechange = null;
                    pc.close();
                  } catch (e) {
                    // no-op
                  }
                }
              }
              peerConnections = {};

              for (const id of Object.keys(peerRetryAttempts)) {
                delete peerRetryAttempts[id];
              }
              myPeerId = null;
              pendingPeerList = null;
              peers.clear();
              liveConnectionsCount = 0;
              for (const k of Object.keys(peerOpChains)) {
                delete peerOpChains[k];
              }
              await resetReceivingFragments();
              await resetSendingFragmentId();
            } finally {
              p2pShuttingDown = false;
            }
          }

          leavePeers = async () => {
            if (!Object.keys(peerConnections).length) return;
            await cleanupPeerConnections();
            await p2pStatusMessageChanged();
          };

          const initializeWebSocketSignalingClient = track(async () => {
            if (!signalingStopped && wsSignalingClient == null) {
              if (!(await prepareReconnect()) || !run.isCurrent() || signalingStopped) return;
              // For this connection and the direct ones that begin with it.
              const ownLine = hasOwnKey ? await SealedLine.open().catch(() => null) : null;
              if (signalingStopped || wsSignalingClient != null) {
                ownLine?.close();
                return;
              }
              const socket = new WebSocket(websocket_url);
              wsSignalingClient = socket;
              const current = () =>
                run.isCurrent() && !signalingStopped && wsSignalingClient === socket;

              socket.onopen = track(async () => {
                if (!current()) return;
                const cleaned = cleanupPeerConnections(); // The connections are closed when this comes back.
                useLine(ownLine);
                await cleaned;
                await setDataInAsyncStorage('otherKey', 'false');
                if (!current()) return;

                await setDataInAsyncStorage('wsStatusMessage', '✅ Connected');
                await setDataInAsyncStorage('wsConnected', 'true');

                if (enable_websocket_status_notification === 'true') {
                  if (websocket_status_notification_toggle == true) {
                    websocket_status_notification_toggle = false;
                    await showWebSocketStatusNotification(
                      t('notify.connectionBack'),
                    );
                  } else {
                    await notifee.cancelNotification(
                      'ClipCascade_WebSocket_Status_Notification_Id',
                    );
                  }
                }
              });

              socket.onmessage = track(async event => {
                if (!current()) return;
                try {
                  const data = JSON.parse(event.data);
                  switch (data.type) {
                    case 'ASSIGNED_ID':
                      if (myPeerId && myPeerId !== data.peerId) {
                        await cleanupPeerConnections();
                      }
                      myPeerId = data.peerId;
                      if (pendingPeerList != null) {
                        const pending = pendingPeerList;
                        pendingPeerList = null;
                        await handlePeerList(pending);
                      }
                      break;

                    case 'PEER_LIST':
                      await handlePeerList(data.peers);
                      break;

                    case 'OFFER':
                      await handleOffer(data.fromPeerId, data.offer);
                      break;

                    case 'ANSWER':
                      await handleAnswer(data.fromPeerId, data.answer);
                      break;

                    case 'ICE_CANDIDATE':
                      await handleIceCandidate(data.fromPeerId, data.candidate);
                      break;
                  }

                  if (!current()) return;
                  await setDataInAsyncStorage(
                    'wsStatusMessage',
                    '✅ Connected',
                  );
                } catch (e) {
                  if (!current()) return;
                  await setDataInAsyncStorage(
                    'wsStatusMessage',
                    '❌ Inbound Error: ' + e,
                  );
                }
              });

              socket.onerror = track(async event => {
                if (!current()) return;
                block_image_once = false;
                await setDataInAsyncStorage(
                  'wsStatusMessage',
                  webSocketErrorMessage(event),
                );
              });

              socket.onclose = track(async event => {
                if (!current()) return;
                block_image_once = false;
                await connectionLost();
                await setDataInAsyncStorage(
                  'wsStatusMessage',
                  webSocketCloseMessage(event),
                );
                if (!current()) return;
                if (
                  enable_websocket_status_notification === 'true' &&
                  websocket_status_notification_toggle == false &&
                  (await getDataFromAsyncStorage('wsIsRunning')) === 'true' &&
                  current()
                ) {
                  websocket_status_notification_toggle = true;
                  await showWebSocketStatusNotification(
                    t('notify.connectionLost'),
                    -1,
                  );
                }

                if (!current()) return;
                wsSignalingClient = null;
                clearTimeout(signalingReconnectTimer);
                signalingReconnectTimer = setTimeout(async () => {
                  signalingReconnectTimer = null;
                  if (signalingStopped || wsSignalingClient != null) return;
                  const running = await getDataFromAsyncStorage('wsIsRunning');
                  if (
                    !signalingStopped &&
                    wsSignalingClient == null &&
                    running === 'true'
                  ) {
                    initializeWebSocketSignalingClient();
                  }
                // The direct connections of a login that has ended must not go on for longer than it takes to ask.
                }, hasOwnKey && event.reason === 'Session revoked' ? 0 : RECONNECT_WS_TIMER);
              });
            }
          });

          // start websocket signaling connection
          initializeWebSocketSignalingClient();

          // send clipboard content P2P
          sendClipBoardP2P = async (clipContent, type_ = 'text', generation, outcome) => {
            const checkCurrent = () => {
              checkClipboardJob(generation);
              if (outcome.automatic && isPaused()) throw new ClipboardSuperseded();
            };
            try {
              if (!isShareTransportReady()) return false;
              await makeWayFor('sent');
              if (!(await isTypeSharingEnabled(type_))) {
                outcome.status = 'typeOff';
                return;
              }

              let contentSizeBytes = await measureClipboardContent(clipContent, type_, 'Outbound');
              if (hasOwnKey) {
                // A channel that has just opened says its name in its first message.
                const opened = () => Object.values(dataChannels).filter(channel => channel.readyState === 'open');
                for (const until = Date.now() + 2000; Date.now() < until && opened().some(channel => !channel._ccSession);) {
                  await sleep(50);
                  checkCurrent();
                }
                const unnamed = opened().filter(channel => !channel._ccSession).length;
                if (unnamed) console.info(`${unnamed} direct connections have no name and get nothing`);
                if (unnamed === opened().length) {
                  outcome.status = 'noDevice';
                  outcome.content = type_ === 'text' ? clipContent : null;
                  return true;
                }
              }
              const eligiblePeers = () => Object.entries(dataChannels).filter(([peer, channel]) =>
                channel.readyState === 'open' && (!hasOwnKey || channel._ccSession) && allowsContentSize(peerReceiveLimits.get(peer), contentSizeBytes))
                .map(([, channel]) => channel);
              outcome.status = 'tooLarge';
              if (await validateClipboardSize(clipContent, type_, 'Outbound', contentSizeBytes)) {
                checkCurrent();
                if (!eligiblePeers().length) {
                  p2pMsg = '⚠️ Clipboard not sent: content exceeds connected peers’ receive limits.';
                  await p2pStatusMessageChanged();
                  return true;
                }
                checkCurrent();
                const recipients = eligiblePeers();
                const recipientIds = new Map(Object.entries(dataChannels).map(([peer, channel]) => [channel, peer]));
                const binaryPeers = new Set(recipients.filter(channel => channel._ccBinary === true));
                // Load original bytes once for this recipient snapshot.
                if (type_ === 'image' || type_ === 'files') {
                  clipContent = await loadClipboardAttachment(clipContent, type_, generation, size => { contentSizeBytes = size; });
                }

                checkCurrent();
                if (type_ === 'image') contentSizeBytes = clipContent.length;
                if (!(await validateClipboardSize(clipContent, type_, 'Outbound', contentSizeBytes))) return true;
                checkCurrent();
                if (!eligiblePeers().length) {
                  p2pMsg = '⚠️ Clipboard not sent: content exceeds connected peers’ receive limits.';
                  await p2pStatusMessageChanged();
                  return true;
                }
                outcome.status = 'sent';
                outcome.content = clipContent;
                // clipboard content hash
                let p2pSendSkippedNotified = false;
                const onP2pSendSkipped = n => {
                  if (!p2pSendSkippedNotified) {
                    p2pSendSkippedNotified = true;
                    notifySkippedFiles(n, 'sending');
                  }
                };
                if (type_ === 'files') {
                  clipContent = binary.originalContent(clipContent, type_, true, onP2pSendSkipped);
                }
                const hcb = await hashCB(clipContent, type_);
                checkCurrent();
                if (await newCB(hcb)) {
                  if (block_image_once) {
                    block_image_once = false;
                  } else {
                    checkCurrent();
                    await resetSendingFragmentId();
                    checkCurrent();
                    if (!isPaused()) await resetReceivingFragments();
                    checkCurrent();

                    let legacy = null;
                    const getLegacy = () => {
                      if (legacy === null) {
                        const safeLegacyPayload = type_ === 'files'
                          ? binary.originalContent(clipContent, type_, true, onP2pSendSkipped)
                          : clipContent;
                        legacy = binary.legacyContent(safeLegacyPayload, type_);
                      }
                      return legacy;
                    };
                    if (!recipients.length) return false;
                    const encrypted = cipher_enabled === 'true';
                    const groups = [];
                    // One packet for all of them, sealed first and cut into pieces after that.
                    const sealGroup = async () => {
                      let combinedRawPayloadSizeInBytes = 0;
                      const content = await binary.encodeContent(clipContent, type_, null,
                        size => { combinedRawPayloadSizeInBytes = size; }, checkCurrent, onP2pSendSkipped, SEALED_HEADER);
                      const names = [...new Set(recipients.map(channel => channel._ccSession))].filter(name => name !== line.name).slice(0, 256);
                      const channels = recipients.filter(channel => names.includes(channel._ccSession));
                      const parts = binary.fragments(await line.seal(type_, names, content, checkCurrent), FRAGMENT_SIZE);
                      if (parts.length > 65536) throw new Error('Too large for a direct connection');
                      groups.push({useBinary: true, channels, fragments: parts, combinedRawPayloadSizeInBytes});
                    };
                    for (let useBinary of hasOwnKey ? [] : [false, true]) {
                      const channels = recipients.filter(channel => binaryPeers.has(channel) === useBinary);
                      if (!channels.length) continue;
                      checkCurrent();
                      let parts;
                      let combinedRawPayloadSizeInBytes = 0;
                      if (useBinary) {
                        try {
                          const raw = await binary.encodeContent(clipContent, type_, encrypted ? encryptBinary : null,
                            size => { combinedRawPayloadSizeInBytes = size; }, checkCurrent, onP2pSendSkipped);
                          parts = binary.fragments(raw, FRAGMENT_SIZE);
                        } catch (error) {
                          if (error.message !== 'Binary header too large') throw error;
                          parts = [];
                        }
                        if (!parts.length || parts.length > 65536) {
                          useBinary = false;
                          combinedRawPayloadSizeInBytes = Buffer.byteLength(getLegacy(), 'utf8');
                          parts = await fragmentString(encrypted ? await encrypt(getLegacy()) : getLegacy(), FRAGMENT_SIZE, checkCurrent);
                        }
                      } else {
                        combinedRawPayloadSizeInBytes = Buffer.byteLength(getLegacy(), 'utf8');
                        const prepared = encrypted ? await encrypt(getLegacy()) : getLegacy();
                        parts = await fragmentString(prepared, FRAGMENT_SIZE, checkCurrent);
                      }
                      groups.push({useBinary, channels, fragments: parts, combinedRawPayloadSizeInBytes});
                    }
                    checkCurrent();
                    const metadata = {
                      id: await generateUuid(), contentSizeBytes,
                    };
                    checkCurrent();
                    sendingFragmentId = metadata.id;
                    const sendGroups = async () => {
                      if (hasOwnKey) await sealGroup();
                      clipContent = null;
                      const results = await Promise.all(groups.map(group => sendSharedClipboardFragments(
                        group.fragments, group.channels,
                        {...metadata, combinedRawPayloadSizeInBytes: group.combinedRawPayloadSizeInBytes,
                          isFragmented: group.fragments.length > 1, index: 0, totalFragments: group.fragments.length},
                        type_, textEncoder,
                        () => {
                          checkCurrent();
                          if (sendingFragmentId !== metadata.id) throw new ClipboardSuperseded();
                        },
                        async () => {
                          if (!(await isClipboardSyncEnabled('send_clipboard')) || !(await isTypeSharingEnabled(type_))) {
                            throw new ClipboardSuperseded();
                          }
                        },
                        (index, total) => {
                          if (generation === clipboardJobs.generation && sendingFragmentId === metadata.id) {
                            sendingFragmentStats = `${index}/${total}`;
                            isP2PStatusMsgChanged = true;
                          }
                        },
                        channel => dataChannels[recipientIds.get(channel)] === channel
                          && allowsContentSize(peerReceiveLimits.get(recipientIds.get(channel)), contentSizeBytes),
                        hasOwnKey ? (part, meta) => sealedFrame(part, type_, meta)
                          : group.useBinary ? (part, meta) => binary.encodeFrame(part, type_, meta, encrypted) : null,
                      )));
                      const completed = results.reduce((sum, count) => sum + count, 0);
                      checkCurrent();
                      if (completed) previous_clipboard_content_hash = last_sent_hash = hcb;
                      return completed > 0;
                    };
                    try {
                      if (!(await (hasOwnKey ? line.inOrder(sendGroups) : sendGroups()))) return false;
                    } finally {
                      if (sendingFragmentId === metadata.id) await resetSendingFragmentId();
                    }
                  }
                }
              }
            } catch (e) {
              checkCurrent();
              if (isClipboardSuperseded(e)) throw e;
              block_image_once = false;
              await resetSendingFragmentId();
              checkCurrent();
              p2pMsg = '❌ P2P Outbound Error: ' + JSON.stringify(e, null, 2);
              await p2pStatusMessageChanged();
              throw e;
            }
          };

          // stop events and connection P2P
          stopServicesP2P = async () => {
            transportStopped = true;
            clipboardJobs.cancel();
            cancelIncoming();
            files_in_memory = null;
            // This service must stay stopped even if a newer service sets the
            // shared running flag back to true before an old retry completes.
            signalingStopped = true;
            clearTimeout(signalingReconnectTimer);
            signalingReconnectTimer = null;
            // 1) Stop listening to clipboard events
            try {
              if (!restarting) await stopClipboard();
              if (clipboardOnChange) {
                clipboardOnChange.remove();
              }
            } catch (e) {
              // no-op
            }

            // 2) Clean up the WebSocket (signaling client)
            if (wsSignalingClient) {
              // Remove all listeners so it won't re-fire or reconnect
              wsSignalingClient.onopen = null;
              wsSignalingClient.onmessage = null;
              wsSignalingClient.onerror = null;
              wsSignalingClient.onclose = null;

              // Close it
              try {
                wsSignalingClient.close();
              } catch (e) {
                // no-op
              }
            }
            wsSignalingClient = null;

            // 3) Close all DataChannels and RTCPeerConnections
            await cleanupPeerConnections();
            useLine(null);
            if (earlyListener) earlyListener.remove();

            // 4) Finally, stop the foreground service
            await setDataInAsyncStorage('wsStatusMessage', '✅ Disconnected');
            await setDataInAsyncStorage('wsConnected', 'false');
            await setDataInAsyncStorage('p2pStatusMessage', '');
            cleanupClipboardListeners();
          };
          cleanupTransport = stopServicesP2P;

          // send message to websocket signaling server
          const signalingSend = async obj => {
            try {
              if (
                run.isCurrent() &&
                wsSignalingClient &&
                wsSignalingClient.readyState === WebSocket.OPEN
              ) {
                wsSignalingClient.send(JSON.stringify(obj));
                await setDataInAsyncStorage('wsStatusMessage', '✅ Connected');
              }
            } catch (e) {
              await setDataInAsyncStorage(
                'wsStatusMessage',
                '❌ Outbound Error: ' + e,
              );
            }
          };

          // receive clipboard content P2P
          const onDataChannelMessage = async (messageJson, peerId) => {
            try {
              const message = frameOf(messageJson);
              const isBinary = message._cc_binary === true;
              if (message && message._cc_keepalive === true) {
                const channel = dataChannels[peerId];
                if (channel) channel._ccBinary = message.capabilities?.version === 1
                  && Array.isArray(message.capabilities.transferFormats) && message.capabilities.transferFormats.includes('ccb1');
                readReceiveCapability(message, peerReceiveLimits, peerId);
                return;
              }
              if (hasOwnKey && (!isBinary || message.sealed !== 2)) throw dropped('form');

              if (!(await isClipboardSyncEnabled('receive_clipboard'))) {
                await resetReceivingFragments();
                return;
              }

              let cb = isBinary ? message.payload : String(message.payload);
              const type_ = message.type ?? 'text';
              const metadata = message.metadata;
              if (!acceptsClipboardFragment(metadata, receivingFragments, discardedFragments)) return;
              // Check if the payload exceeds the maximum size: first layer protection
              // Legacy payload sizes include overhead. When original size is
              // absent, defer to the decoded-content validation below.
              const announcedSize = metadataContentSize(metadata);
              if (!allowsContentSize(localReceiveLimit, announcedSize)) {
                if (metadata?.id) {
                  delete receivingFragments[metadata.id];
                  discardFragment(metadata.id);
                }
                if (!Object.keys(receivingFragments).length) receivingFragmentStats = null;
                p2pMsg = `⚠️ Content size limit exceeded: ${announcedSize} bytes exceeds ${max_clipboard_size_local_limit_bytes} bytes`;
                await p2pStatusMessageChanged();
                return;
              }

              let generation = metadata && receivingFragments[metadata.id]?.generation;
              if (metadata == null || (metadata.index === 0 && generation == null)) {
                if (isPaused()) {
                  generation = clipboardJobs.generation;
                } else {
                  generation = clipboardJobs.cancel();
                  await resetSendingFragmentId();
                  checkArrival(generation);
                  await clearFiles(true);
                }
              }
              checkArrival(generation);
              await clearShareFailure(generation);
              checkArrival(generation);

              // Fragmented message handling
              if (metadata != null && metadata.isFragmented) {
                pruneStaleReceivingFragments();
                receivingFragmentStats = `${metadata.index + 1}/${
                  metadata.totalFragments
                }`;
                await p2pStatusMessageChanged();
                checkArrival(generation);

                if (metadata.id in receivingFragments) {
                  const entry = receivingFragments[metadata.id];
                  if (entry.peerId !== peerId || entry.fragments.length !== metadata.totalFragments || entry.type !== type_ || entry.binary !== isBinary || entry.encrypted !== message.encrypted) {
                    await resetReceivingFragments();
                    return;
                  }
                  checkArrival(entry.generation);
                  if (isBinary) {
                    if (metadata.index !== entry.nextIndex || metadata.contentSizeBytes !== entry.size
                        || entry.bytes + cb.length > entry.size + (hasOwnKey ? SEALED_ROOM : 65536 + 64)) throw new Error('Invalid binary fragment sequence or size');
                    entry.nextIndex++;
                    entry.bytes += cb.length;
                  }
                  entry.fragments[metadata.index] = cb;
                  entry.lastReceivedAt = Date.now();

                  // If this is the last fragment, try to combine
                  if (metadata.index === metadata.totalFragments - 1) {
                    // Check if all fragments are present (none is empty)
                    if (entry.fragments.every(frag => frag !== '')) {
                      // Join them all together into one payload
                      cb = isBinary ? binary.concat(entry.fragments) : entry.fragments.join('');
                      discardFragment(metadata.id);
                      delete receivingFragments[metadata.id];
                    } else {
                      // Missing fragment(s): error out
                      await resetReceivingFragments();
                      p2pMsg =
                        'Failed to receive: One or more fragments are missing or the clipboard changed before completion.';
                      await p2pStatusMessageChanged();
                      return;
                    }
                  } else {
                    // Not the last fragment, so we don't proceed further
                    return;
                  }
                } else {
                  if (!isPaused()) await resetReceivingFragments();
                  checkArrival(generation);
                  receivingFragments[metadata.id] = {
                    lastReceivedAt: Date.now(),
                    peerId, generation, type: type_, binary: isBinary, encrypted: message.encrypted,
                    nextIndex: 1, bytes: cb.length, size: metadata.contentSizeBytes,
                    fragments: Array(metadata.totalFragments).fill(''),
                  };
                  receivingFragments[metadata.id].fragments[metadata.index] = cb;
                  return;
                }
              }

              checkArrival(generation);
              await makeWayFor(type_);
              checkArrival(generation);

              // decrypt
              if (isBinary) {
                const payload = cb;
                cb = await patiently(() => (hasOwnKey ? openSealed({...message, payload}, line) : decodeBinary({...message, payload})));
                if (hasOwnKey && line?.isFull) wsSignalingClient?.close();
              } else if (cipher_enabled === 'true') {
                try {
                  cb = await decrypt(JSON.parse(cb));
                } catch (error) {
                  throw new Error(
                    `Encryption must be enabled on all devices if enabled. JSON parsing failed: ${error.message}`,
                  );
                }
              }

              // Validate & sanitize legacy JSON files before hash, size check, notification, and files_in_memory
              cb = normalizeInboundPayload(cb, type_, isBinary, n => notifySkippedFiles(n, 'receiving'));

              checkArrival(generation);
              // hash clipboard content
              const hcb = await patiently(() => hashCB(cb, type_));
              checkArrival(generation);
              if (await isNewArrival(hcb)) {
                previous_clipboard_content_hash = isPaused() ? '' : hcb;

                if (!isPaused()) {
                  await resetReceivingFragments();
                } else if (!Object.keys(receivingFragments).length) {
                  receivingFragmentStats = null;
                  await resetP2PMsg();
                }
                // validate clipboard size
                if (await validateClipboardSize(cb, type_, 'Inbound')) {
                  if (!(await isClipboardSyncEnabled('receive_clipboard'))) {
                    await resetReceivingFragments();
                    return;
                  }
                  if (!isPaused()) await NativeBridgeModule.discardPendingShare();
                  checkArrival(generation);
                  // set clipboard content
                  if (type_ !== 'files' && isPaused()) {
                    await keepForLater(type_, cb);
                  } else if (type_ === 'text') {
                    await copyText(cb);
                    forgetHeldBack();
                    recordHistory({type: type_, content: cb, source: 'remote'});
                  } else if (type_ === 'image') {
                    block_image_once = true;
                    await NativeBridgeModule.copyBase64ImageToClipboardUsingCache(
                      binary.legacyContent(cb, type_),
                    );
                    recordHistory({type: type_, content: cb, source: 'remote'});
                  } else if (type_ === 'files') {
                    await showFilesDownloadNotification(cb);
                    checkArrival(generation);

                    files_in_memory = cb;
                    await setDataInAsyncStorage(
                      'filesAvailableToDownload',
                      'true',
                    );
                  }
                }
              }
              await clearShareFailure(generation);
            } catch (e) {
              if (droppedWhy(e)) {
                await leaveOut(droppedWhy(e));
                return;
              }
              countIfLost(e);
              if (isClipboardSuperseded(e)) return;
              await resetReceivingFragments();
              p2pMsg = '❌ P2P Inbound Error: ' + e;
              await p2pStatusMessageChanged();
            }
          };

          /**
           * The server gave us the entire list of peers in the "room".
           * For each peer, create a PeerConnection if we don't have one yet.
           */
          const handlePeerList = async peerList => {
            if (!myPeerId) {
              pendingPeerList = Array.isArray(peerList) ? [...peerList] : [];
              return;
            }
            const updatedPeers = new Set(peerList);
            peers = updatedPeers;
            await removeStalePeers(updatedPeers);

            await Promise.all([...peers].map(pid => runSerializedPeerOp(pid, async () => {
              if (!run.isCurrent() || p2pShuttingDown || !myPeerId || !peers.has(pid) || pid === myPeerId) return;
              if (!peerConnections[pid]) {
                // Create new PeerConnection
                const pc = await createPeerConnection(pid);
                peerConnections[pid] = pc;

                // Tie-breaker: only the "lower" ID makes the offer to avoid collisions
                if (myPeerId < pid) {
                  const channel = await pc.createDataChannel('cliptext');
                  dataChannels[pid] = channel;
                  await setupDataChannel(pid, channel);
                  await createOffer(pid);
                }
              }
            })));
          };

          /**
           * Close connections and data channels for peers that no longer exist in PEER_LIST.
           */
          const removeStalePeers = async updatedPeers => {
            // 1) Find which peer IDs are no longer present
            const stalePeerIds = Object.keys(peerConnections).filter(
              pid => !updatedPeers.has(pid),
            );
            // 2) For each stale peer, close data channel and peer connection
            for (const oldPid of stalePeerIds) {
              dropPeerFragments(oldPid);
              cancelPeerConnectionDeadline(oldPid);
              delete peerOpChains[oldPid];
              delete peerRetryAttempts[oldPid];
              if (dataChannelHeartbeatTimers[oldPid]) {
                clearInterval(dataChannelHeartbeatTimers[oldPid]);
                delete dataChannelHeartbeatTimers[oldPid];
              }
              if (dataChannels[oldPid]) {
                try {
                  dataChannels[oldPid].onopen = null;
                  dataChannels[oldPid].onmessage = null;
                  dataChannels[oldPid].onclose = null;
                  dataChannels[oldPid].onerror = null;
                  dataChannels[oldPid].close();
                } catch (err) {}
                delete dataChannels[oldPid];
              }

              if (peerConnections[oldPid]) {
                try {
                  peerConnections[oldPid].onicecandidate = null;
                  peerConnections[oldPid].ondatachannel = null;
                  peerConnections[oldPid].onconnectionstatechange = null;
                  peerConnections[oldPid].close();
                } catch (err) {}
                delete peerConnections[oldPid];
              }
            }
            await syncLiveConnectionsCount();
          };

          const disposePeerConnection = async peerId => {
            dropPeerFragments(peerId);
            cancelPeerConnectionDeadline(peerId);
            if (dataChannelHeartbeatTimers[peerId]) {
              clearInterval(dataChannelHeartbeatTimers[peerId]);
              delete dataChannelHeartbeatTimers[peerId];
            }
            const dc = dataChannels[peerId];
            if (dc) {
              try {
                dc.onopen = null;
                dc.onmessage = null;
                dc.onclose = null;
                dc.onerror = null;
                dc.close();
              } catch (e) {
                // no-op
              }
              delete dataChannels[peerId];
            }
            const pc = peerConnections[peerId];
            if (pc) {
              try {
                pc.onicecandidate = null;
                pc.ondatachannel = null;
                pc.onconnectionstatechange = null;
                pc.close();
              } catch (e) {
                // no-op
              }
              delete peerConnections[peerId];
            }
            await syncLiveConnectionsCount();
          };

          const cancelPeerConnectionDeadline = peerId => {
            if (peerConnectionDeadlines[peerId] != null) {
              clearTimeout(peerConnectionDeadlines[peerId]);
              delete peerConnectionDeadlines[peerId];
            }
          };

          const peerConnectionTimedOut = (peerId, pc) => {
            if (peerConnections[peerId] !== pc) return;
            delete peerConnectionDeadlines[peerId];
            if (!run.isCurrent() || p2pShuttingDown || signalingStopped || !myPeerId || !peers.has(peerId)) return;
            if (dataChannels[peerId]?.readyState === 'open') return;
            console.warn('P2P: data channel did not open within 90s; scheduling recovery',
              peerId, pc.connectionState, pc.iceConnectionState, pc.signalingState);
            recoverPeerTransport(peerId, pc);
          };

          /**
           * Create and return a RTCPeerConnection, set up listeners for ICE + DataChannel.
           */
          const createPeerConnection = async remotePeerId => {
            if (!run.isCurrent()) throw new Error('Sync run is stopping');
            const pc = new RTCPeerConnection({
              iceServers: [
                {
                  urls: stun_url,
                },
              ],
            });

            pc.onicecandidate = track(async event => {
              if (event.candidate) {
                await signalingSend({
                  type: 'ICE_CANDIDATE',
                  fromPeerId: myPeerId,
                  toPeerId: remotePeerId,
                  candidate: event.candidate,
                });
              }
            });

            pc.ondatachannel = track(async event => {
              const channel = event.channel;
              if (peerConnections[remotePeerId] !== pc) {
                channel.close();
                return;
              }
              dataChannels[remotePeerId] = channel;
              await setupDataChannel(remotePeerId, channel, earlyNames.get(channel._reactTag));
            });

            pc.onconnectionstatechange = () => {
              const st = pc.connectionState;
              if (st === 'failed' || st === 'closed') {
                recoverPeerTransport(remotePeerId, pc);
              }
            };

            cancelPeerConnectionDeadline(remotePeerId);
            peerConnectionDeadlines[remotePeerId] = setTimeout(
              () => peerConnectionTimedOut(remotePeerId, pc), P2P_CONNECTION_TIMEOUT_MS,
            );
            return pc;
          };

          /**
           * Create an SDP offer for remotePeerId and send via signaling.
           */
          const createOffer = async remotePeerId => {
            const pc = peerConnections[remotePeerId];
            const offer = await pc.createOffer();
            await pc.setLocalDescription(offer);

            await signalingSend({
              type: 'OFFER',
              fromPeerId: myPeerId,
              toPeerId: remotePeerId,
              offer: pc.localDescription,
            });
          };

          const recoverPeerTransport = track(async (remotePeerId, deadPc) => {
            if (!run.isCurrent() || p2pShuttingDown || signalingStopped || !myPeerId || !peers.has(remotePeerId)) {
              return;
            }
            deadPc = deadPc || peerConnections[remotePeerId];
            if (!deadPc || peerConnections[remotePeerId] !== deadPc) {
              return;
            }
            const attempt = peerRetryAttempts[remotePeerId] || 0;
            await waitForRetry(Math.min(2 ** Math.min(attempt, 5), 30) * 1000);
            await runSerializedPeerOp(remotePeerId, async () => {
              if (!run.isCurrent() || p2pShuttingDown || signalingStopped || !myPeerId || !peers.has(remotePeerId)) {
                return;
              }
              if (deadPc != null && peerConnections[remotePeerId] !== deadPc) {
                return;
              }
              const ch = dataChannels[remotePeerId];
              // A failed transport can leave its channel reporting open. Only
              // suppress a queued retry when the transport has actually recovered.
              if (ch && ch.readyState === 'open' &&
                  deadPc.connectionState === 'connected' &&
                  ['connected', 'completed'].includes(deadPc.iceConnectionState)) {
                return;
              }
              peerRetryAttempts[remotePeerId] = Math.min(attempt + 1, 5);
              await disposePeerConnection(remotePeerId);
              if (!run.isCurrent() || p2pShuttingDown || signalingStopped || !myPeerId || !peers.has(remotePeerId)) {
                return;
              }
              const newPc = await createPeerConnection(remotePeerId);
              peerConnections[remotePeerId] = newPc;
              if (myPeerId < remotePeerId) {
                const channel = await newPc.createDataChannel('cliptext');
                dataChannels[remotePeerId] = channel;
                await setupDataChannel(remotePeerId, channel);
                await createOffer(remotePeerId);
              }
            });
          });

          /**
           * Handle incoming OFFER from remote, then respond with ANSWER.
           */
          const handleOffer = async (fromPeerId, offer) => {
            if (!run.isCurrent() || p2pShuttingDown) {
              return;
            }
            // Ignore delayed/stale OFFERs for peers removed from the latest PEER_LIST.
            // Startup guard: allow early signaling before ASSIGNED_ID/PEER_LIST is ready.
            if (myPeerId && peers.size > 0 && !peers.has(fromPeerId)) {
              return;
            }
            await runSerializedPeerOp(fromPeerId, async () => {
              if (!run.isCurrent() || p2pShuttingDown) {
                return;
              }
              // TOCTOU guard: PEER_LIST can change after the outer fast-path check.
              if (myPeerId && peers.size > 0 && !peers.has(fromPeerId)) {
                return;
              }
              // Full new offer (e.g. after peer recovery): must not apply on an
              // existing connected PC or datachannel counts diverge across devices.
              let pc = peerConnections[fromPeerId];
              if (pc && !(pc.signalingState === 'stable' &&
                  !pc.remoteDescription && pc.connectionState === 'new')) {
                await disposePeerConnection(fromPeerId);
                pc = null;
              }
              if (!pc) {
                pc = await createPeerConnection(fromPeerId);
                peerConnections[fromPeerId] = pc;
              }

              await pc.setRemoteDescription(new RTCSessionDescription(offer));
              await flushPendingIce(pc);
              const answer = await pc.createAnswer();
              await pc.setLocalDescription(answer);

              await signalingSend({
                type: 'ANSWER',
                fromPeerId: myPeerId,
                toPeerId: fromPeerId,
                answer: pc.localDescription,
              });
            });
          };

          /**
           * Handle incoming ANSWER from remote to our previously sent OFFER.
           */
          const flushPendingIce = async pc => {
            const candidates = pendingIce.get(pc) || [];
            pendingIce.delete(pc);
            for (const candidate of candidates) {
              await pc.addIceCandidate(candidate);
            }
          };

          const handleAnswer = async (fromPeerId, answer) => {
            await runSerializedPeerOp(fromPeerId, async () => {
              const pc = peerConnections[fromPeerId];
              if (!pc) {
                return;
              }
              if (
                pc.connectionState === 'failed' ||
                pc.connectionState === 'closed'
              ) {
                return;
              }

              if (pc.signalingState !== 'have-local-offer') return;
              await pc.setRemoteDescription(new RTCSessionDescription(answer));
              await flushPendingIce(pc);
            });
          };

          /**
           * Handle incoming ICE candidate from remote peer.
           */
          const handleIceCandidate = async (fromPeerId, candidateData) => {
            await runSerializedPeerOp(fromPeerId, async () => {
              const pc = peerConnections[fromPeerId];
              if (!pc) {
                return;
              }
              if (
                pc.connectionState === 'failed' ||
                pc.connectionState === 'closed'
              ) {
                return;
              }

              const candidate = new RTCIceCandidate(candidateData);
              if (!pc.remoteDescription) {
                const candidates = pendingIce.get(pc) || [];
                if (candidates.length < 256) candidates.push(candidate);
                pendingIce.set(pc, candidates);
                return;
              }
              await pc.addIceCandidate(candidate);
            });
          };

          /**
           * Set up DataChannel for remotePeerId.
           */
          const setupDataChannel = async (remotePeerId, channel, early) => {
            channel.binaryType = 'arraybuffer';
            channel.onopen = track(async () => {
              if (dataChannels[remotePeerId] !== channel) return;
              cancelPeerConnectionDeadline(remotePeerId);
              delete peerRetryAttempts[remotePeerId];
              channel.send(keepalive());
              startDataChannelHeartbeat(remotePeerId, channel);
              await syncLiveConnectionsCount();
            });

            const receiveMessage = serializeClipboardMessages(async data => {
              if (run.isCurrent() && !transportStopped && dataChannels[remotePeerId] === channel) {
                await onDataChannelMessage(data, remotePeerId);
              }
            }, () => localClipboardEpoch);
            // The name of a device counts at once. Something that is copied here meanwhile drops what waits in the queue.
            const readName = data => {
              if (!hasOwnKey || typeof data !== 'string' || !data.includes('"_cc_keepalive"')) return;
              try {
                const {session} = JSON.parse(data);
                if (binary.isSession(session)) channel._ccSession = session;
              } catch {
                // Whatever it is, it is looked at in its turn.
              }
            };
            const onMessage = track(e => {
              readName(e.data);
              return receiveMessage(e.data);
            });
            channel.onmessage = onMessage;
            if (early) onMessage({data: early});

            channel.onclose = track(async () => {
              if (dataChannels[remotePeerId] !== channel) return;
              dropPeerFragments(remotePeerId);
              const pc = peerConnections[remotePeerId];
              if (dataChannelHeartbeatTimers[remotePeerId]) {
                clearInterval(dataChannelHeartbeatTimers[remotePeerId]);
                delete dataChannelHeartbeatTimers[remotePeerId];
              }
              await syncLiveConnectionsCount();
              await recoverPeerTransport(remotePeerId, pc);
            });

            channel.onerror = track(async err => {
              p2pMsg = '❌ DataChannel error with ' + remotePeerId + ': ' + err;
              await p2pStatusMessageChanged();
            });

            if (channel.readyState === 'open') {
              await channel.onopen();
            }
          };
        }

        // send clipboard content
        const sendClipBoard = async (clipContent, type_ = 'text', outcome = newSendOutcome()) => {
          if (!run.isCurrent() || transportStopped) return false;
          // Native observation metadata identifies our own writes. A real
          // local copy must not be suppressed merely because its text or URI
          // matches a previous received item.
          block_image_once = false;
          const generation = clipboardJobs.cancel();
          if (!isPaused()) {
            localClipboardEpoch++;
            cancelIncoming();
          }
          let sent;
          try {
            await makeWayFor('sent');
            checkClipboardJob(generation);
            await clearShareFailure(generation);
            checkClipboardJob(generation);
            if (!(await isClipboardSyncEnabled('send_clipboard'))) {
              outcome.status = 'sendOff';
              return;
            }
            checkClipboardJob(generation);
            sent = server_mode === 'P2S'
              ? await sendClipBoardP2S(clipContent, type_, generation, outcome)
              : await sendClipBoardP2P(clipContent, type_, generation, outcome);
            checkClipboardJob(generation);
            if (sent === false) {
              throw new Error('Clipboard not sent: connection unavailable, busy, or interrupted. Copy/share it again when connected.');
            }
            await clearShareFailure(generation);
          } catch (error) {
            // A newer local copy or inbound item can arrive while an awaited
            // send is returning false or failing. It is cancellation, not a
            // connection error belonging to the current clipboard item.
            if (generation !== clipboardJobs.generation || isClipboardSuperseded(error)) {
              outcome.status = 'superseded';
              return true;
            }
            throw error;
          }
          return sent;
        };

        const sendShare = async (content, type, share) => {
          block_image_once = false;
          // 'share' comes from another app. 'clipboard' and 'history' are
          // taps on Send, which means "send it now", also a second time.
          const tapped = share.origin !== 'share';
          if (tapped && type === 'text' && share.confirmed !== true && await mustAsk(content)) {
            AppTools.finishSend(share.requestId, 'maybeSensitive');
            return true;
          }
          if (share.origin === 'clipboard') forgetHeldBack();
          if (tapped) previous_clipboard_content_hash = '';
          const expectedGeneration = clipboardJobs.generation + 1;
          const outcome = newSendOutcome();
          const result = await sendClipBoard(content, type, outcome);
          const status = result === false ? 'failed' : outcome.status;
          // An item sent from the history is in the history already.
          recordSentItem(type, outcome, share.sensitive === true || share.origin === 'history');
          if (tapped) AppTools.finishSend(share.requestId, status);
          if (!tapped && run.isCurrent() && type === 'text' && clipboardJobs.generation === expectedGeneration) {
            try {
              await copyText(content);
            } catch (error) {
              await setDataInAsyncStorage('wsStatusMessage', '❌ Clipboard error: ' + error);
            }
          }
          return result;
        };
        // Files from another app can go straight to one device, if there is one.
        const sendShareAsBefore = async (...args) => {
          try {
            if ((await sendShare(...args)) === false) throw new Error('Share was interrupted. Share it again.');
          } catch (error) {
            await setDataInAsyncStorage('wsStatusMessage', '❌ Share failed: ' + error);
          }
        };

        let deliveringShare = false;
        async function processPendingShares() {
          if (!run.isCurrent() || deliveringShare) return;
          deliveringShare = true;
          try {
            while (await deliverPendingShare(
              NativeBridgeModule,
              isShareTransportReady,
              async (content, type, share) => {
                const asBefore = () => sendShareAsBefore(content, type, share);
                if (share.origin === 'share' && share.mayAsk && await canShareByCode()) {
                  // It may be for somebody else, so nothing leaves before the person has chosen.
                  offerContent({type, content}, asBefore);
                  return true;
                }
                const offered = share.origin === 'share' && type === 'files' && await offerSharedFiles(content, asBefore);
                return offered || sendShare(content, type, share);
              },
              async (error, share, connected) => {
                if (share.origin !== 'share') {
                  // Direct mode has nobody to send to until another device joins.
                  const alone = server_mode === 'P2P' && (await getDataFromAsyncStorage('wsConnected')) === 'true';
                  AppTools.finishSend(share.requestId, connected ? 'failed' : alone ? 'noDevice' : 'notConnected');
                  return;
                }
                await setDataInAsyncStorage('wsStatusMessage', '❌ Share failed: ' + error);
              },
              revision => clipboardRevisions.baseline(revision),
            )) {
              // Each entry is consumed once; this only handles a newly arrived share.
            }
          } finally {
            deliveringShare = false;
          }
        }
        DeviceEventEmitter.addListener('SHARE_AVAILABLE', () => {
          processPendingShares().catch(error => {
            setDataInAsyncStorage('wsStatusMessage', '❌ Share failed: ' + error);
          });
        });

        // terminate service when wsIsRunning is false
        const stopServices = async () => {
          if (server_mode === 'P2S') {
            await stopServicesP2S();
          } else if (server_mode === 'P2P') {
            await stopServicesP2P();
          }

          cleanupClipboardListeners();
          await run.drain();
        };

        function sleep(ms) {
          return new Promise(res => setTimeout(res, ms));
        }

        async function pollFlagsLoop() {
          const POLL_KEYS = [
            'wsIsRunning',
            'downloadFiles',
            'filesAvailableToDownload',
          ];

          while (true) {
            const json = NativeBridgeModule.getFlagsSync(POLL_KEYS);
            const latest = JSON.parse(json);

            if (run.isCurrent() && restarting && latest.wsIsRunning === 'true') {
              await stopServices();
              return true;
            }

            // check if wsIsRunning is true or else terminate the service
            if (!run.isCurrent() || latest.wsIsRunning !== 'true') {
              restarting = false;
              await stopServices();
              break;
            }

            await processPendingShares();

            // What was copied meanwhile was not looked at, so nobody knows any
            // more whether the clipboard still holds what came or went last.
            if (wasPaused && !isPaused()) previous_clipboard_content_hash = '';
            wasPaused = isPaused();

            // The shared checker gates requests to once a day and deduplicates
            // concurrent screen/service checks. Never delay clipboard polling.
            checkForUpdates();

            if (isP2PStatusMsgChanged) {
              isP2PStatusMsgChanged = false;
              await setDataInAsyncStorage(
                'p2pStatusMessage',
                await getP2PStatusMessage(),
              );
            }

            // check if user wants to download files
            if (
              latest.downloadFiles === 'true'
            ) {
              let saved = 0;
              let total = 0;
              let dirPath = '';
              const downloadId = String(Date.now());
              const reportDownload = async (message, inProgress, canOpenFolder = false, failed = false) => {
                await setDataInAsyncStorage('fileDownloadStatus', message);
                // Notification permission must not determine whether saving succeeds.
                try {
                  if (!inProgress && !failed &&
                      (await getDataFromAsyncStorage('download_notifications')) === 'false') {
                    await notifee.cancelNotification('ClipCascade_Download_Files_Progress_Notification_Id');
                    return;
                  }
                  await notifee.displayNotification({
                    id: 'ClipCascade_Download_Files_Progress_Notification_Id',
                    title: inProgress ? t('notify.saving') : t('notify.saved'),
                    body: canOpenFolder ? `${message} ${t('files.openFolder')}` : message,
                    data: canOpenFolder ? {downloadDirectory: dirPath, downloadId} : {},
                    android: {
                      channelId: 'ClipCascade_Progress',
                      smallIcon: 'ic_small_icon',
                      onlyAlertOnce: true,
                      ongoing: inProgress,
                      progress: inProgress ? {max: total, current: saved} : undefined,
                      pressAction: {id: canOpenFolder ? 'open-download-folder' : 'default', launchActivity: 'default'},
                    },
                  });
                } catch (notificationError) {
                  console.warn('Could not show download notification', notificationError);
                }
              };
              try {
                // Snapshot the batch; incoming clipboard updates can replace files_in_memory.
                const files = typeof files_in_memory === 'string' ? JSON.parse(files_in_memory) : (files_in_memory || {});
                const entries = Object.entries(files);
                total = entries.length;
                await setDataInAsyncStorage('fileDownloadInProgress', 'true');
                await setDataInAsyncStorage('downloadFiles', 'false');
                dirPath = await getDataFromAsyncStorage('dirPath');
                if (!total || latest.filesAvailableToDownload !== 'true') {
                  throw Object.assign(new Error('No files to save'), {code: 'FILES_GONE'});
                }
                await reportDownload(t('files.progress', {saved, total}), true);
                for (const [name, content] of entries) {
                  await NativeBridgeModule.saveBase64Files(
                    dirPath,
                    JSON.stringify({[name]: typeof content === 'string' ? content : binary.toBase64(content)}),
                  );
                  saved += 1;
                  await reportDownload(t('files.progress', {saved, total}), true);
                }
                await reportDownload(t('files.saved', {count: saved, folder: downloadDirectoryLabel(dirPath)}), false, true);
              } catch (e) {
                await reportDownload(
                  t('files.failed', {saved, total, reason: t(fileErrorKey(e))}),
                  false,
                  saved > 0,
                  true,
                );
              } finally {
                await setDataInAsyncStorage('downloadFiles', 'false');
                await setDataInAsyncStorage('fileDownloadInProgress', 'false');
              }
            }
            await sleep(1000);
          }
        }

        return await pollFlagsLoop();
      } catch (error) {
        try {
          await cleanupTransport();
        } finally {
          cleanupClipboardListeners();
          // Cleanup reports Disconnected; publish the failure afterwards so
          // the dashboard can explain why the service stopped.
          await setDataInAsyncStorage('wsStatusMessage', '❌ Error: ' + error);
        }
        return false;
      }
    };
    try {
      while (await runTransport()) {
        // Keep the foreground notification alive while replacing the transport.
      }
    } finally {
      bridge.requestServiceRunStopSync(runId, false);
      heartbeatStopped = true;
      clearInterval(heartbeatTimer);
      pauseListener.remove();
      serviceController.abort();
      await notificationWork;
      // Keep ownership until every old callback and native cleanup completes.
      // If cleanup fails/hangs, a new start times out instead of overlapping.
      await stopFileSharing();
      await stopClipboard();
      cleanupClipboardListeners();
      await run.drain();
      if (transportCleanupFailed) throw new Error('Sync transport cleanup failed; restart ClipCascade before starting sync again.');
      if (run.isOwner()) {
        await notifee.stopForegroundService();
        await setDataInAsyncStorage('wsIsRunning', 'false');
        await setDataInAsyncStorage('wsForegroundServiceTerminated', 'true');
        bridge.releaseServiceRunSync(runId);
      }
    }
  });

  try {
    // Create a notification channel for the foreground service
    const channelId = await notifee.createChannel({
      id: 'ClipCascade',
      name: t('notify.channelSync'),
      importance: AndroidImportance.LOW,
      sound: '',
    });

    // Display a notification to start the foreground service
    const first = syncNotification(channelId, hasOwnKey);
    shownNotification = JSON.stringify(first);
    await notifee.displayNotification({...first, android: {...first.android, asForegroundService: true}});

    // Create a notification channel for download progress
    await notifee.createChannel({
      id: 'ClipCascade_Progress',
      name: t('notify.channelFiles'),
      importance: AndroidImportance.DEFAULT,
    });

    // Create a notification channel for connection status
    await notifee.createChannel({
      id: 'ClipCascade_Connection_Status',
      name: t('notify.channelConnection'),
      importance: AndroidImportance.HIGH,
    });

    return [true, 'Foreground service is running'];
  } catch (error) {
    if (!runnerStarted && run.isOwner()) {
      bridge.requestServiceRunStopSync(runId, false);
      await notifee.stopForegroundService();
      await setDataInAsyncStorage('wsForegroundServiceTerminated', 'true');
      bridge.releaseServiceRunSync(runId);
    }
    return [false, error];
  }
};
