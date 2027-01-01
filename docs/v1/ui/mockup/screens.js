// Every screen as a function of the state. `pc` is true in the computer's window.
const i = (name, size) => `<svg class="i" aria-hidden="true"${size ? ` style="width:${size}px;height:${size}px"` : ''}><use href="#${name}"/></svg>`;
const esc = text => String(text).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const plain = text => text.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd');
const KIND = {text: 'text', link: 'link', image: 'image'};
const art = n => `<span class="art art${n}"></span>`;
const here = pc => pc ? devices.pc : devices.phone;
const others = pc => pc ? [devices.phone, devices.lap] : [devices.pc, devices.lap];
const mega = n => `${n.toFixed(1).replace('.', ',')} MB`;

const segment = (label, chosen, act, entries) => `<div class="seg slide" role="tablist" aria-label="${label}" style="--n:${entries.length};--at:${entries.findIndex(e => e[0] === chosen)}">${entries.map(([id, text]) =>
  `<button role="tab" aria-selected="${id === chosen}" data-a="${act}" data-v="${id}">${text}</button>`).join('')}</div>`;

const clipRow = (clip, s, pc) => `<li class="clip tile${s.copied === clip.id ? ' done' : ''}${pc && s.open === clip.id ? ' on' : ''}" data-id="${clip.id}">
  <button class="main" data-a="copy" data-v="${clip.id}">
    ${clip.kind === 'image' ? art(clip.art) : `<span class="kind">${i(s.copied === clip.id ? 'check' : KIND[clip.kind])}</span>`}
    <span class="words"><b>${esc(clip.text)}</b><small>${s.copied === clip.id ? 'Đã sao chép' : `${clip.from === 'here' ? 'Từ máy này' : 'Từ thiết bị khác'} · ${clip.when}`}</small></span>
  </button>
  <button class="round" data-a="pin" data-v="${clip.id}" aria-label="${clip.pinned ? 'Bỏ ghim' : 'Ghim'}" aria-pressed="${!!clip.pinned}">${i('pin', 20)}</button>
  ${pc ? '' : `<button class="round" data-a="more" data-v="${clip.id}" aria-label="Thêm lựa chọn">${i('more', 20)}</button>`}
</li>`;

const STATUS = s => s.look === 'lost' ? ['lost', 'offline', 'Đang kết nối lại', 'Vừa mất kết nối. Ứng dụng đang tự thử lại.']
  : s.paused !== null ? ['paused', 'pause', 'Đang tạm dừng', s.paused ? `Còn ${s.paused} phút. Bạn bấm gửi thì vẫn gửi.` : 'Đến khi bạn bật lại. Bạn bấm gửi thì vẫn gửi.']
  : ['ok', 'sync', 'Đã kết nối', 'Nội dung bạn chép ở thiết bị khác sẽ tự đến đây.'];

const bones = n => `<ul class="list" aria-label="Đang mở…">${'<li class="tile bone"><span></span><p><i></i><i></i></p></li>'.repeat(n)}</ul>`;
const nothing = (icon, title, text, button = '') => `<div class="none"><span class="bubble tile">${i(icon, 30)}</span><h2>${title}</h2><p>${text}</p>${button}</div>`;

const S = {
  home(s, pc) {
    const [tone, icon, title, text] = STATUS(s), recent = clips.filter(c => !c.pinned).slice(0, pc ? 4 : 2);
    const people = s.look === 'empty' ? [] : others(pc);
    return `<h1 class="title">Đồng bộ</h1>
    <section class="hero tile ${tone}">
      <div class="orb"><span class="ring"></span><span class="ring r2"></span><span class="ball glass">${i(icon, 44)}</span></div>
      <div class="say"><h2 role="status">${title}</h2><p>${text}</p>
      ${s.paused !== null ? `<button class="btn cta" data-a="resume">${i('play', 20)}Tiếp tục đồng bộ</button>` : tone === 'ok' ? `<button class="btn soft" data-a="sheet" data-v="pause">${i('pause', 20)}Tạm dừng</button>` : ''}</div>
    </section>
    <div class="duo">
      ${s.paused === null ? `<button class="big cta" data-a="sendclip">${i('send', 24)}<span><b>Gửi nội dung vừa chép</b><small>Sang mọi thiết bị của bạn</small></span></button>` : `<button class="big tile" data-a="sendclip">${i('send', 24)}<span><b>Gửi nội dung vừa chép</b><small>Sang mọi thiết bị của bạn</small></span></button>`}
      <button class="big tile" data-a="go" data-v="files">${i('file', 24)}<span><b>Gửi tệp</b><small>Tệp lớn cũng được</small></span></button>
    </div>
    <div class="head"><h2>Thiết bị của bạn</h2><button class="txt" data-a="sheet" data-v="qr">${i('plus', 18)}Thêm máy</button></div>
    ${people.length ? `<ul class="mates">${people.map(d => `<li class="tile"><span class="kind">${i(d.icon)}</span><span class="words"><b>${d.name}</b><small class="${s.look === 'lost' ? '' : 'live'}">${s.look === 'lost' ? 'Chưa rõ' : 'Đang kết nối'}</small></span></li>`).join('')}</ul>`
      : `<p class="tile pad">Chưa có máy nào khác đăng nhập. Bấm “Thêm máy” để quét mã trên máy kia.</p>`}
    ${s.look === 'empty' ? '' : `<div class="head"><h2>Vừa chép</h2><button class="txt" data-a="tab" data-v="history">Mở Lịch sử${i('chev', 18)}</button></div>
    ${s.look === 'load' ? bones(2) : `<ul class="list">${recent.map(c => clipRow(c, s, false)).join('')}</ul>`}`}`;
  },

  history(s, pc) {
    const find = plain(s.query.trim()), hits = clips.filter(c => plain(c.text).includes(find));
    const groups = [['Đã ghim', hits.filter(c => c.pinned)], ['Gần đây', hits.filter(c => !c.pinned)]].filter(g => g[1].length);
    const open = clips.find(c => c.id === s.open) || hits[0];
    const list = s.look === 'load' ? bones(6)
      : s.look === 'empty' ? nothing('history', 'Chưa có gì ở đây', pc ? 'Bạn cứ chép chữ hoặc ảnh như bình thường, nội dung sẽ hiện ở đây.' : 'Nội dung nhận từ thiết bị khác và nội dung bạn gửi từ điện thoại này sẽ hiện ở đây.')
      : !hits.length ? nothing('search', 'Không tìm thấy', 'Thử ít chữ hơn hoặc chữ khác. Không cần gõ dấu.')
      : groups.map(([name, rows]) => `<h2 class="group">${name}</h2><ul class="list">${rows.map(c => clipRow(c, s, pc)).join('')}</ul>`).join('');
    const words = s.part === 'snippets'
      ? `<ul class="list">${snippets.filter(c => plain(c.title + c.text).includes(find)).map(c => `<li class="clip tile"><button class="main" data-a="copied"><span class="kind">${i('text')}</span><span class="words"><b>${c.title}</b><small>${esc(c.text)}</small></span></button><button class="round" data-a="soon" aria-label="Thêm lựa chọn">${i('more', 20)}</button></li>`).join('')}</ul><button class="btn soft wide" data-a="soon">${i('plus', 20)}Thêm mẫu câu</button>` : list;
    return `<h1 class="title">Lịch sử sao chép</h1>
    <div class="finder">${segment('Phần muốn xem', s.part, 'part', [['history', 'Lịch sử'], ['snippets', 'Mẫu câu']])}
    <label class="find tile">${i('search', 20)}<input id="query" type="search" placeholder="Tìm kiếm" aria-label="Tìm kiếm" value="${esc(s.query)}" autocomplete="off"></label></div>
    ${pc && s.part === 'history' && hits.length && !['load', 'empty'].includes(s.look) ? `<div class="split"><div>${words}</div><aside class="tile peek">
      ${open.kind === 'image' ? art(open.art) : `<p class="full">${esc(open.text)}</p>`}
      <small>${open.from === 'here' ? 'Từ máy này' : 'Từ thiết bị khác'} · ${open.when}</small>
      <button class="btn cta" data-a="copy" data-v="${open.id}">${i('copy', 20)}Sao chép</button>
      <div class="acts">${actions(open)}</div></aside></div>` : words}`;
  },

  files(s, pc) {
    const total = mega(picked.reduce((sum, f) => sum + f.size, 0)), people = others(pc);
    return `<div class="title withback">${pc ? '' : `<button class="round tile" data-a="tab" data-v="home" aria-label="Quay lại">${i('back')}</button>`}<h1>Gửi tệp</h1></div>
    ${s.sent !== null ? `<section class="tile pad send-now">
        <div class="ringbar" style="--p:${s.sent}"><b>${s.sent >= 100 ? i('check', 34) : `${Math.round(s.sent)}%`}</b></div>
        <div><h2>${s.sent >= 100 ? 'Đã gửi 3 tệp' : 'Đang gửi đến ' + s.to}</h2><p>${s.sent >= 100 ? `Đã lưu trên ${s.to}.` : `${mega(6.5 * s.sent / 100)} trên ${total}`}</p>
        <button class="btn soft" data-a="stopsend">${s.sent >= 100 ? 'Gửi tệp khác' : 'Dừng'}</button></div></section>` : ''}
    ${s.chosen && s.sent === null ? `<ul class="list files">${picked.map(f => `<li class="tile"><span class="kind">${i(f.icon)}</span><span class="words"><b>${f.name}</b><small>${mega(f.size)}</small></span></li>`).join('')}</ul>
      <p class="sum">3 tệp, ${total} <button class="txt" data-a="unchoose">Chọn tệp khác</button></p>` : ''}
    ${!s.chosen ? `<section class="drop tile"><span class="bubble glass">${i('plus', 30)}</span><p>${pc ? 'Kéo tệp hoặc thư mục vào đây' : 'Chọn tệp trên điện thoại này, hoặc cả một thư mục.'}</p>
      <div class="pair"><button class="btn cta" data-a="choose">${i('file', 20)}Chọn tệp</button><button class="btn soft" data-a="choose">${i('folder', 20)}Chọn thư mục</button></div></section>` : ''}
    ${s.sent === null ? `<div class="head"><h2>Gửi đến</h2></div>
    ${s.look === 'empty' ? nothing('computer', 'Chưa có thiết bị nào khác', 'Mở ClipCascade trên thiết bị kia, đăng nhập cùng tài khoản và bật đồng bộ.')
      : `<div class="faces">${people.map(d => `<button data-a="sendto" data-v="${d.name}" ${s.chosen ? '' : 'disabled'}><span class="face tile">${i(d.icon, 32)}</span><b>${d.name}</b><small>${d.kind}</small></button>`).join('')}
      <button data-a="tab" data-v="share" ${s.chosen ? '' : 'disabled'}><span class="face tile">${i('share', 30)}</span><b>Người khác</b><small>Bằng mã</small></button></div>
      ${s.chosen ? '' : '<p class="hint">Chọn tệp hoặc thư mục trước, rồi chọn thiết bị.</p>'}`}` : ''}`;
  },

  share(s, pc) {
    const ways = {
      mine: `<div class="qr" role="img" aria-label="Mã để quét">${fakeCode()}</div><p class="digits" aria-label="482 915">482 915</p>
        <p class="hint">Quét bằng camera của máy kia, hoặc gõ 6 số này trong mục Chia sẻ trên máy đó.</p>
        <button class="btn cta wide" data-a="toast" data-v="Đã chép link mời.">${i('link', 20)}Gửi link</button><p class="hint small">Mã dùng được cho một máy, đến 10:34.</p>`,
      scan: `<button class="cam" data-a="paired" aria-label="Hình từ camera, bấm để thử quét"><i></i></button><p class="hint">Hướng camera vào mã trên máy kia sao cho mã nằm gọn trong khung.</p>`,
      type: `<div class="six" aria-label="6 số trên máy kia">${[...'482915'].map((n, at) => `<span class="tile">${at < 4 ? n : at === 4 ? '<u></u>' : ''}</span>`).join('')}</div><p class="hint">Máy kia hiện 6 số này trong mục Chia sẻ.</p><button class="btn cta wide" data-a="paired">Kết nối</button>`,
    };
    return `<h1 class="title">Chia sẻ</h1><p class="lead">Gửi tệp, link và tin nhắn cho người khác. Người kia không cần tài khoản.</p>
    ${s.paired ? `<section class="tile pad mate"><span class="face tile">${i('phone', 30)}</span><div class="words"><b>Điện thoại của Bình</b><small class="live">Đang nối thẳng</small></div><button class="btn soft" data-a="unpair">Kết thúc</button></section>
      <ul class="talk"><li class="tile">Gửi mình ảnh hôm qua nhé<small>Đã nhận</small></li><li class="me">${art(2)}<small>Ảnh sinh nhật.jpg · Đã đến</small></li><li class="me words">Đây, đẹp không<small>Đã đến</small></li></ul>
      <div class="say-it tile"><button class="round" data-a="toast" data-v="Chọn tệp để gửi" aria-label="Chọn tệp để gửi">${i('plus')}</button><span>Tin nhắn hoặc link</span><button class="round cta" data-a="toast" data-v="Đã gửi." aria-label="Gửi">${i('send', 20)}</button></div>`
      : `<section class="tile pad ways">${segment('Cách kết nối', s.way, 'way', [['mine', 'Mã của tôi'], ['scan', 'Quét'], ['type', 'Nhập mã']])}<div class="way">${ways[s.way]}</div></section>`}`;
  },

  settings(s, pc) {
    const group = (title, rows) => `<h2 class="group">${title}</h2><div class="tile rows">${rows.join('')}</div>`;
    const toggle = (id, icon) => `<button class="row" role="switch" aria-checked="${s.set[id]}" data-a="toggle" data-v="${id}"><span class="kind">${i(icon)}</span><span class="words"><b>${SETTINGS[id][0]}</b>${SETTINGS[id][1] ? `<small>${SETTINGS[id][1]}</small>` : ''}</span><span class="switch"><i></i></span></button>`;
    const link = (icon, title, text, act = 'soon', value = '') => `<button class="row" data-a="${act}" data-v="${value}"><span class="kind">${i(icon)}</span><span class="words"><b>${title}</b>${text ? `<small>${text}</small>` : ''}</span>${i('chev', 20)}</button>`;
    return `<h1 class="title">Cài đặt</h1>
    <section class="tile pad mate"><span class="face tile">${i('lock', 28)}</span><div class="words"><b>an</b><small>tại 192.168.1.10:8080 · Đã mã hóa</small></div></section>
    <div class="cols"><div>${group('Bảng nhớ tạm', [toggle('send', 'send'), toggle('receive', 'copy'), toggle('images', 'image')])}
    ${group('Lịch sử', [toggle('history', 'history'), toggle('pins', 'pin')])}</div><div>
    ${group('Tệp', [toggle('files', 'folder'), link('file', 'Thư mục lưu tệp nhận về', 'Tải xuống/ClipCascade')])}
    ${group('Chung', [link('computer', 'Thiết bị đang đăng nhập', '3 máy'), link('globe', 'Ngôn ngữ', 'Tiếng Việt'), toggle('news', 'bell'), link('leave', 'Đăng xuất', '', 'sheet', 'out')])}</div></div>`;
  },

  login(s, pc) {
    if (s.step === 'scan') return `<div class="title withback"><button class="round tile" data-a="step" data-v="" aria-label="Quay lại">${i('back')}</button><h1>Quét mã</h1></div>
      <button class="cam tall" data-a="step" data-v="number" aria-label="Hình từ camera, bấm để thử quét"><i></i></button><p class="hint">Hướng camera vào mã trên máy tính sao cho mã nằm gọn trong khung.</p><p class="hint small">Trong bản mẫu, bấm vào khung để quét.</p>`;
    if (s.step === 'number') return `<div class="middle"><div class="number glass">47</div><h1>Máy tính của bạn có hiện đúng số này không?</h1><p>Nếu đúng, bấm “Cho vào” trên máy tính.</p>
      <button class="btn cta wide" data-a="signedin">Máy tính đã cho vào</button><button class="btn soft wide" data-a="step" data-v="">Hủy</button></div>`;
    const form = `<div class="tile pad form"><h2>${pc ? 'Đăng nhập' : 'Hoặc tự điền thông tin'}</h2>
      <button class="found" data-a="toast" data-v="Đã điền địa chỉ máy chủ."><span class="kind">${i('check')}</span><span class="words"><b>Tìm thấy máy chủ trong mạng này</b><small>Máy tính ở nhà · 192.168.1.10:8080</small></span></button>
      <p class="fake"><span>Tên đăng nhập</span><b>an</b></p><p class="fake"><span>Mật khẩu</span><b>••••••••••</b></p>
      <button class="btn ${pc ? 'cta' : 'soft'} wide" data-a="signedin">Đăng nhập</button><button class="txt center" data-a="soon">Cài đặt nâng cao${i('chev', 18)}</button></div>`;
    return `<div class="hello"><span class="mark cta">${i('logo', 40)}</span><h1>ClipCascade</h1><p>Chép ở máy này, dán ở máy kia.</p></div>
      <div class="ins">${pc ? '' : `<button class="big cta scan" data-a="step" data-v="scan">${i('scan', 30)}<span><b>Quét mã QR để đăng nhập</b><small>Dễ nhất, không phải gõ gì cả</small></span></button>`}${form}</div>`;
  },
};

const actions = clip => `${clip.kind === 'link' ? `<button data-a="toast" data-v="Đã chép link sạch.">${i('link')}Làm sạch link</button>` : ''}
  <button data-a="pin" data-v="${clip.id}">${i('pin')}${clip.pinned ? 'Bỏ ghim' : 'Ghim'}</button>
  ${clip.kind === 'image' ? '' : `<button data-a="toast" data-v="Đã lưu mẫu câu.">${i('text')}Lưu thành mẫu câu</button>`}
  <button class="bad" data-a="delete" data-v="${clip.id}">${i('trash')}Xóa</button>`;

const SHEETS = {
  pause: () => `<h2>Tạm dừng trong bao lâu?</h2><div class="acts">${PAUSE.map(([n, text]) => `<button data-a="pause" data-v="${n}">${i('pause')}${text}</button>`).join('')}</div>`,
  more: s => { const clip = clips.find(c => c.id === s.about); return clip ? `<p class="full">${esc(clip.text)}</p><div class="acts"><button data-a="copy" data-v="${clip.id}">${i('copy')}Sao chép</button>${actions(clip)}</div>` : ''; },
  qr: () => `<h2>Thêm máy</h2><div class="qr" role="img" aria-label="Mã để quét">${fakeCode()}</div><p class="hint">Trên máy mới, mở ClipCascade rồi chọn “Quét mã QR để đăng nhập”.</p>`,
  out: () => `<h2>Đăng xuất?</h2><p>Máy này sẽ ngừng đồng bộ. Lịch sử sao chép và mẫu câu vẫn còn trên máy.</p><div class="pair"><button class="btn soft" data-a="close">Hủy</button><button class="btn danger" data-a="signout">Đăng xuất</button></div>`,
};

// Looks like a code to scan, and leads nowhere.
let drawnCode;
function fakeCode() {
  if (drawnCode) return drawnCode;
  const n = 25, eye = (x, y) => [[0, 0], [n - 7, 0], [0, n - 7]].some(([a, b]) => x >= a - 1 && x <= a + 7 && y >= b - 1 && y <= b + 7);
  let seed = 7, dots = '';
  const roll = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (!eye(x, y) && roll() > .52 && !(Math.abs(x - 12) < 4 && Math.abs(y - 12) < 4)) dots += `<rect x="${x + .06}" y="${y + .06}" width=".88" height=".88" rx=".3"/>`;
  const eyes = [[0, 0], [n - 7, 0], [0, n - 7]].map(([x, y]) => `<rect x="${x + .5}" y="${y + .5}" width="6" height="6" rx="1.8" fill="none" stroke="#0e1c33"/><rect x="${x + 2}" y="${y + 2}" width="3" height="3" rx="1"/>`).join('');
  return drawnCode = `<svg viewBox="-1 -1 27 27" fill="#0e1c33">${dots}${eyes}<g transform="translate(9 9) scale(.29)" fill="none" stroke="var(--accent)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><use href="#logo"/></g></svg>`;
}
