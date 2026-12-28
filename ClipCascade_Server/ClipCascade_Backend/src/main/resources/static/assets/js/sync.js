/*
 * Keeps this page connected to the user's other devices and sends text to them.
 * Knows nothing about the page itself: it reports state and messages through callbacks.
 *
 * Server modes: "P2S" sends through the server (STOMP), "P2P" connects devices directly (WebRTC).
 */
(function () {
"use strict";
const { getJson } = window.ClipCascadeApi;

/*
 * phase:   connecting | connected | reconnecting | stopped
 * others:  devices connected to this account besides this page, or null when unknown
 */
const state = { phase: "stopped", mode: "P2S", url: "", maxSizeMiB: null, others: null, retrySeconds: 0 };
let onState = () => {};
let onMessage = () => {};
let onSessionEnded = () => {};

function update(changes) {
  Object.assign(state, changes);
  onState({ ...state });
}

let stompClient = null;
let clipboardSendGeneration = 0;

let p2pSignalingWebSocket = null;
let myPeerId = null;
let peerConnections = {}; // key = peerId, value = RTCPeerConnection
let dataChannels = {}; // key = peerId, value = RTCDataChannel
const peerReceiveLimits = new Map();
// The web client monitors raw messages and has no local receive limit.
const P2P_MONITOR_CAPABILITIES = JSON.stringify({
  _cc_keepalive: true,
  capabilities: { version: 1, transferFormats: ["ccb1"], receiveLimitBytes: null },
});
let heartbeatIntervalId = null; // for 20s keep-alive on P2P
let stunConfig = { iceServers: [] }; // will be loaded from /stun-url
const P2P_CONNECTION_TIMEOUT_MS = 90000;
let roomPeers = new Set();
let pendingPeerList = null;
const peerConnectionDeadlines = new Map();
const peerRetryTimers = new Map();
const peerRetryAttempts = new Map();
const peerOperations = new Map();
const pendingPeerIce = new WeakMap();

let monitoringRequested = false;
let monitoringGeneration = 0;
let reconnectTimer = null;
let connectionTimer = null;
let reconnectAttempts = 0;

/* ---- Connecting and reconnecting ---- */
function start() {
  if (monitoringRequested) return;
  monitoringRequested = true;
  reconnectAttempts = 0;
  const generation = ++monitoringGeneration;
  update({ phase: "connecting", others: null });
  connectMonitoring(generation);
}

function stop() {
  monitoringRequested = false;
  ++monitoringGeneration;
  clearTimeout(reconnectTimer);
  clearTimeout(connectionTimer);
  reconnectTimer = connectionTimer = null;
  disconnectStomp();
  disconnectP2P();
  update({ phase: "stopped", others: null });
}

async function connectMonitoring(generation) {
  const current = () => monitoringRequested && generation === monitoringGeneration;
  try {
    // A failed WebSocket handshake does not expose HTTP authentication status.
    // Probe the session before each attempt so expired logins stop retrying.
    const user = await getJson("/whoami");
    if (!current()) return;
    if (!user || typeof user.username !== "string") {
      endSession();
      return;
    }
    if (!(await refreshSettings(generation))) return;
    if (state.mode === "P2S") connectStomp(generation);
    else await connectP2P(generation);
  } catch (error) {
    if (!current()) return;
    // A sign-in page answered with HTTP 200 fails to parse as JSON.
    if (error.sessionEnded || error.status === 403 || error instanceof SyntaxError) endSession();
    else scheduleMonitoringReconnect(generation);
  }
}

/** Reads the server's mode and limits, then drops old connections before the new one starts. */
async function refreshSettings(generation) {
  const current = () => monitoringRequested && generation === monitoringGeneration;
  let mode;
  try {
    mode = (await getJson("/server-mode"))?.mode;
  } catch (error) {
    // Older servers may not expose discovery. Keep the page's existing mode
    // only for a missing endpoint, not for outages or expired sessions.
    if (error.status !== 404) throw error;
    mode = state.mode;
  }
  if (!current()) return false;
  if (mode !== "P2P" && mode !== "P2S") throw new Error("Unsupported server mode");

  let maxSizeMiB = null;
  let iceServers = [];
  if (mode === "P2P") {
    const data = await getJson("/stun-url");
    if (!data || typeof data.url !== "string") throw new Error("Invalid server STUN URL");
    if (data.url) iceServers = [{ urls: data.url }];
  } else {
    maxSizeMiB = (await getJson("/max-message-size"))?.maxmessagesize;
    if (!Number.isFinite(maxSizeMiB) || maxSizeMiB < 0) throw new Error("Invalid server message size limit");
  }
  if (!current()) return false;

  disconnectStomp();
  disconnectP2P();
  clearTimeout(connectionTimer);
  connectionTimer = null;
  stunConfig = { iceServers };
  const url = mode !== state.mode || !state.url ? defaultUrl(mode) : state.url;
  update({ mode, maxSizeMiB, url });
  return true;
}

function defaultUrl(mode) {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/${mode === "P2S" ? "clipsocket" : "p2psignaling"}`;
}

function scheduleMonitoringReconnect(generation) {
  if (!monitoringRequested || generation !== monitoringGeneration || reconnectTimer !== null) return;
  const retrySeconds = Math.min(2 ** Math.min(reconnectAttempts++, 5), 30);
  update({ phase: "reconnecting", others: null, retrySeconds });
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectMonitoring(generation);
  }, retrySeconds * 1000);
}

function endSession() {
  stop();
  onSessionEnded();
}

async function sendText(text) {
  if (state.phase !== "connected") throw new Error("Not connected");
  const result = await (state.mode === "P2S" ? sendTextToServerStomp(text) : sendTextToPeers(text));
  return result || { skipped: 0 };
}

function reportMessage(message) {
  // Peer keep-alives are connection traffic, not clipboard entries.
  if (message && message._cc_keepalive === true) return;
  onMessage(message || {});
}

/* ---- Through the server (P2S, STOMP) ---- */
function connectStomp(generation) {
  const client = new StompJs.Client({
    brokerURL: state.url,
    connectHeaders: {
      "x-clipcascade-recipient-updates": "1",
      "x-clipcascade-binary": "ccb1",
      "x-clipcascade-receive-limit": "unlimited",
      "x-clipcascade-no-self-echo": "true", // Sent text is already logged locally.
    },
    heartbeatIncoming: 20000,
    heartbeatOutgoing: 0,
    connectionTimeout: 15000,
    reconnectDelay: 0, // Both modes use the authenticated retry loop above.
  });
  client._ccRecipients = new ClipCascadeRelay.RelayRecipients();
  stompClient = client;
  const current = () => monitoringRequested && generation === monitoringGeneration && stompClient === client;
  client.onConnect = () => {
    if (!current()) return;
    reconnectAttempts = 0;
    update({ phase: "connected", others: null });
    client.subscribe("/user/queue/cliptext", (res) => {
      if (!current()) return;
      const binary = res.headers["content-type"]?.split(";")[0] === ClipCascadeBinary.CONTENT_TYPE;
      if (binary) {
        displayBinaryMessage(ClipCascadeBinary.decodeFrame(res.binaryBody)).catch(error => console.warn("Invalid binary clipboard", error));
      } else {
        const message = JSON.parse(res.body);
        if (client._ccRecipients.accept(message)) {
          // The list holds every connection of this account, including this page.
          const plan = client._ccRecipients.state?.plan;
          update({ others: plan ? Math.max(0, plan.binary.length + plan.legacy.length - 1) : null });
        } else {
          reportMessage(message);
        }
      }
    });
  };
  client.onWebSocketClose = () => {
    if (!current()) return;
    client._ccRecipients.reset();
    stompClient = null;
    closeStomp(client);
    scheduleMonitoringReconnect(generation);
  };
  client.onWebSocketError = (error) => {
    // onWebSocketClose follows and starts the retry.
    console.warn("WebSocket error:", error);
  };
  client.onStompError = () => {
    if (!current()) return;
    stompClient = null;
    closeStomp(client);
    scheduleMonitoringReconnect(generation);
  };
  client.activate();
}

/** Says goodbye to the server, unless the server is already closing the connection. */
function closeStomp(client) {
  client.deactivate({ force: client.webSocket?.readyState === WebSocket.CLOSING });
}

function disconnectStomp() {
  clipboardSendGeneration++;
  const client = stompClient;
  stompClient = null;
  if (client) { client._ccRecipients.reset(); closeStomp(client); }
}

async function binaryRelayRecipients(client) {
  const cached = client._ccRecipients.get();
  if (cached) return cached;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  try {
    const response = await fetch('/clipbinary/recipients', {credentials: 'same-origin', cache: 'no-store', signal: controller.signal});
    const fallback = response.ok ? ClipCascadeBinary.recipients(await response.json()) : null;
    return client._ccRecipients.get() || fallback;
  } catch (_) { return null; }
  finally { clearTimeout(timer); }
}

async function sendTextToServerStomp(textVal) {
  const generation = ++clipboardSendGeneration;
  const client = stompClient;
  if (!client?.connected) throw new Error("Not connected");
  const message = textClipboardMessage(textVal);
  const plan = await binaryRelayRecipients(client);
  if (generation !== clipboardSendGeneration || client !== stompClient || !client.connected) return;
  if (plan?.binary.length) {
    const raw = await ClipCascadeBinary.encodeContent(textVal, 'text');
    if (generation !== clipboardSendGeneration || client !== stompClient || !client.connected) return;
    client.publish({destination: '/app/clipbinary',
      headers: {'content-type': ClipCascadeBinary.CONTENT_TYPE, 'x-clipcascade-recipients': plan.binary.join(',')},
      binaryBody: ClipCascadeBinary.encodeFrame(raw, 'text', message.metadata)});
  }
  if (!plan || plan.legacy.length) client.publish({
    destination: "/app/cliptext",
    headers: plan ? {'x-clipcascade-recipients': plan.legacy.join(',')} : {},
    body: JSON.stringify(message),
  });
}

async function displayBinaryMessage(message) {
  let payload;
  if (message.metadata?.isFragmented === true) {
    // Log each wire fragment immediately; monitoring does not reassemble transfers.
    payload = JSON.stringify({format: 'ccb1', encrypted: message.encrypted,
      encoding: 'base64', data: ClipCascadeBinary.toBase64(message.payload)});
  } else if (message.encrypted) {
    const raw = message.payload;
    const n = raw[0];
    if (!Number.isInteger(n) || n < 8 || n > 32 || raw.length < 1 + n + 16) throw new Error('Invalid encrypted binary payload');
    // The web monitor has no encryption key. Preserve its encrypted-envelope view.
    payload = JSON.stringify({format: 'ccb1', nonce: ClipCascadeBinary.toBase64(raw.subarray(1, 1 + n)),
      tag: ClipCascadeBinary.toBase64(raw.subarray(1 + n, 1 + n + 16)),
      ciphertext: ClipCascadeBinary.toBase64(raw.subarray(1 + n + 16))});
  } else payload = await ClipCascadeBinary.decodeContent(message.payload, message.type);
  reportMessage({payload, type: message.type, metadata: message.metadata});
}

/* ---- Directly between devices (P2P, WebRTC) ---- */
async function connectP2P(generation) {
  const signalingUrl = state.url;
  if (!monitoringRequested || generation !== monitoringGeneration) return;
  const socket = new WebSocket(signalingUrl);
  p2pSignalingWebSocket = socket;
  const current = () => monitoringRequested && generation === monitoringGeneration && p2pSignalingWebSocket === socket;
  connectionTimer = setTimeout(() => {
    if (current()) socket.close();
  }, 15000);
  socket.onopen = () => {
    if (!current()) return;
    clearTimeout(connectionTimer);
    connectionTimer = null;
    reconnectAttempts = 0;
    update({ phase: "connected", others: 0 });
  };
  socket.onmessage = (evt) => {
    if (current()) handleSignalingMessage(JSON.parse(evt.data));
  };
  socket.onclose = () => {
    if (!current()) return;
    clearTimeout(connectionTimer);
    connectionTimer = null;
    p2pSignalingWebSocket = null;
    closePeerConnections();
    scheduleMonitoringReconnect(generation);
  };
  socket.onerror = () => {
    if (current()) socket.close();
  };
}

function closePeerConnections() {
  if (heartbeatIntervalId) clearInterval(heartbeatIntervalId);
  heartbeatIntervalId = null;
  peerReceiveLimits.clear();
  roomPeers.clear();
  pendingPeerList = null;
  for (const peerId in peerConnections) disposePeerConnection(peerId);
  peerOperations.clear();
  peerRetryAttempts.clear();
  peerConnections = {};
  dataChannels = {};
  myPeerId = null;
}

function disconnectP2P() {
  clipboardSendGeneration++;
  const socket = p2pSignalingWebSocket;
  p2pSignalingWebSocket = null;
  if (socket) socket.close();
  if (heartbeatIntervalId) clearInterval(heartbeatIntervalId);
  heartbeatIntervalId = null;
  closePeerConnections();
}

function handleSignalingMessage(msg) {
  const type = msg.type || "";
  switch (type) {
    case "ASSIGNED_ID":
      if (myPeerId && myPeerId !== msg.peerId) closePeerConnections();
      myPeerId = msg.peerId;
      if (pendingPeerList !== null) handlePeerListUpdate(pendingPeerList);
      break;
    case "PEER_LIST":
      handlePeerListUpdate(msg.peers || []);
      break;
    case "OFFER":
      handleOffer(msg);
      break;
    case "ANSWER":
      handleAnswer(msg);
      break;
    case "ICE_CANDIDATE":
      handleIceCandidateMsg(msg);
      break;
    default:
      break;
  }
}

// Tie-break logic: Only create an offer if myPeerId < peerId
function handlePeerListUpdate(peers) {
  roomPeers = new Set(peers);
  if (!myPeerId) {
    pendingPeerList = peers;
    return;
  }
  pendingPeerList = null;
  update({ others: peers.filter((peerId) => peerId !== myPeerId).length });
  peers.forEach((peerId) => {
    if (peerId === myPeerId) return; // Ignore self
    if (!peerConnections[peerId]) {
      const initiator = myPeerId < peerId;
      createPeerConnection(peerId, initiator);
    }
  });

  // If any leftover peers are gone from the list, close them
  for (const pid in peerConnections) {
    if (!peers.includes(pid)) {
      disposePeerConnection(pid);
      peerRetryAttempts.delete(pid);
      peerOperations.delete(pid);
    }
  }
}

function cancelPeerConnectionDeadline(peerId) {
  clearTimeout(peerConnectionDeadlines.get(peerId));
  peerConnectionDeadlines.delete(peerId);
}

function disposePeerConnection(peerId) {
  peerReceiveLimits.delete(peerId);
  cancelPeerConnectionDeadline(peerId);
  clearTimeout(peerRetryTimers.get(peerId));
  peerRetryTimers.delete(peerId);
  const pc = peerConnections[peerId];
  const channel = dataChannels[peerId];
  delete peerConnections[peerId];
  delete dataChannels[peerId];
  if (channel) {
    channel.onopen = channel.onclose = channel.onmessage = null;
    channel.close();
  }
  if (pc) {
    pc.onicecandidate = pc.ondatachannel = pc.onconnectionstatechange = null;
    pc.close();
  }
}

function recoverPeerTransport(peerId, pc) {
  const current = () => monitoringRequested && myPeerId && roomPeers.has(peerId) &&
    peerConnections[peerId] === pc;
  if (!current() || dataChannels[peerId]?.readyState === "open" || peerRetryTimers.has(peerId)) return;
  const attempt = peerRetryAttempts.get(peerId) || 0;
  const delay = Math.min(2 ** Math.min(attempt, 5), 30) * 1000;
  console.warn("P2P: scheduling peer recovery", peerId, pc.connectionState, delay);
  peerRetryTimers.set(peerId, setTimeout(() => {
    if (!current()) return;
    peerRetryTimers.delete(peerId);
    if (dataChannels[peerId]?.readyState === "open") return;
    peerRetryAttempts.set(peerId, Math.min(attempt + 1, 5));
    disposePeerConnection(peerId);
    createPeerConnection(peerId, myPeerId < peerId);
  }, delay));
}

function runPeerOperation(peerId, operation) {
  const next = (peerOperations.get(peerId) || Promise.resolve())
    .then(operation).catch(error => console.warn("P2P operation failed", peerId, error));
  peerOperations.set(peerId, next);
  return next;
}

async function flushPendingPeerIce(pc) {
  const candidates = pendingPeerIce.get(pc) || [];
  pendingPeerIce.delete(pc);
  for (const candidate of candidates) await pc.addIceCandidate(candidate);
}

function createPeerConnection(peerId, initiator) {
  const pc = new RTCPeerConnection(stunConfig);
  peerConnections[peerId] = pc;

  pc.onicecandidate = (event) => {
    if (peerConnections[peerId] === pc && event.candidate) {
      sendSignalingMessage({
        type: "ICE_CANDIDATE",
        fromPeerId: myPeerId,
        toPeerId: peerId,
        candidate: event.candidate,
      });
    }
  };

  pc.ondatachannel = (event) => {
    const channel = event.channel;
    if (peerConnections[peerId] !== pc) {
      channel.close();
      return;
    }
    setupDataChannel(peerId, channel);
  };

  pc.onconnectionstatechange = () => {
    if (pc.connectionState === "failed" || pc.connectionState === "closed") {
      recoverPeerTransport(peerId, pc);
    }
  };
  cancelPeerConnectionDeadline(peerId);
  peerConnectionDeadlines.set(peerId, setTimeout(() => {
    if (peerConnections[peerId] !== pc) return;
    peerConnectionDeadlines.delete(peerId);
    if (dataChannels[peerId]?.readyState === "open") return;
    console.warn("P2P: data channel did not open within 90s", peerId,
      pc.connectionState, pc.iceConnectionState, pc.signalingState);
    recoverPeerTransport(peerId, pc);
  }, P2P_CONNECTION_TIMEOUT_MS));

  // If we are the initiator, create data channel + send offer
  if (initiator) {
    const channel = pc.createDataChannel("cliptext");
    setupDataChannel(peerId, channel);

    pc.createOffer()
      .then((offer) => {
        if (peerConnections[peerId] === pc) return pc.setLocalDescription(offer);
      })
      .then(() => {
        if (peerConnections[peerId] !== pc) return;
        sendSignalingMessage({
          type: "OFFER",
          fromPeerId: myPeerId,
          toPeerId: peerId,
          offer: pc.localDescription,
        });
      })
      .catch((err) => {
        console.warn("Failed to create/send offer:", err);
      });
  }
}

function setupDataChannel(peerId, channel) {
  if (dataChannels[peerId] !== channel) peerReceiveLimits.delete(peerId);
  dataChannels[peerId] = channel;
  channel.binaryType = "arraybuffer";
  channel.onopen = () => {
    if (dataChannels[peerId] !== channel) return;
    cancelPeerConnectionDeadline(peerId);
    clearTimeout(peerRetryTimers.get(peerId));
    peerRetryTimers.delete(peerId);
    peerRetryAttempts.delete(peerId);
    try {
      channel.send(P2P_MONITOR_CAPABILITIES);
    } catch (error) {
      console.warn("Could not send monitor capabilities:", error);
    }
    if (heartbeatIntervalId === null) {
      heartbeatIntervalId = setInterval(() => {
        for (const currentChannel of Object.values(dataChannels)) {
          if (currentChannel.readyState !== "open") continue;
          try {
            currentChannel.send(P2P_MONITOR_CAPABILITIES);
          } catch (error) {
            console.warn("Could not send monitor capabilities:", error);
          }
        }
      }, 20000);
    }
  };
  channel.onclose = () => {
    if (dataChannels[peerId] !== channel) return;
    peerReceiveLimits.delete(peerId);
    recoverPeerTransport(peerId, peerConnections[peerId]);
  };
  channel.onmessage = (event) => {
    if (dataChannels[peerId] !== channel) return;
    let msgObj;
    try {
      if (typeof event.data !== 'string') {
        displayBinaryMessage(ClipCascadeBinary.decodeFrame(event.data))
          .catch(error => console.warn('Invalid binary clipboard', error));
        return;
      }
      msgObj = JSON.parse(event.data);
    } catch (e) {
      console.warn("Received invalid data from peer:", e);
      return;
    }
    if (msgObj && msgObj._cc_keepalive === true) {
      const capabilities = msgObj.capabilities;
      channel._ccBinary = capabilities?.version === 1 && Array.isArray(capabilities.transferFormats)
        && capabilities.transferFormats.includes("ccb1");
      if (capabilities?.version === 1 &&
          Object.prototype.hasOwnProperty.call(capabilities, "receiveLimitBytes")) {
        const limit = capabilities.receiveLimitBytes;
        if (limit === null || (Number.isSafeInteger(limit) && limit >= 0)) {
          peerReceiveLimits.set(peerId, limit);
        }
      }
      return;
    }
    reportMessage(msgObj);
  };
  if (channel.readyState === "open") channel.onopen();
}

function handleOffer(msg) {
  const fromPeerId = msg.fromPeerId;
  return runPeerOperation(fromPeerId, async () => {
    if (!monitoringRequested || !roomPeers.has(fromPeerId)) return;
    let pc = peerConnections[fromPeerId];
    // A recovery offer describes a fresh transport, not renegotiation of the old one.
    if (pc && !(pc.signalingState === "stable" &&
        !pc.remoteDescription && pc.connectionState === "new")) {
      disposePeerConnection(fromPeerId);
      pc = null;
    }
    if (!pc) {
      createPeerConnection(fromPeerId, false);
      pc = peerConnections[fromPeerId];
    }
    await pc.setRemoteDescription(new RTCSessionDescription(msg.offer));
    if (peerConnections[fromPeerId] !== pc) return;
    await flushPendingPeerIce(pc);
    if (peerConnections[fromPeerId] !== pc) return;
    const answer = await pc.createAnswer();
    if (peerConnections[fromPeerId] !== pc) return;
    await pc.setLocalDescription(answer);
    if (peerConnections[fromPeerId] === pc) {
      sendSignalingMessage({
        type: "ANSWER",
        fromPeerId: myPeerId,
        toPeerId: fromPeerId,
        answer: pc.localDescription,
      });
    }
  });
}

function handleAnswer(msg) {
  const fromPeerId = msg.fromPeerId;
  return runPeerOperation(fromPeerId, async () => {
    const pc = peerConnections[fromPeerId];
    if (!pc || pc.connectionState === "closed" || pc.connectionState === "failed") return;

    // Ignore delayed answers from an earlier negotiation.
    if (pc.signalingState !== "have-local-offer") {
      console.warn(
        `Ignoring unexpected ANSWER in signalingState= ${pc.signalingState}`
      );
      return;
    }
    await pc.setRemoteDescription(new RTCSessionDescription(msg.answer));
    if (peerConnections[fromPeerId] === pc) await flushPendingPeerIce(pc);
  });
}

function handleIceCandidateMsg(msg) {
  const fromPeerId = msg.fromPeerId;
  return runPeerOperation(fromPeerId, async () => {
    const pc = peerConnections[fromPeerId];
    if (!pc || pc.connectionState === "closed" || pc.connectionState === "failed") return;
    const candidate = new RTCIceCandidate(msg.candidate);
    if (!pc.remoteDescription) {
      const candidates = pendingPeerIce.get(pc) || [];
      if (candidates.length < 256) candidates.push(candidate);
      pendingPeerIce.set(pc, candidates);
    } else {
      await pc.addIceCandidate(candidate);
    }
  });
}

function sendSignalingMessage(payload) {
  if (
    p2pSignalingWebSocket &&
    p2pSignalingWebSocket.readyState === WebSocket.OPEN
  ) {
    p2pSignalingWebSocket.send(JSON.stringify(payload));
  }
}

function textClipboardMessage(textVal) {
  return {
    payload: textVal,
    type: "text",
    metadata: { contentSizeBytes: new TextEncoder().encode(textVal).length },
  };
}

async function sendTextToPeers(textVal) {
  const generation = ++clipboardSendGeneration;
  const recipients = Object.entries(dataChannels);
  const msg = textClipboardMessage(textVal);
  // Preserve the legacy P2P metadata contract as well as the new size field.
  Object.assign(msg.metadata, {
    id: typeof crypto !== "undefined" && typeof crypto.randomUUID === "function" ? crypto.randomUUID() :
      "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, c => {
        const r = Math.floor(Math.random() * 16);
        return (c === "x" ? r : (r & 3) | 8).toString(16);
      }),
    isFragmented: false,
    index: 0,
    totalFragments: 1,
    combinedRawPayloadSizeInBytes: msg.metadata.contentSizeBytes,
  });
  const strMsg = JSON.stringify(msg);
  const binaryRaw = await ClipCascadeBinary.encodeContent(textVal, "text");
  if (generation !== clipboardSendGeneration) return;
  let skipped = 0;
  for (const [pid, ch] of recipients) {
    if (generation !== clipboardSendGeneration) return;
    if (ch === dataChannels[pid] && ch.readyState === "open") {
      const limit = peerReceiveLimits.get(pid);
      if (Number.isSafeInteger(limit) && msg.metadata.contentSizeBytes > limit) {
        skipped++;
        continue;
      }
      try {
        if (ch._ccBinary) {
          const parts = ClipCascadeBinary.fragments(binaryRaw);
          for (let index = 0; index < parts.length; index++) {
            const frame = ClipCascadeBinary.encodeFrame(parts[index], 'text', {...msg.metadata,
              combinedRawPayloadSizeInBytes: binaryRaw.length, index, totalFragments: parts.length, isFragmented: parts.length > 1});
            const deadline = Date.now() + 30000;
            while (ch.bufferedAmount + frame.length > 1024 * 1024) {
              if (generation !== clipboardSendGeneration) return;
              if (ch.readyState !== 'open' || Date.now() > deadline) throw new Error('Data channel stalled');
              await new Promise(resolve => setTimeout(resolve, 20));
            }
            if (generation !== clipboardSendGeneration) return;
            if (ch !== dataChannels[pid] || ch.readyState !== 'open') break;
            ch.send(frame);
          }
        } else ch.send(strMsg);
      } catch (error) {
        console.warn("Could not send text to peer:", pid, error);
      }
    }
  }
  return { skipped };
}

window.ClipCascadeSync = {
  start,
  stop,
  sendText,
  get state() { return { ...state }; },
  setUrl(url) { if (!monitoringRequested) update({ url }); },
  listen(handlers) {
    onState = handlers.onState;
    onMessage = handlers.onMessage;
    onSessionEnded = handlers.onSessionEnded;
  },
};
})();
