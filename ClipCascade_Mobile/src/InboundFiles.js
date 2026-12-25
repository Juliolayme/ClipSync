/* Normalize inbound clipboard payloads (legacy JSON files) before hash, size check, notification, and storage. */
const binary = require('./BinaryProtocol');

function normalizeInboundPayload(cb, type, isBinary, onSkipped = null) {
  if (!isBinary && type === 'files') {
    return binary.originalContent(cb, type, false, onSkipped);
  }
  return cb;
}

module.exports = {normalizeInboundPayload};
