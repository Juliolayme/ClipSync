{
const TABS = [['home', 'sync', 'Đồng bộ'], ['history', 'history', 'Lịch sử'], ['share', 'share', 'Chia sẻ'], ['settings', 'gear', 'Cài đặt']];
const RAIL = [['home', 'sync', 'Đồng bộ'], ['history', 'history', 'Lịch sử'], ['files', 'file', 'Gửi tệp'], ['share', 'share', 'Chia sẻ'], ['settings', 'gear', 'Cài đặt']];
const $ = id => document.getElementById(id), stage = $('stage'), body = document.body;
const still = matchMedia('(prefers-reduced-motion: reduce)');
let s = {
  device: 'phone', mode: null, glass: 'soft', hue: 'sea', look: 'usual', screen: 'home', tray: false, paused: null, part: 'history', query: '', open: 3, about: null,
  sheet: null, chosen: false, sent: null, to: '', way: 'mine', paired: false, step: '', copied: null,
  set: Object.fromEntries(Object.entries(SETTINGS).map(([id, [, , on]]) => [id, on])),
};
const OPTIONS = {
  device: ['Máy', [['phone', 'Điện thoại'], ['pc', 'Máy tính']]],
  mode: ['Nền', [['light', 'Sáng'], ['dark', 'Tối']]],
  glass: ['Kính', [['soft', 'Mờ'], ['clear', 'Trong'], ['solid', 'Đặc']]],
  hue: ['Màu', [['sea', 'Biển'], ['coral', 'San hô'], ['forest', 'Rừng']]],
  look: ['Lúc', [['usual', 'Bình thường'], ['load', 'Đang mở'], ['empty', 'Mới cài'], ['lost', 'Mất mạng']]],
};
const DOTS = {sea: '#0b5fd6', coral: '#c33a24', forest: '#0b7150'};
const name = (key, value) => OPTIONS[key][1].find(([id]) => id === value)[1];
const theme = () => s.mode || document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

function tools() {
  const now = {...s, mode: theme()};
  $('tools').innerHTML = Object.entries(OPTIONS).map(([key, [label, entries]]) => `<div class="tool" role="group" aria-label="${label}"><span>${label}</span><div class="seg">${entries.map(([id, text]) =>
    `<button type="button" data-o="${key}" data-v="${id}" aria-pressed="${now[key] === id}">${key === 'hue' ? `<i class="dot" style="background:${DOTS[id]}"></i>` : ''}${text}</button>`).join('')}</div></div>`).join('');
  Object.assign(body.dataset, {mode: now.mode, glass: s.glass, hue: s.hue, look: s.look});
  $('words').textContent = `Mình chọn kính ${name('glass', s.glass).toLowerCase()}, màu ${name('hue', s.hue).toLowerCase()}.`;
}

// The frame stays, so that the drop under the chosen tab can slide. Only the page inside is drawn again.
function frame() {
  const pc = s.device === 'pc';
  stage.innerHTML = pc ? `<div class="desk wall"><section class="win glass" aria-label="Cửa sổ ClipCascade">
      <nav class="rail" aria-label="Các mục"><span class="brand"><span class="mark cta">${i('logo', 20)}</span><b>ClipCascade</b></span><span class="drop-h"></span>${RAIL.map(([id, icon, text]) => `<button data-a="tab" data-v="${id}">${i(icon)}<span>${text}</span></button>`).join('')}</nav>
      <div class="caption" aria-hidden="true"><i></i><i class="sq"></i>${i('close', 16)}</div><div class="view" id="view"></div><div class="over" id="over"></div></section>
      <div class="tray glass" id="tray" hidden></div>
      <div class="task glass"><span class="apps"><i></i><i></i><i></i></span><button data-a="tray" aria-label="Biểu tượng ClipCascade ở khay">${i('logo', 20)}</button><span>10:24</span></div></div>`
    : `<div class="phone"><div class="glassface wall"><span class="eye"></span><div class="view" id="view"></div>
      <nav class="tabs glass" aria-label="Các mục"><span class="drop-h"></span>${TABS.map(([id, icon, text]) => `<button data-a="tab" data-v="${id}">${i(icon)}<span>${text}</span></button>`).join('')}</nav><div class="over" id="over"></div></div></div>`;
  draw(true);
}

function draw(fresh) {
  const pc = s.device === 'pc', view = $('view'), typing = document.activeElement?.id === 'query' && document.activeElement.selectionStart;
  const at = view.scrollTop;
  view.innerHTML = `<div class="page ${s.screen}${fresh ? ' enter' : ''}">${S[s.screen](s, pc)}</div>`;
  view.scrollTop = fresh ? 0 : at;
  if (typing !== false && $('query')) { $('query').focus(); $('query').setSelectionRange(typing, typing); }
  const nav = stage.querySelector('nav'), list = pc ? RAIL : TABS, tab = !pc && s.screen === 'files' ? 'home' : s.screen;
  nav.hidden = s.screen === 'login';
  nav.style.setProperty('--at', list.findIndex(([id]) => id === tab));
  nav.querySelectorAll('button').forEach(b => b.toggleAttribute('aria-current', b.dataset.v === tab));
  stage.querySelector('.win')?.classList.toggle('alone', s.screen === 'login');
  const tray = $('tray');
  if (tray) { tray.hidden = !s.tray; if (s.tray) tray.innerHTML = trayPanel(); }
}

const trayPanel = () => { const [tone, icon, title] = STATUS(s); return `<div class="now ${tone}"><span class="ball glass">${i(icon, 24)}</span><div class="words"><b>${title}</b><small>2 thiết bị khác</small></div><button class="round tile" data-a="${s.paused === null ? 'pause' : 'resume'}" data-v="15" aria-label="${s.paused === null ? 'Tạm dừng 15 phút' : 'Tiếp tục đồng bộ'}">${i(s.paused === null ? 'pause' : 'play')}</button></div>
  <ul class="list">${clips.filter(c => !c.pinned).slice(0, 3).map(c => clipRow(c, s, true)).join('')}</ul>
  <div class="quick">${[['files', 'file', 'Gửi tệp'], ['share', 'share', 'Chia sẻ'], ['history', 'history', 'Lịch sử'], ['settings', 'gear', 'Cài đặt']].map(([id, icon, text]) => `<button data-a="tab" data-v="${id}"><span class="tile">${i(icon)}</span>${text}</button>`).join('')}</div>`; };

let toastTimer, copyTimer, sendTimer, lastFocus;
function toast(text, icon = 'check') {
  clearTimeout(toastTimer);
  stage.querySelector('.toast')?.remove();
  (stage.querySelector('.glassface') || stage.querySelector('.desk')).insertAdjacentHTML('beforeend', `<p class="toast glass" role="status">${i(icon, 20)}${esc(text)}</p>`);
  toastTimer = setTimeout(() => stage.querySelector('.toast')?.remove(), 2600);
}
function sheet(kind) {
  const over = $('over');
  if (!kind) { over.classList.remove('open'); over.innerHTML = ''; s.sheet = null; lastFocus?.isConnected && lastFocus.focus({preventScroll: true}); return; }
  lastFocus = document.activeElement; s.sheet = kind;
  over.innerHTML = `<button class="scrim" data-a="close" aria-label="Đóng"></button><div class="sheet glass" role="dialog" aria-modal="true"><span class="grip"></span>${SHEETS[kind](s)}</div>`;
  over.classList.add('open');
  over.querySelector('.sheet button')?.focus({preventScroll: true});
}
function go(screen) { sheet(null); s.screen = screen; s.tray = false; s.query = ''; draw(true); }

const ACT = {
  tab: go, go,
  tray() { s.tray = !s.tray; draw(); },
  part(v) { s.part = v; draw(); }, way(v) { s.way = v; draw(); },
  sheet, close() { sheet(null); },
  more(v) { s.about = +v; sheet('more'); },
  copy(v) { sheet(null); s.copied = s.open = +v; draw(); toast('Đã sao chép. Bạn dán được rồi.'); clearTimeout(copyTimer); copyTimer = setTimeout(() => { s.copied = null; draw(); }, 2200); },
  copied() { toast('Đã sao chép. Bạn dán được rồi.'); },
  pin(v) { const c = clips.find(c => c.id === +v); c.pinned = !c.pinned; sheet(null); draw(); toast(c.pinned ? 'Đã ghim.' : 'Đã bỏ ghim.', 'pin'); },
  delete(v) { sheet(null); clips.splice(clips.findIndex(c => c.id === +v), 1); draw(); toast('Đã xóa.', 'trash'); },
  pause(v) { s.paused = +v; sheet(null); draw(); }, resume() { s.paused = null; draw(); toast('Đã bật lại đồng bộ.'); },
  sendclip() { toast(s.look === 'lost' ? 'Chưa gửi: máy chưa kết nối xong. Thử lại sau giây lát.' : s.look === 'empty' ? 'Chưa gửi: hiện không có thiết bị nào khác đang kết nối.' : 'Đã gửi sang thiết bị khác của bạn.', s.look === 'usual' ? 'check' : 'offline'); },
  choose() { s.chosen = true; s.sent = null; draw(); }, unchoose() { s.chosen = false; draw(); },
  sendto(v) { s.to = v; s.sent = 0; draw(); clearInterval(sendTimer); sendTimer = setInterval(() => { s.sent = Math.min(100, s.sent + 4); if (s.sent >= 100) clearInterval(sendTimer); if (s.screen === 'files') draw(); }, 110); },
  stopsend() { clearInterval(sendTimer); s.sent = null; s.chosen = false; draw(); },
  paired() { s.paired = true; draw(true); }, unpair() { s.paired = false; draw(true); },
  toggle(v) { s.set[v] = !s.set[v]; const b = stage.querySelector(`[data-a=toggle][data-v=${v}]`); b.setAttribute('aria-checked', s.set[v]); },
  step(v) { s.step = v; draw(true); }, signedin() { s.step = ''; go('home'); toast('Đã đăng nhập.'); }, signout() { go('login'); },
  toast(v) { sheet(null); toast(v); }, soon() { toast('Phần này chưa có trong bản mẫu.', 'more'); },
};
stage.addEventListener('click', event => {
  const b = event.target.closest('[data-a]');
  if (b) ACT[b.dataset.a](b.dataset.v);
  else { const row = event.target.closest('.clip'); if (row && s.device === 'pc') { s.open = +row.dataset.id; draw(); } }
});
stage.addEventListener('input', event => { if (event.target.id === 'query') { s.query = event.target.value; draw(); } });
addEventListener('keydown', event => { if (event.key === 'Escape') { if (s.sheet) sheet(null); else if (s.tray) { s.tray = false; draw(); } } });
$('tools').addEventListener('click', event => {
  const b = event.target.closest('[data-o]');
  if (!b) return;
  const {o, v} = b.dataset;
  s[o] = v; tools();
  $('tools').querySelector(`[data-o=${o}][data-v=${v}]`).focus({preventScroll: true});
  if (o === 'device') frame(); else if (o === 'look') draw();
});
new MutationObserver(tools).observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', tools);

$('copyWords').onclick = () => navigator.clipboard.writeText($('words').textContent).then(() => { $('note').textContent = 'Đã sao chép.'; }, () => { $('note').textContent = 'Chưa sao chép được. Bạn bôi đen câu trên rồi chép nhé.'; });
window.claude?.use?.('room').then(async room => {
  const can = await room?.canSendToClaudeSession?.().catch(() => 'off');
  $('sendWords').hidden = can !== 'available';
  const deliver = 'userActivation' in MessageEvent.prototype ? 'send' : 'stage';
  $('sendWords').onclick = () => {
    $('note').textContent = '';
    room.sendToClaudeSession({choice: $('words').textContent}, {deliver})
      .then(() => { $('note').textContent = 'Bạn xem lại trong cuộc trò chuyện nhé.'; })
      .catch(() => { $('note').textContent = 'Có thể Claude chưa nhận được.'; });
  };
}).catch(() => {});

const start = kept => {
  if (kept?.device) s = {...s, ...kept, sheet: null, copied: null, sent: null};
  const ask = location.hash.slice(1).split('-'); // For example #pc-dark-clear-coral-history
  for (const word of ask) {
    for (const [key, [, entries]] of Object.entries(OPTIONS)) if (entries.some(([id]) => id === word)) s[key] = word;
    if (S[word]) s.screen = word;
    if (word === 'tray') s.tray = true;
  }
  tools(); frame();
};
window.claude?.hot?.snapshot?.(() => s);
if (window.claude?.hot?.ready) window.claude.hot.ready(start); else start(window.claude?.hot?.data ?? {});
}
