// Talks to Python only with these few messages: {op, seq, …} there, {reply, value} or {event} back.
const host = window.chrome?.webview, waiting = new Map();
let sequence = 0;
const ask = (op, values = {}) => new Promise(done => { waiting.set(++sequence, done); host?.postMessage({op, seq: sequence, ...values}); });
const $ = query => document.querySelector(query);

// Builds elements. Text only ever becomes text; the page's rules forbid innerHTML altogether.
function el(name, options = {}, ...children) {
  const {className, text, ...attributes} = options, made = document.createElement(name);
  if (className) made.className = className;
  if (text !== undefined) made.textContent = text;
  for (const [key, value] of Object.entries(attributes)) made.setAttribute(key, value);
  made.append(...children);
  return made;
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  svg.setAttribute('class', 'i'); svg.setAttribute('aria-hidden', 'true');
  use.setAttribute('href', `#${name}`); svg.append(use);
  return svg;
}
const row = clip => {
  const made = el('li', {className: 'clip tile'},
    el('button', {className: 'main'}, clip.kind === 'image' ? el('span', {className: 'art art1'}) : el('span', {className: 'kind'}, icon(clip.kind)),
      el('span', {className: 'words'}, el('b', {text: clip.text}), el('small', {text: clip.note}))),
    el('button', {className: 'round', 'aria-label': clip.pinned ? 'Bỏ ghim' : 'Ghim', 'aria-pressed': clip.pinned}, icon('pin')));
  made.clip = clip;
  return made;
};

let latest = 0;
// Counts the frames from `first` to `last`, for the measurements.
function countFrames(target, what, first, last) {
  let times = null;
  const step = now => { if (times) { times.push(now); requestAnimationFrame(step); } };
  target.addEventListener(first, () => { if (!times) { times = []; requestAnimationFrame(step); } });
  target.addEventListener(last, () => {
    const done = times; times = null; // The list of times ends the loop above.
    if (done?.length > 4) ask('frames', {what, count: done.length, seconds: (done.at(-1) - done[0]) / 1000, longest: Math.max(...done.slice(1).map((t, i) => t - done[i])) / 1000});
  });
}
async function search() {
  const mine = ++latest, clips = await ask('list', {query: $('#query').value});
  if (mine === latest) { $('#list').replaceChildren(...clips.map(row)); document.documentElement.scrollTop = 0; $('.view').scrollTop = 0; open(clips[0]); }
}
function open(clip) {
  if (!clip) return;
  $('.peek .full').textContent = clip.text; $('.peek small').textContent = clip.note;
}
function buildWindow({rail, actions}) {
  const nav = $('.rail'), segment = $('.seg');
  nav.style.setProperty('--at', 1); segment.style.setProperty('--n', 2); segment.style.setProperty('--at', 0);
  rail.forEach(([name, text], at) => {
    const button = el('button', at === 1 ? {'aria-current': 'page'} : {}, icon(name), el('span', {text}));
    button.onclick = () => { nav.style.setProperty('--at', at); nav.querySelectorAll('button').forEach(b => b === button ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')); };
    nav.append(button);
  });
  $('.peek').append(el('button', {className: 'btn cta'}, icon('copy'), 'Sao chép'),
    el('div', {className: 'acts'}, ...actions.map(([name, text]) => el('button', name === 'trash' ? {className: 'bad'} : {}, icon(name), text))));
  countFrames($('.drop-h'), 'drop', 'transitionrun', 'transitionend'); countFrames($('.view'), 'scroll', 'scroll', 'scrollend');
  $('#query').oninput = search;
  $('#list').onclick = event => { const clicked = event.target.closest('li'); if (clicked) open(clicked.clip); };
  return search();
}
function buildTray({rail, clips}) {
  $('#list').replaceChildren(...clips.map(row));
  $('.quick').replaceChildren(...[rail[2], rail[3], rail[1], rail[4]].map(([name, text]) => el('button', {}, el('span', {className: 'tile'}, icon(name)), text)));
}
const EVENTS = {
  async behind({picture, dark}) { // The screen below the panel, as bytes. Or none: then Windows draws the glass.
    document.body.dataset.mode = dark ? 'dark' : 'light';
    document.body.classList.toggle('acrylic', !picture);
    if (picture) {
      const url = URL.createObjectURL(new Blob([Uint8Array.from(atob(picture), c => c.charCodeAt(0))], {type: 'image/png'})), image = new Image();
      image.src = url; await image.decode();
      $('.behind').style.backgroundImage = `url(${url})`;
    }
    document.body.classList.remove('enter'); void document.body.offsetWidth; document.body.classList.add('enter');
    ask('ready'); // Not after a frame: a hidden window draws none.
  },
  focus() { $('#query')?.focus(); $('#query')?.select(); },
};
host?.addEventListener('message', ({data}) => {
  if (data.event) return EVENTS[data.event](data);
  waiting.get(data.reply)?.(data.value); waiting.delete(data.reply);
});
document.addEventListener('contextmenu', event => event.preventDefault());
addEventListener('dragover', event => event.preventDefault()); addEventListener('drop', event => event.preventDefault());
if (host) ask('start').then(async start => {
  document.body.dataset.mode = start.dark ? 'dark' : 'light';
  if ($('.rail')) { await buildWindow(start); EVENTS.focus(); } else buildTray(start);
  await document.fonts.ready;
  requestAnimationFrame(() => requestAnimationFrame(() => ask('drawn')));
  if (start.probe && $('.rail')) setTimeout(async () => ask('probe', {probe: await probe()}), 1500);
});
// What an attack would try. Every answer has to be "no".
async function probe() {
  const result = {};
  try { document.createElement('div').innerHTML = '<b>x</b>'; result.markup = 'yes'; } catch { result.markup = 'no'; }
  try { (0, eval)('1'); result.eval = 'yes'; } catch { result.eval = 'no'; }
  try { await fetch('https://example.com/'); result.fetch = 'yes'; } catch { result.fetch = 'no'; }
  result.popup = window.open('https://example.com/') ? 'yes' : 'no';
  location.href = 'https://example.com/';
  await new Promise(done => setTimeout(done, 1000));
  result.leave = 'no'; // Otherwise this line is never reached.
  return result;
}
