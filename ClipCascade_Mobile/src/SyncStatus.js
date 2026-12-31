// Turns the sync service's internal flags into what the Home screen says.
// The service keeps writing its own technical messages (other code compares
// them); people see a plain sentence and can open the technical text.
// Pure and CommonJS so the plain `node --test` suite can load it.

const withoutMark = message => message.replace(/^(?:✅|❌|⚠️|⌛|🚀|📊)\s*/u, '').trim();

// Order matters: the first match wins.
const DETAILS = [
  [/^✅ Connected - ⏳ Loading files/u, 'loadingFiles'],
  [/^✅ Connected - ⏳ Loading image/u, 'loadingImage'],
  // docs/v1/KEYS.md, section 6: the account has another key, or the server knows nothing of it.
  [/The key of the account has changed/, 'accountChanged'],
  [/The server does not know the key of the account/, 'olderServer'],
  [/Encryption must be enabled|Encryption settings differ|Failed to decrypt|authentication or cipher failed|Invalid encrypted/, 'encryption'],
  [/^⚠️ (?:Outbound clipboard ignored|Clipboard not sent: content exceeds)/u, 'tooLargeToSend'],
  [/^⚠️ (?:Inbound|Incoming) clipboard ignored/u, 'tooLargeToReceive'],
  [/too large for (?:a system clipboard|this phone)/, 'tooLargeForAndroid'],
  [/^❌ (?:P2P )?Inbound Error/u, 'receiveFailed'],
  [/^❌ (?:Share failed|Outbound Error|Clipboard error)/u, 'sendFailed'],
  // The server answers an expired session with its sign-in page, not JSON.
  [/JSON Parse error|Unexpected (?:token|character)|discovery failed \(40[13]\)/, 'signInExpired'],
  [/Sync is still stopping|Another sync run is starting|cleanup failed/, 'busy'],
  [/Another device answers at the address of the server/, 'stranger'],
  [/retrying|WebSocket|STOMP|discovery|Network request failed|Aborted|timed out/i, 'cannotReach'],
  [/^(?:❌|⚠️)/u, 'unknown'],
];

function syncDetail(message) {
  if (!message || /^(?:✅ )?(?:Connected|Disconnected)$/u.test(message)) return null;
  const match = DETAILS.find(([pattern]) => pattern.test(message));
  if (!match) return null;
  return {
    kind: match[1],
    technical: match[1].startsWith('loading') ? '' : withoutMark(message),
  };
}

// running: 'true' | 'false'; connection: 'true' | 'lost' | anything else.
function syncState({running, connection, changing, message}) {
  if (changing) return running === 'true' ? 'stopping' : 'starting';
  if (running !== 'true') return 'stopped';
  if (connection === 'true') return 'connected';
  // It keeps trying, but only the person can change this.
  if (['signInExpired', 'accountChanged'].includes(syncDetail(message)?.kind)) return 'signedOut';
  return connection === 'lost' ? 'reconnecting' : 'connecting';
}

// "📊 Peers: 2 | Sending: 3/10 | ⚠️ …" from the direct-connection mode.
function directStatus(message) {
  if (!message) return null;
  const part = pattern => (pattern.exec(message) || [])[1] || '';
  return {
    peers: Number(part(/Peers: (\d+)/)) || 0,
    loading: part(/\| Loading (files|image)/),
    sending: part(/\| Sending: (\d+\/\d+)/),
    receiving: part(/\| Receiving: (\d+\/\d+)/),
    problem: part(/\| ((?:❌|⚠️).*)$/u),
  };
}

module.exports = {syncState, syncDetail, directStatus};
