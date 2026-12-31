// AndroidAccountKeyModule.kt and keys/*.kt for tests, written once more with
// Node's cryptography from docs/v1/KEYS.md. The real ones pass the vectors in
// AccountKeysTest.kt and SealedLineTest.kt.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const b64u = bytes => Buffer.from(bytes).toString('base64url');
const bytesOf = text => Buffer.from(text, 'base64url');
const hkdf = (material, info) => Buffer.from(crypto.hkdfSync('sha256', material, Buffer.alloc(0), info, 32));
const seal = (key, nonce, aad, plain) => {
  const cipher = crypto.createCipheriv('aes-256-gcm', key, nonce).setAAD(aad);
  return Buffer.concat([nonce, cipher.update(plain), cipher.final(), cipher.getAuthTag()]);
};
const unseal = (key, aad, sealed) => {
  const cipher = crypto.createDecipheriv('aes-256-gcm', key, sealed.subarray(0, 12)).setAAD(aad).setAuthTag(sealed.subarray(-16));
  return Buffer.concat([cipher.update(sealed.subarray(12, -16)), cipher.final()]);
};
const keyIdOf = key => hkdf(key, 'clipcascade v2 key id').subarray(0, 8);
const boxAad = keyId => Buffer.concat([Buffer.from('clipcascade account key v2'), keyId]);
const KINDS = {text: 1, image: 2, files: 3, signal: 16};

let common;
const refused = password => {
  common ??= new Set(fs.readFileSync(path.join(__dirname, '../android/app/src/main/assets/common_passwords.txt'), 'utf8').split('\n'));
  const normal = password.normalize('NFC');
  const length = [...normal].length;
  if (length < 10) return 'short';
  if (length > 200) return 'long';
  return common.has(normal.replace(/[A-Z]/g, letter => letter.toLowerCase())) ? 'common' : null;
};

// One connection, SealedLine.kt.
class Line {
  constructor(key, name = crypto.randomBytes(16)) {
    Object.assign(this, {key: hkdf(key, 'clipcascade v2 sealed'), keyId: keyIdOf(key), own: name, name: b64u(name), sent: 0, accepted: new Map()});
  }

  // {head, finish(plain)}: what stands before the content, and the packet.
  startSealing(kind, receivers, number = ++this.sent, nonce = crypto.randomBytes(12)) {
    const front = Buffer.alloc(36);
    front.set([2, KINDS[kind]]);
    front.set(this.keyId, 2);
    front.set(this.own, 10);
    front.writeBigUInt64BE(BigInt(number), 26);
    front.writeUInt16BE(receivers.length, 34);
    const head = Buffer.concat([front, ...receivers.map(bytesOf)]);
    return {
      head: Buffer.concat([head, nonce]),
      finish: plain => Buffer.concat([head, seal(this.key, nonce, Buffer.concat([Buffer.from('clipcascade sealed v2'), head]), plain)]),
    };
  }

  seal(kind, receivers, plain) {
    return this.startSealing(kind, receivers).finish(plain);
  }

  open(kind, packet) {
    const drop = why => { throw Object.assign(new Error(why), {code: `SEALED_${why}`}); };
    if (packet.length < 36 || packet[0] !== 2) drop('form');
    const count = packet.readUInt16BE(34);
    const number = Number(packet.readBigUInt64BE(26));
    const front = 36 + 16 * count;
    if (!count || count > 256 || !number || number > Number.MAX_SAFE_INTEGER || packet.length < front + 28) drop('form');
    if (packet[1] !== KINDS[kind]) drop('kind');
    if (!packet.subarray(2, 10).equals(this.keyId)) drop('otherKey');
    const sender = b64u(packet.subarray(10, 26));
    if (sender === this.name) drop('own');
    if (!Array.from({length: count}, (_, index) => b64u(packet.subarray(36 + 16 * index, 52 + 16 * index))).includes(this.name)) drop('notForUs');
    if (number <= (this.accepted.get(sender) ?? 0)) drop('old');
    let plain;
    try {
      plain = unseal(this.key, Buffer.concat([Buffer.from('clipcascade sealed v2'), packet.subarray(0, front)]), packet.subarray(front));
    } catch {
      drop('changed');
    }
    this.accepted.set(sender, number);
    return plain;
  }
}

// `saved` has the login of the phone: {accountKey, accountKeyId, …}. `request` answers like the native one.
function accountKey(saved, request) {
  const all = new Map();
  const lines = new Map();
  let last = 0;
  const get = id => {
    if (!all.has(id)) throw new Error('Forgotten');
    return all.get(id);
  };
  const native = {
    all, lines,
    stretch: async (password, salt, rounds) => {
      const typed = Buffer.from(password, 'base64').toString().normalize('NFC');
      const own = salt === null ? crypto.randomBytes(16) : bytesOf(salt);
      const count = salt === null ? 1000000 : rounds;
      const stretched = await new Promise((resolve, reject) =>
        crypto.pbkdf2(typed, own, count, 32, 'sha256', (error, key) => (error ? reject(error) : resolve(key))));
      const id = `work ${++last}`;
      all.set(id, {stretched});
      return JSON.stringify({id, proof: `v2.${b64u(hkdf(stretched, 'clipcascade v2 sign-in'))}`, salt: b64u(own), rounds: count});
    },
    makeKey: async id => {
      const work = get(id);
      work.key = crypto.randomBytes(32);
      const keyId = keyIdOf(work.key);
      return JSON.stringify({
        keyId: b64u(keyId), wrapped: b64u(seal(hkdf(work.stretched, 'clipcascade v2 open'), crypto.randomBytes(12), boxAad(keyId), work.key)),
      });
    },
    openBox: async (id, keyId, wrapped) => {
      const work = get(id);
      delete work.key;
      try {
        const key = unseal(hkdf(work.stretched, 'clipcascade v2 open'), boxAad(bytesOf(keyId)), bytesOf(wrapped));
        if (b64u(keyIdOf(key)) !== keyId) return false;
        work.key = key;
        return true;
      } catch {
        return false;
      }
    },
    scanned: key => {
      const id = `work ${++last}`;
      all.set(id, {key});
      return id;
    },
    keep: async id => {
      const {key} = get(id);
      if (!key) throw new Error('No key');
      Object.assign(saved(), {accountKey: b64u(key), accountKeyId: b64u(keyIdOf(key)), hashed_password: '', password: ''});
      all.delete(id);
    },
    forget: id => { all.delete(id); },
    hasKey: async () => !!saved().accountKey,
    forgetKey: async () => {
      lines.clear();
      saved().accountKey = '';
    },
    check: async password => {
      const typed = Buffer.from(password, 'base64').toString();
      return JSON.stringify({refused: refused(typed), warned: !/^[!-~]([ -~]*[!-~])?$/.test(typed)});
    },
    generate: async () => Array.from(crypto.randomBytes(16), value => 'abcdefghjkmnpqrstuvwxyz23456789'[value % 31]).join(''),
    openLine: async () => {
      const line = new Line(bytesOf(saved().accountKey));
      if (!saved().accountKey) throw new Error('No key');
      lines.set(line.name, line);
      return line.name;
    },
    closeLine: name => { lines.delete(name); },
    isLineFullSync: () => false,
    request,
  };
  return native;
}

// The packets of NativeBridgeModule.kt. `keepStream(bytes)` answers with a number for readClipboardBytes().
function packets(lines, keepStream) {
  const jobs = new Map();
  let last = 0;
  const base64 = bytes => Buffer.from(bytes).toString('base64');
  const add = finish => {
    jobs.set(`packet ${++last}`, {parts: [], finish});
    return `packet ${last}`;
  };
  return {
    beginSealedPacket: async (name, kind, receivers) => {
      const {head, finish} = lines.get(name).startSealing(kind, receivers);
      return {head: base64(head), id: add(plain => {
        const packet = finish(plain);
        return {id: keepStream(packet.subarray(head.length, -16)), tag: base64(packet.subarray(-16))};
      })};
    },
    beginOpeningPacket: async (name, kind, head, length, tag) => {
      const start = 48 + 16 * Buffer.from(head, 'base64').readUInt16BE(34);
      const opened = content => {
        const front = Buffer.from(head, 'base64').subarray(0, start);
        return {id: keepStream(lines.get(name).open(kind, Buffer.concat([front, content, Buffer.from(tag, 'base64')])))};
      };
      return {start, id: add(opened)};
    },
    appendClipboardCipher: async (id, part) => { jobs.get(id).parts.push(Buffer.from(part, 'base64')); },
    finishClipboardCipher: async id => {
      const {parts, finish} = jobs.get(id);
      jobs.delete(id);
      return finish(Buffer.concat(parts));
    },
    abortClipboardCipher: async id => { jobs.delete(id); },
  };
}

module.exports = {Line, accountKey, b64u, keyIdOf, packets};
