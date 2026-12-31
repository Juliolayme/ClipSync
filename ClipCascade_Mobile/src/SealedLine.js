// One connection of the sync service that carries sealed packets, docs/v1/KEYS.md,
// section 5. The name, the numbers and the key are in keys/SealedLine.kt.
import {NativeModules} from 'react-native';
import {concat, fromBase64, toBase64} from './BinaryProtocol';
import {readClipboardStream} from './FileTransfer';
import {yieldClipboardEvents} from './ClipboardPreparation';

const FRONT = 36;
const NAME = 16;
const NONCE = 12;
const TAG = 16;
const CHUNK = 32768;

// Of the list of files in a packet, and of all that stands around the content.
export const SEALED_HEADER = 512 * 1024;
export const SEALED_ROOM = SEALED_HEADER + FRONT + 256 * NAME + NONCE + TAG + 64;

// Why a packet was left out, in the words of the document, or null for another error.
export const droppedWhy = error => /^SEALED_(\w+)$/.exec(error?.code ?? '')?.[1] ?? null;
export const dropped = why => Object.assign(new Error(`A packet was left out (${why})`), {code: `SEALED_${why}`});

export class SealedLine {
  static async open() {
    return new SealedLine(await NativeModules.AccountKey.openLine());
  }

  constructor(name) {
    this.name = name;
    this.turn = Promise.resolve();
    this.left = {};
  }

  close() {
    NativeModules.AccountKey.closeLine(this.name);
  }

  get isFull() {
    return NativeModules.AccountKey.isLineFullSync(this.name);
  }

  // Counts what was left out, without its content. True the first time that a device has another key.
  leaveOut(why) {
    this.left[why] = (this.left[why] ?? 0) + 1;
    console.info(`A packet was left out (${why}, ${this.left[why]} on this connection)`);
    return why === 'otherKey' && this.left[why] === 1;
  }

  // Sealing takes a number. Nothing else may take one before the packet is with the connection.
  inOrder(work) {
    const mine = this.turn.then(work);
    this.turn = mine.catch(() => {});
    return mine;
  }

  // Only inside of inOrder().
  async seal(kind, receivers, content, checkCurrent) {
    checkCurrent();
    const {id, head} = await NativeModules.NativeBridgeModule.beginSealedPacket(this.name, kind, receivers);
    const {tag, content: sealed} = await run(id, content, checkCurrent);
    return concat([fromBase64(head), sealed, fromBase64(tag)]);
  }

  async open(kind, packet, checkCurrent) {
    checkCurrent();
    if (packet.length < FRONT) throw dropped('form');
    const head = packet.subarray(0, Math.min(packet.length, FRONT + 256 * NAME + NONCE));
    const {id, start} = await NativeModules.NativeBridgeModule.beginOpeningPacket(
      this.name, kind, toBase64(head), packet.length, toBase64(packet.subarray(-TAG)));
    return (await run(id, packet.subarray(start, packet.length - TAG), checkCurrent)).content;
  }
}

// Through the cipher in the native code, in pieces and by way of a file.
async function run(id, bytes, checkCurrent) {
  const bridge = NativeModules.NativeBridgeModule;
  try {
    for (let offset = 0; offset < bytes.length; offset += CHUNK) {
      checkCurrent();
      await bridge.appendClipboardCipher(id, toBase64(bytes.subarray(offset, offset + CHUNK)));
      await yieldClipboardEvents();
    }
    checkCurrent();
    const {id: stream, tag} = await bridge.finishClipboardCipher(id);
    const content = await readClipboardStream(stream, bridge, checkCurrent);
    checkCurrent();
    return {tag, content};
  } catch (error) {
    checkCurrent();
    throw error;
  } finally {
    await bridge.abortClipboardCipher(id);
  }
}
