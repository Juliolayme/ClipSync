// What share-core.js asks for, made of what the phone has: the cryptography and
// the files of android/…/share, the WebSocket of React Native and WebRTC.
import {NativeModules} from 'react-native';
import {RTCPeerConnection} from 'react-native-webrtc';
import {fromBase64, toBase64} from './BinaryProtocol';
import core from './share/share-core';

const tools = NativeModules.ShareTools;

// The errors of the native half say why with a code.
const withReason = promise => promise.catch(error => {
  if (error?.code === 'SPACE') error.reason = 'space';
  throw error;
});

// `forget` drops the keys once the two devices are done.
export const phoneCrypto = () => {
  const ids = [];
  const keep = id => {
    ids.push(id);
    return id;
  };
  return {
    random: length => fromBase64(tools.randomSync(length)),
    sha256: async bytes => fromBase64(await tools.sha256(toBase64(bytes))),
    keyPair: async () => {
      const {id, publicKey} = await tools.newKeyPair();
      keep(id);
      return {
        publicKey: fromBase64(publicKey),
        agree: async theirs => fromBase64(await tools.agree(id, toBase64(theirs))),
      };
    },
    hkdf: async (input, salt, info, length) =>
      fromBase64(await tools.hkdf(toBase64(input), toBase64(salt), core.internals.fromUtf8(info), length)),
    cipher: async key => {
      const id = keep(await tools.newCipher(toBase64(key)));
      return {
        seal: async (nonce, plain) => fromBase64(await tools.seal(id, toBase64(nonce), toBase64(plain))),
        open: async (nonce, sealed) => fromBase64(await tools.open(id, toBase64(nonce), toBase64(sealed))),
      };
    },
    forget: () => tools.forgetKeys(ids.splice(0)),
  };
};

// React Native adds the session cookie of a signed-in person by itself.
export const openSocket = server => new WebSocket(`${server.replace(/^http/, 'ws')}/sharing`);

export const createPeer = stunUrl => new RTCPeerConnection({iceServers: stunUrl ? [{urls: stunUrl}] : []});

// A chosen file, {uri, name, size}, as share-core.js wants it. It is opened
// only once it is needed.
export const sourceOf = ({uri, name, size}) => {
  let opened = null;
  return {
    name, size, type: '',
    read: async (offset, length) => {
      opened = opened || tools.openFile(uri, name, size);
      return fromBase64(await tools.readFile(await opened, offset, length));
    },
    close: () => {
      opened?.then(id => tools.closeFile(id), () => {});
      opened = null;
    },
  };
};

// Where received files go. `onFolder` hears which folder that is.
export const openSaver = async (total, onFolder) => {
  const id = await tools.openSaver(total);
  return {
    start: async (index, file) => onFolder(await withReason(tools.startSaving(id, file.name))),
    write: bytes => withReason(tools.save(id, toBase64(bytes))),
    end: () => withReason(tools.endSaving(id)),
    finish: () => tools.closeSaver(id),
    abort: () => tools.closeSaver(id),
  };
};

export const stay = (isRunning, title, text, end) => tools.stay(isRunning, title, text, end);
