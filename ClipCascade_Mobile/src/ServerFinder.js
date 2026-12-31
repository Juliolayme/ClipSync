// When to look for a server at home whose address has changed, docs/v1/GROUP3.md.
// The looking itself, and what keeps the sign-in from going to another device,
// is in android/app/src/main/java/com/clipcascade/find. CommonJS so the plain
// `node --test` suite can load it without a build step.

const LOOK_AT_MS = [20, 60, 120, 300].map(seconds => seconds * 1000); // after the server was lost,
const LOOK_EVERY_MS = 900000; // and then for as long as it is gone
const BETWEEN_LOOKS_MS = 10000;

class ServerFinder {
  constructor(native, now = Date.now) {
    this.native = native;
    this.now = now;
    this.forget();
  }

  forget() {
    this.lostAt = null;
    this.lookedAt = null;
    this.networks = '';
    this.looks = 0; // of those in LOOK_AT_MS
  }

  // Before each connection. Throws when the server must not get the sign-in
  // now. Answers with an address when the server was found there.
  async beforeConnecting() {
    const state = await this.native.check();
    if (state === 'free' || state === 'proven') return null;
    if (await this.isTime()) {
      const found = await this.native.findAgain();
      if (found) return found;
    }
    // SyncStatus.js knows these words.
    throw new Error(state === 'stranger' && this.lookedAt !== null
      ? 'Another device answers at the address of the server' : 'Network request failed');
  }

  // The server has taken the sign-in.
  async connected() {
    this.forget();
    await this.native.learn();
  }

  async isTime() {
    const now = this.now();
    const networks = await this.native.networks();
    if (this.lostAt === null || now < this.lostAt) { // or somebody has set the clock back
      this.forget();
      this.lostAt = now;
      this.networks = networks;
      return false;
    }
    if (!networks) return false;
    const lostFor = now - this.lostAt;
    const due = this.looks < LOOK_AT_MS.length
      ? lostFor >= LOOK_AT_MS[this.looks] : now - this.lookedAt >= LOOK_EVERY_MS;
    const recently = this.lookedAt !== null && now - this.lookedAt < BETWEEN_LOOKS_MS;
    if (!due && (networks === this.networks || recently)) return false;
    while (this.looks < LOOK_AT_MS.length && lostFor >= LOOK_AT_MS[this.looks]) this.looks += 1;
    this.lookedAt = now;
    this.networks = networks;
    return true;
  }
}

// The servers found nearby. The one that is typed already is `filled`: it stays in
// the list, or it would look as if nothing had been found.
const serversToOffer = (servers, typed) => {
  const same = String(typed ?? '').trim().replace(/\/+$/, '').toLowerCase();
  return servers.map(server => ({...server, filled: [server.url, server.url.replace(/^http:\/\//, '')].includes(same)}));
};

module.exports = {ServerFinder, serversToOffer};
