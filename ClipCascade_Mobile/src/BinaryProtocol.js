/* CCB1 codec. Keep the browser copy byte-for-byte identical (tested). */
(function(root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(require('buffer').Buffer);
  else root.ClipCascadeBinary = factory(null);
})(typeof globalThis !== 'undefined' ? globalThis : this, function(NodeBuffer) {
  'use strict';
  const FORMAT = 'ccb1';
  const CONTENT_TYPE = 'application/octet-stream';
  const MOST_HEADER = 65536; // The list of files in a sealed packet can be longer, so callers may give another limit.
  const bytes = value => value instanceof Uint8Array ? value :
    ArrayBuffer.isView(value) ? new Uint8Array(value.buffer, value.byteOffset, value.byteLength) : new Uint8Array(value);
  const utf8 = value => new TextEncoder().encode(value);
  const text = value => new TextDecoder('utf-8', {fatal: true, ignoreBOM: true}).decode(value);
  function concat(parts) {
    const result = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
    let offset = 0;
    for (const part of parts) { result.set(part, offset); offset += part.length; }
    return result;
  }
  function fromBase64(value) {
    if (typeof value !== 'string') throw new Error('Invalid Base64');
    // Android's existing file reader uses Base64.DEFAULT (76 columns plus LF).
    value = value.replace(/\s+/g, '');
    if (value.length % 4 !== 0 || /[^A-Za-z0-9+/=]/.test(value)) throw new Error('Invalid Base64');
    const padding = value.indexOf('=');
    if (padding >= 0 && (padding < value.length - 2 || !/^={1,2}$/.test(value.slice(padding)))) throw new Error('Invalid Base64');
    return NodeBuffer ? new Uint8Array(NodeBuffer.from(value, 'base64')) : Uint8Array.from(atob(value), c => c.charCodeAt(0));
  }
  function toBase64(value) {
    if (NodeBuffer) return NodeBuffer.from(value).toString('base64');
    let result = '';
    for (let i = 0; i < value.length; i += 8192) result += String.fromCharCode(...value.subarray(i, i + 8192));
    return btoa(result);
  }
  function pack(header, payload, mostHeader = MOST_HEADER) {
    const encoded = utf8(JSON.stringify(header));
    if (encoded.length > mostHeader) throw new Error('Binary header too large');
    const prefix = new Uint8Array(8);
    prefix.set([67, 67, 66, 49]);
    new DataView(prefix.buffer).setUint32(4, encoded.length);
    return concat([prefix, encoded, bytes(payload)]);
  }
  const MAX_JSON_DEPTH = 64;
  const WINDOWS_RESERVED = /^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9\u00b9\u00b2\u00b3]|LPT[1-9\u00b9\u00b2\u00b3])$/i;
  const INVALID_WINDOWS_CHARS = /[<>:"/\\|?*\x00-\x1f\x7f]/;
  const BIDI_OVERRIDE_CHARS = /[\u200e\u200f\u202a-\u202e\u2066-\u2069]/;
  function hasUnpairedSurrogate(str) {
    for (let i = 0; i < str.length; i++) {
      const code = str.charCodeAt(i);
      if (code >= 0xd800 && code <= 0xdbff) {
        if (i + 1 >= str.length) return true;
        const next = str.charCodeAt(i + 1);
        if (next < 0xdc00 || next > 0xdfff) return true;
        i++;
      } else if (code >= 0xdc00 && code <= 0xdfff) {
        return true;
      }
    }
    return false;
  }
  function validateJsonDepth(rawText, maxDepth = MAX_JSON_DEPTH) {
    let depth = 0, inString = false, escaped = false;
    for (let i = 0; i < rawText.length; i++) {
      const ch = rawText[i];
      if (inString) {
        if (escaped) escaped = false;
        else if (ch === '\\') escaped = true;
        else if (ch === '"') inString = false;
      } else if (ch === '"') {
        inString = true;
      } else if (ch === '{' || ch === '[') {
        if (++depth > maxDepth) throw new Error('JSON nesting depth exceeds limit');
      } else if (ch === '}' || ch === ']') {
        depth--;
      }
    }
  }
  function rejectSurrogatesInObj(obj) {
    const stack = [obj];
    while (stack.length) {
      const cur = stack.pop();
      if (typeof cur === 'string') {
        if (hasUnpairedSurrogate(cur)) throw new Error('Invalid Unicode surrogate');
      } else if (Array.isArray(cur)) {
        for (const item of cur) stack.push(item);
      } else if (cur && typeof cur === 'object') {
        for (const [k, v] of Object.entries(cur)) { stack.push(k); stack.push(v); }
      }
    }
  }
  function safeJsonParse(rawText) {
    validateJsonDepth(rawText);
    if (hasUnpairedSurrogate(rawText)) throw new Error('Invalid Unicode surrogate');
    const parsed = JSON.parse(rawText);
    rejectSurrogatesInObj(parsed);
    return parsed;
  }
  function parseSafeIntegral(value) {
    if (typeof value !== 'number' || !Number.isFinite(value) || !Number.isSafeInteger(value) || value < 0) return null;
    return value;
  }
  function isDangerousFilename(name, allowColon = false) {
    if (typeof name !== 'string' || !name || name === '.' || name === '..') return true;
    if (hasUnpairedSurrogate(name)) return true;
    const forbidden = allowColon ? /[\/\\\x00-\x1f\x7f]/ : /[\/\\:\x00-\x1f\x7f]/;
    if (forbidden.test(name) || BIDI_OVERRIDE_CHARS.test(name)) return true;
    return false;
  }
  function isSafeFilename(name) {
    if (isDangerousFilename(name)) return false;
    if (utf8(name).length > 255) return false;
    if (INVALID_WINDOWS_CHARS.test(name) || /[ .]$/.test(name)) return false;
    const dot = name.indexOf('.');
    const stem = (dot >= 0 ? name.slice(0, dot) : name).replace(/ +$/, '');
    return Boolean(stem) && !WINDOWS_RESERVED.test(stem);
  }
  function truncateUtf8Filename(name, maxBytes = 255) {
    if (utf8(name).length <= maxBytes) return name;
    const dot = name.lastIndexOf('.');
    if (dot > 0 && dot < name.length - 1) {
      const stem = name.slice(0, dot);
      const ext = name.slice(dot);
      const extBytes = utf8(ext).length;
      if (extBytes < maxBytes) {
        const budget = maxBytes - extBytes;
        let out = '', used = 0;
        for (const ch of stem) {
          const b = utf8(ch).length;
          if (used + b > budget) break;
          out += ch; used += b;
        }
        const res = (out.replace(/[ .]+$/, '') || 'file') + ext;
        if (utf8(res).length <= maxBytes) return res;
      }
    }
    let out = '', used = 0;
    for (const ch of name) {
      const b = utf8(ch).length;
      if (used + b > maxBytes) break;
      out += ch; used += b;
    }
    return out.replace(/[ .]+$/, '') || 'file';
  }
  function sanitizeOsFilename(name, usedNames = null, forSend = false) {
    if (isDangerousFilename(name, forSend)) throw new Error('Invalid file entry');
    let candidate = forSend ? name.replace(/:/g, '_') : name;
    if (!isSafeFilename(candidate)) {
      let cleaned = candidate.replace(/[<>:"/\\|?*]/g, '_').replace(/[ .]+$/, '');
      if (!cleaned || cleaned === '.' || cleaned === '..') cleaned = 'file';
      const dot = cleaned.indexOf('.');
      const stem = dot >= 0 ? cleaned.slice(0, dot) : cleaned;
      const rest = dot >= 0 ? cleaned.slice(dot) : '';
      const trimmedStem = stem.replace(/ +$/, '');
      if (!trimmedStem || WINDOWS_RESERVED.test(trimmedStem)) {
        cleaned = '_' + (trimmedStem || 'file') + rest;
      }
      candidate = truncateUtf8Filename(cleaned, 255);
      if (!isSafeFilename(candidate)) throw new Error('Invalid file entry');
    }
    if (usedNames) {
      const base = candidate;
      const dot = base.lastIndexOf('.');
      const stem = dot > 0 && dot < base.length - 1 ? base.slice(0, dot) : base;
      const ext = dot > 0 && dot < base.length - 1 ? base.slice(dot) : '';
      let idx = 1;
      while (usedNames.has(candidate.toLowerCase())) {
        const suffix = ` (${idx++})`;
        const budget = Math.max(1, 255 - utf8(suffix + ext).length);
        candidate = truncateUtf8Filename(stem, budget) + suffix + ext;
      }
      usedNames.add(candidate.toLowerCase());
    }
    return candidate;
  }
  function unpack(value, mostHeader = MOST_HEADER) {
    const data = bytes(value);
    if (data.length < 8 || data[0] !== 67 || data[1] !== 67 || data[2] !== 66 || data[3] !== 49) throw new Error('Invalid binary frame');
    const length = new DataView(data.buffer, data.byteOffset, data.byteLength).getUint32(4);
    if (length > mostHeader || length > data.length - 8) throw new Error('Invalid binary header length');
    const header = safeJsonParse(text(data.subarray(8, 8 + length)));
    if (!header || typeof header !== 'object' || Array.isArray(header)) throw new Error('Invalid binary header');
    return [header, data.subarray(8 + length)];
  }
  function originalContent(payload, kind, forSend = false, onSkipped = null) {
    if (kind === 'text') {
      if (typeof payload !== 'string' || hasUnpairedSurrogate(payload)) throw new Error('Invalid text payload');
      return payload;
    }
    if (kind === 'image') return typeof payload === 'string' ? fromBase64(payload) : bytes(payload);
    if (kind !== 'files') throw new Error('Unsupported content type');
    const rawMap = typeof payload === 'string' ? safeJsonParse(payload) : payload;
    if (!rawMap || typeof rawMap !== 'object' || Array.isArray(rawMap)) throw new Error('Invalid legacy files payload');
    const validated = Object.create(null);
    const used = new Set();
    let skipped = 0;
    for (const [name, value] of Object.entries(rawMap)) {
      if (isDangerousFilename(name, forSend)) {
        skipped++;
        continue;
      }
      const safeName = sanitizeOsFilename(name, used, forSend);
      validated[safeName] = typeof value === 'string' ? fromBase64(value) : bytes(value);
    }
    if (skipped > 0) {
      if (typeof console !== 'undefined' && console.warn) {
        console.warn(`Skipped ${skipped} unsafe ${skipped === 1 ? 'file' : 'files'} during ${forSend ? 'send' : 'receive'}`);
      }
      if (typeof onSkipped === 'function') onSkipped(skipped);
    }
    if (Object.keys(validated).length === 0) throw new Error('Invalid file entry');
    return validated;
  }
  function legacyContent(payload, kind) {
    if (kind === 'text' || typeof payload === 'string') return payload;
    if (kind === 'image') return toBase64(payload);
    return JSON.stringify(Object.fromEntries(Object.entries(payload).map(([name, value]) => [name, toBase64(value)])));
  }
  function contentParts(payload, kind, onSkipped = null) {
    payload = originalContent(payload, kind, true, onSkipped);
    if (kind === 'text') return [{type: kind, files: null}, [utf8(payload)]];
    if (kind === 'image') return [{type: kind, files: null}, [payload]];
    return [{type: kind, files: Object.entries(payload).map(([name, value]) => [name, value.length])}, Object.values(payload)];
  }
  async function encodeContent(payload, kind, encrypt = null, onRawSize = () => {}, checkCurrent = () => {}, onSkipped = null, mostHeader = MOST_HEADER) {
    const [header, parts] = contentParts(payload, kind, onSkipped);
    const prefix = pack(header, new Uint8Array(0), mostHeader);
    const raw = new Uint8Array(prefix.length + parts.reduce((sum, part) => sum + part.length, 0));
    raw.set(prefix);
    let position = prefix.length;
    for (const part of parts) {
      for (let offset = 0; offset < part.length; offset += 1024 * 1024) {
        checkCurrent();
        const block = part.subarray(offset, offset + 1024 * 1024);
        raw.set(block, position);
        position += block.length;
        if (raw.length > 1024 * 1024) await new Promise(resolve => setTimeout(resolve, 0));
      }
    }
    checkCurrent();
    onRawSize(raw.length);
    return encrypt ? bytes(await encrypt(raw)) : raw;
  }
  async function decodeContent(raw, kind, decrypt = null, limit = null, original = false, onSkipped = null, mostHeader = MOST_HEADER) {
    if (Number.isSafeInteger(limit) && limit >= 0 && raw.length > limit + mostHeader + 64) throw new Error('Binary content exceeds receive limit');
    if (decrypt) raw = await decrypt(bytes(raw));
    const [header, content] = unpack(raw, mostHeader);
    if (header.type !== kind) throw new Error('Content type mismatch');
    if (Number.isSafeInteger(limit) && limit >= 0 && content.length > limit) throw new Error('Binary content exceeds receive limit');
    if (kind === 'text') {
      const decoded = text(content);
      if (hasUnpairedSurrogate(decoded)) throw new Error('Invalid Unicode surrogate');
      return decoded;
    }
    if (kind === 'image') return original ? content : toBase64(content);
    if (kind !== 'files' || !Array.isArray(header.files)) throw new Error('Invalid binary content');
    const result = Object.create(null);
    const used = new Set();
    let offset = 0;
    let skipped = 0;
    for (const entry of header.files) {
      if (!Array.isArray(entry) || entry.length !== 2) throw new Error('Invalid file entry');
      const [name, rawLen] = entry;
      const length = parseSafeIntegral(rawLen);
      if (length === null || length > content.length - offset) throw new Error('Invalid file entry');
      const slice = content.subarray(offset, offset + length);
      offset += length;
      if (isDangerousFilename(name)) {
        skipped++;
        continue;
      }
      const safeName = sanitizeOsFilename(name, used);
      result[safeName] = original ? slice : toBase64(slice);
    }
    if (offset !== content.length) throw new Error('Trailing binary content');
    if (skipped > 0) {
      if (typeof console !== 'undefined' && console.warn) {
        console.warn(`Skipped ${skipped} unsafe ${skipped === 1 ? 'file' : 'files'} during receive`);
      }
      if (typeof onSkipped === 'function') onSkipped(skipped);
    }
    if (Object.keys(result).length === 0) throw new Error('Invalid file entry');
    return original ? result : JSON.stringify(result);
  }
  const encodeFrame = (payload, kind, metadata, encrypted = false) => pack({type: kind, metadata, encrypted}, payload);
  function decodeFrame(data) {
    const [header, payload] = unpack(data);
    if (!['text', 'image', 'files'].includes(header.type) || typeof header.encrypted !== 'boolean') throw new Error('Invalid binary envelope');
    const meta = header.metadata;
    if (!meta || typeof meta !== 'object' || Array.isArray(meta)) throw new Error('Invalid binary metadata');
    const size = parseSafeIntegral(meta.contentSizeBytes);
    if (size === null) throw new Error('Invalid binary content size');
    if (Object.prototype.hasOwnProperty.call(meta, 'isFragmented') && typeof meta.isFragmented !== 'boolean') throw new Error('Invalid isFragmented flag');
    if (Object.prototype.hasOwnProperty.call(meta, 'totalFragments') || meta.isFragmented === true) {
      const total = parseSafeIntegral(meta.totalFragments);
      const index = parseSafeIntegral(meta.index);
      if (total === null || index === null
          || total < 1 || total > 65536 || index < 0 || index >= total
          || meta.isFragmented !== (total > 1) || typeof meta.id !== 'string' || !meta.id
          || payload.length > 15360) throw new Error('Invalid binary fragments');
    }
    return {...header, payload, _cc_binary: true};
  }
  function fragments(data, size = 15360) {
    const result = [];
    for (let i = 0; i < data.length; i += size) result.push(data.subarray(i, i + size));
    return result.length ? result : [new Uint8Array(0)];
  }
  // What a device calls itself in sealed packets: 16 bytes in base64url.
  const isSession = value => typeof value === 'string' && /^[A-Za-z0-9_-]{21}[AQgw]$/.test(value);
  function recipients(plan) {
    if (plan?.format !== FORMAT || !Array.isArray(plan.recipients) || plan.recipients.length > 256) return null;
    if (!plan.recipients.every(peer => typeof peer.id === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(peer.id) && typeof peer.binary === 'boolean')) return null;
    if (new Set(plan.recipients.map(peer => peer.id)).size !== plan.recipients.length) return null;
    return {binary: plan.recipients.filter(p => p.binary).map(p => p.id), legacy: plan.recipients.filter(p => !p.binary).map(p => p.id),
      named: plan.recipients.filter(p => p.binary && isSession(p.session)).map(p => ({id: p.id, session: p.session}))};
  }
  return {FORMAT, CONTENT_TYPE, bytes, concat, fromBase64, toBase64, pack, unpack, encodeContent, decodeContent, encodeFrame, decodeFrame, fragments, recipients, originalContent, legacyContent, contentParts, isSession, isDangerousFilename, isSafeFilename, sanitizeOsFilename};
});
