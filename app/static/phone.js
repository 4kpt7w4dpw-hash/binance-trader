// Giao diện iPhone: xem số liệu, chạy và dừng bot, đóng vị thế, đổi chế độ và API key.
import { CandleChart, digits, fmt, when } from './chart.js';
import { GlowChart } from './glow.js';
import { KlineStream } from './stream.js';

const $ = id => document.getElementById(id);
const MODES = { paper: 'Giả lập', testnet: 'Testnet', live: 'Tiền thật' };
const POLL_MS = 3000;
const EMAS = [{ period: 9, color: '#ffa726' }, { period: 21, color: '#27c6da' }, { period: 200, color: '#ec407a' }];
const compact = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 1 });

// Khóa truy cập nằm sau dấu # của địa chỉ mà app mở.
const fromLink = new URLSearchParams(location.hash.slice(1)).get('k');
if (fromLink) localStorage.setItem('key', fromLink);
const key = fromLink || localStorage.getItem('key') || '';

let state, scan = { rows: [] }, page = 'home', ready = false, symbol = null, cameFrom = 'market', sort = 'speed', log = 'trades', frame = 1;
let base = { candles: [], signals: [] }, loadedAt = 0, okAt = 0, timer = 0;

function h(tag, props = {}, ...kids) {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...kids.filter(k => k != null));
  return el;
}
const sign = v => v > 0 ? 'up' : v < 0 ? 'down' : '';
const signed = (v, d = 2) => v == null ? '–' : (v > 0 ? '+' : '') + fmt(v, d);
const price = v => v == null ? '–' : fmt(v, digits(v));
const short = s => s.replace(/USDT$/, '');
const paint = (el, text, cls = '') => { el.textContent = text; el.className = el.className.replace(/\b(up|down)\b/g, '').trim() + (cls ? ' ' + cls : ''); };
const facts = list => list.map(([name, value, cls = '']) => h('div', {}, h('dt', { textContent: name }), h('dd', { className: cls, textContent: value })));

async function api(path, method = 'GET', body, wait = 8000) {
  let r;
  try { r = await fetch('/api' + path, { method, headers: { 'X-Key': key, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body), signal: AbortSignal.timeout(wait) }); }
  catch { throw new Error('Mất kết nối với bot. Kiểm tra mạng của iPhone và server.'); }
  if (r.status === 401) { unpaired(); throw new Error('Khóa truy cập không đúng'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Lỗi ${r.status}`);
  return data;
}

const native = message => window.webkit?.messageHandlers?.bot?.postMessage(message); // chỉ có trong app iPhone
const calm = matchMedia('(prefers-reduced-motion: reduce)');

function unpaired() {
  $('app').hidden = $('nav').hidden = $('banner').hidden = true; $('unpaired').hidden = false;
  clearTimeout(timer); timer = -1;
  localStorage.removeItem('key');
  native('unpaired'); // app hiện thông báo của app
}

// Hiện một ô nổi trong ms mili giây rồi cho nó trượt đi.
const leaving = new Map();
function pop(el, ms) {
  clearTimeout(leaving.get(el)); el.classList.remove('out'); el.hidden = false;
  leaving.set(el, setTimeout(() => dismiss(el), ms));
}
function dismiss(el) {
  clearTimeout(leaving.get(el)); el.classList.add('out');
  leaving.set(el, setTimeout(() => { el.hidden = true; }, 200));
}
function toast(text) { $('toast').textContent = text; pop($('toast'), 5000); }

/* ---- thông báo và số đếm ---- */
// seen: thông báo mới nhất đã hiện ra. read: thông báo mới nhất đã xem trong danh sách.
const saved = name => { const v = localStorage.getItem(name); return v == null ? null : +v; };
let seen = saved('seen'), read = saved('read') ?? 0;
function remember(newSeen, newRead) {
  if (newSeen === seen && newRead === read) return;
  localStorage.setItem('seen', seen = newSeen); localStorage.setItem('read', read = newRead);
  native({ seen });
}
const unread = () => state.notices.filter(n => n.id > read).length;

function announce() {
  if (document.hidden) return; // app vừa xuống nền: để iPhone báo, đừng tính là đã hiện
  const newest = state.notices[0]?.id ?? 0;
  if (seen == null || newest < seen) return remember(newest, newest); // mới cài, hoặc server đã đổi dữ liệu
  const fresh = state.notices.filter(n => n.id > seen);
  if (!fresh.length) return;
  remember(newest, read);
  if (page === 'history' && log === 'notices') return; // đang xem danh sách rồi
  const [dot, text] = $('notice').children;
  dot.className = fresh[0].kind;
  text.children[0].textContent = fresh.length > 1 ? `${fresh.length} thông báo mới` : fresh[0].title;
  text.children[1].textContent = fresh[0].msg;
  pop($('notice'), 6000);
}

function badge(id, n) {
  const el = $(id), text = n > 99 ? '99+' : String(n);
  if (el.textContent === text) return;
  el.textContent = text; el.hidden = !n;
  if (n && !calm.matches) el.animate([{ transform: 'scale(.4)' }, { transform: 'scale(1.25)' }, { transform: 'scale(1)' }], 280);
}
function badges() {
  badge('n-market', watched().length); badge('n-positions', state.positions.length);
  badge('n-history', unread()); badge('n-bell', unread());
}

// Giá nhảy liên tục nên không dựng lại phần tử: giữ nguyên từng dòng, chỉ ghi vào chỗ thật sự đổi.
function put(el, text, cls) {
  if (el.$text !== text) el.textContent = el.$text = text;
  if (cls != null && el.$cls !== cls) el.className = el.$cls = cls;
}
// Xếp các phần tử có sẵn đúng thứ tự, chỉ động tới phần tử sai chỗ.
function arrange(box, list) {
  list.forEach((el, i) => { if (box.children[i] !== el) box.insertBefore(el, box.children[i] ?? null); });
  while (box.children.length > list.length) box.lastElementChild.remove();
}
// Ghi số mới và chớp màu theo chiều vừa đổi. v là số, text là chữ hiện ra.
function putNumber(el, v, text, cls) {
  const old = el.$value;
  el.$value = v;
  put(el, text, cls);
  if (old != null && v != null && v !== old) el.animate([{ color: v > old ? '#31bd65' : '#eb4b6d' }, {}], 380);
}
let equityNow = null, rolling = 0;
function rollEquity(to) {
  if (to === equityNow) return;
  const from = equityNow, began = performance.now();
  equityNow = to; cancelAnimationFrame(rolling);
  if (from == null || to == null || calm.matches) { $('equity').textContent = fmt(to); return; }
  const step = now => {
    const k = Math.min(Math.max((now - began) / 500, 0), 1);
    $('equity').textContent = fmt(from + (to - from) * (1 - (1 - k) ** 3));
    if (k < 1) rolling = requestAnimationFrame(step);
  };
  rolling = requestAnimationFrame(step);
}

/* ---- khung xương lúc chưa có số liệu ---- */
const bone = (width, height, radius) => { const el = h('i', { className: 'sk' }); Object.assign(el.style, { width, height: height + 'px', borderRadius: radius && radius + 'px' }); return el; };
const row = (...kids) => h('div', { className: 'sk-row' }, ...kids);
const gap = () => h('div', { className: 'sk-gap' });
const item = () => h('div', { className: 'sk-item' }, row(row(bone('110px', 16), bone('64px', 11)), row(bone('78px', 16), bone('46px', 11))));
const items = n => Array.from({ length: n }, item);
const coinBones = () => Array.from({ length: 8 }, () => h('div', { className: 'sk-item' }, row(h('div', { className: 'sk-coin' }, bone('36px', 36, 18), row(bone('84px', 16), bone('60px', 11))), bone('60px', 16), bone('76px', 36))));
const title = text => h('h1', { textContent: text });
const third = height => row(...[1, 2, 3].map(() => bone('32%', height, 10)));
const bones = {
  home: () => [row(bone('150px', 22, 4), bone('80px', 14)), gap(), h('p', { className: 'label', textContent: 'Tổng vốn (USDT)' }), bone('190px', 40), h('div', { className: 'sk-item' }, bone('120px', 13)),
    bone('100%', 200, 10), h('div', { className: 'sk-item' }, bone('100%', 40, 20)), row(bone('49%', 44, 22), bone('49%', 44, 22)), gap(), third(38), gap(), bone('140px', 18), ...items(2)],
  market: () => [title('Thị trường'), h('div', { className: 'sk-item' }, bone('220px', 24)), third(126), gap(), ...coinBones()],
  positions: () => [title('Vị thế'), h('div', { className: 'sk-item' }, bone('160px', 13)), ...[1, 2, 3].flatMap(() => [item(), third(34), h('div', { className: 'sk-item' }, bone('100%', 44, 22))])],
  history: () => [title('Lịch sử'), h('div', { className: 'sk-item' }, bone('260px', 24)), ...items(7)],
  settings: () => [title('Cài đặt'), ...[1, 2, 3].flatMap(() => [gap(), bone('110px', 18), h('div', { className: 'sk-item' }, bone('100%', 52, 10))])],
};

function ask(title, text, ok, typed = false) {
  $('s-label').hidden = !typed; $('s-input').value = ''; $('s-ok').disabled = typed;
  $('s-input').oninput = () => { $('s-ok').disabled = typed && $('s-input').value.trim().toUpperCase() !== 'LIVE'; };
  $('s-title').textContent = title; $('s-text').textContent = text; $('s-ok').textContent = ok;
  $('sheet').returnValue = ''; $('sheet').showModal();
  return new Promise(done => $('sheet').addEventListener('close', () => done($('sheet').returnValue === 'ok'), { once: true }));
}
$('s-ok').onclick = () => $('sheet').close('ok');
$('s-cancel').onclick = () => $('sheet').close('');

/* ---- giá trực tiếp ---- */
let queued = 0;
const touched = new Set(); // các mã có giá mới từ lần vẽ trước
const stream = new KlineStream(s => {
  touched.add(s ?? symbol); // không có mã: trạng thái kết nối vừa đổi
  queued ||= setTimeout(() => { queued = 0; if (ready) render(false); touched.clear(); }, 400);
});
const lastPrice = s => [...(stream.bars.get(s)?.values() ?? [])].at(-1)?.[4] ?? state.prices[s] ?? state.positions.find(p => p.symbol === s)?.price ?? null;

function pnlOf(p) {
  const now = lastPrice(p.symbol);
  const pnl = p.status === 'opening' || now == null ? p.unrealized : (now - p.entry) * p.side * p.qty - (p.entry_fee || 0);
  return { now, pnl, margin: p.entry * p.qty / p.leverage };
}

/* ---- các màn hình ---- */
// Mỗi thẻ vị thế được dựng một lần cho mỗi chỗ hiện (home, list, chart), dựng lại khi thông số lệnh đổi.
const made = new Map(); // chỗ + số vị thế: { sig, id, el, pnl, pct, box, now }
function positionCard(p, place) {
  const busy = closing.has(p.id) || !!p.reason; // reason: bot đã nhận lệnh đóng nhưng sàn chưa đóng xong
  const sig = [p.status, p.side, p.qty, p.entry, p.leverage, p.sl, p.tp, p.arm, busy].join('|'), name = place + p.id;
  let card = made.get(name);
  if (card?.sig !== sig) made.set(name, card = buildCard(p, place === 'home', busy, sig));
  const { now, pnl, margin } = pnlOf(p);
  put(card.box, null, 'pnl ' + sign(pnl));
  putNumber(card.pnl, pnl == null ? null : +pnl.toFixed(2), signed(pnl));
  put(card.pct, pnl == null ? '' : signed(pnl / margin * 100) + '%');
  if (card.now) put(card.now, price(now));
  return card.el;
}
function buildCard(p, brief, busy, sig) {
  const pnl = h('b'), pct = h('span'), box = h('div', {}, pnl, pct);
  box.$text = null; // put() chỉ đổi màu của khung này, không ghi chữ
  const list = brief ? null : h('dl', { className: 'grid3' }, ...facts([
    ['Giá trị (USDT)', fmt(p.entry * p.qty)], ['Ký quỹ (USDT)', fmt(p.entry * p.qty / p.leverage)], ['Mở lúc', when(p.opened_at)],
    ['Giá vào', price(p.entry)], ['Giá hiện tại', ''], ['Cắt lỗ', price(p.sl)],
    ...(p.arm ? [['Khóa lãi từ', price(p.arm)]] : []), ...(p.tp ? [['Chốt lời', price(p.tp)]] : []),
  ]));
  const info = h('button', { className: 'card-open', onclick: () => openChart(p.symbol) },
    h('div', { className: 'card-head' },
      h('div', { className: 'name' }, h('b', { textContent: p.symbol }),
        h('span', { className: 'tag ' + (p.side > 0 ? 'long' : 'short'), textContent: p.side > 0 ? 'Long' : 'Short' }),
        h('span', { className: 'tag', textContent: 'Cô lập' }), h('span', { className: 'tag', textContent: p.leverage + 'x' })), box), list);
  const el = h('div', { className: 'card' }, info,
    brief ? null : h('button', { className: 'pill close', disabled: busy, textContent: busy ? 'Đang đóng…' : 'Đóng vị thế', onclick: () => closePosition(p) }));
  return { sig, id: p.id, el, pnl, pct, box, now: list?.children[4].lastElementChild };
}

const closing = new Set();
async function closePosition(p) {
  const { pnl } = pnlOf(p), side = p.side > 0 ? 'Long' : 'Short';
  if (!await ask(`Đóng ${side} ${p.symbol}?`, `Đóng toàn bộ vị thế theo giá thị trường (${MODES[state.config.mode].toLowerCase()}). Lãi/lỗ hiện tại khoảng ${signed(pnl)} USDT, chưa trừ phí đóng lệnh. Bot vẫn chạy và có thể mở lệnh mới.`, 'Đóng vị thế')) return;
  closing.add(p.id); render();
  try {
    await api('/close/' + p.id, 'POST');
    toast(`Đã gửi lệnh đóng ${p.symbol}`);
  } catch (e) { closing.delete(p.id); toast(e.message); render(); }
  poll();
}

const none = text => h('p', { className: 'empty', textContent: text });
// Hiện các vị thế vào box, hoặc một dòng chữ khi chưa có.
function drawCards(box, place, limit = Infinity) {
  if (state.positions.length) return arrange(box, state.positions.slice(0, limit).map(p => positionCard(p, place)));
  const text = state.running ? 'Chưa có vị thế. Bot đang chờ tín hiệu.' : 'Chưa có vị thế.';
  if (box.textContent !== text) box.replaceChildren(none(text));
}

// % thay đổi hiện tại: bot đo trong 15 phút gần nhất ở mỗi lần quét, ở đây tính tiếp theo giá trực tiếp.
const moveOf = r => r.move15 == null ? null : ((lastPrice(r.symbol) ?? r.price) / r.price * (1 + r.move15 / 100) - 1) * 100;
const percent = v => v == null ? '–' : signed(v) + '%';

// Biểu tượng tròn: chữ cái đầu trên màu riêng của từng mã.
function avatar(name) {
  let hue = 0;
  for (const ch of name) hue = (hue * 31 + ch.codePointAt(0)) % 360;
  const el = h('span', { className: 'avatar', textContent: [...name.replace(/^10+(?=\D)/, '')][0] ?? '?' });
  el.style.background = `hsl(${hue} 55% 38%)`;
  return el;
}

// Các mã đang theo dõi hoặc đang có vị thế, xếp theo kiểu đang chọn.
const ORDER = { speed: (a, b) => (b.speed ?? 0) - (a.speed ?? 0), up: (a, b) => (b.now ?? -1e9) - (a.now ?? -1e9), down: (a, b) => (a.now ?? 1e9) - (b.now ?? 1e9) };
function watched() {
  const watching = new Set([...state.symbols, ...state.positions.map(p => p.symbol)]);
  return scan.rows.filter(r => watching.has(r.symbol)).sort(ORDER[sort]);
}

const coinRows = new Map(); // mã: { el, icon, tag, volume, last, usd, change }
function coinRow(r, held) {
  let c = coinRows.get(r.symbol);
  if (!c) {
    const name = short(r.symbol);
    c = { icon: avatar(name), tag: h('span', { className: 'tag' }), volume: h('small', { className: 'move' }), last: h('span'), usd: h('small', { className: 'move' }), change: h('span') };
    c.el = h('button', { className: 'coin', onclick: () => openChart(r.symbol) }, c.icon,
      h('span', { className: 'who' }, h('span', { className: 'pair' }, h('b', { textContent: name }), h('small', { textContent: '/ USDT' }), c.tag), c.volume),
      h('span', { className: 'num' }, c.last, c.usd), c.change);
    coinRows.set(r.symbol, c);
  }
  const now = lastPrice(r.symbol) ?? r.price, move = moveOf(r);
  if (c.held !== held) { c.icon.classList.toggle('held', c.held = held); c.icon.title = held ? 'Đang có vị thế' : ''; }
  put(c.tag, state.config.leverage + 'x');
  put(c.volume, 'KL ' + compact.format(r.volume_m) + ' triệu');
  putNumber(c.last, now, price(now));
  put(c.usd, '$' + price(now));
  put(c.change, percent(move), 'change ' + sign(move));
  return c.el;
}

/* ---- lãi/lỗ đã chốt theo thời gian ---- */
const RANGES = { 1: '1 ngày qua', 7: '7 ngày qua', 30: '1 tháng qua', 0: 'từ đầu' };
let curve = { key: '', trades: [] }, days = +(localStorage.getItem('days') ?? 7), curveDrawn = '';
const curveTotal = () => glow.points.at(-1)?.value ?? 0;
const glow = new GlowChart($('curve'), p => curveLabel(p ? p.value : curveTotal(), p ? 'tới lúc này' : RANGES[days]));
function curveLabel(sum, note) {
  put($('curve-sum'), signed(sum) + ' USDT', sign(sum)); put($('curve-when'), note);
}
async function loadCurve() {
  const key = state.config.mode + state.trades + '|' + state.history[0]?.id;
  if (key === curve.key) return;
  curve = { key, trades: (await api('/curve')).trades };
  if (page === 'home') drawCurve();
}
function drawCurve() {
  const now = Date.now(), first = curve.trades[0]?.[0];
  $('curve-box').hidden = first == null;
  if (first == null || glow.at != null) return; // đang rê tay thì để yên
  for (const b of $('ranges').children) b.setAttribute('aria-pressed', +b.dataset.days === days);
  const look = curve.key + '|' + days, key = look + '|' + Math.floor(now / 300_000); // cứ 5 phút dời mốc hiện tại một lần
  if (key === curveDrawn) return;
  const animate = !curveDrawn.startsWith(look);
  curveDrawn = key;
  // Mới có ít dữ liệu thì bắt đầu ngay trước lệnh đầu tiên, để đường vẽ không dồn hết về bên phải.
  const from = Math.max(days ? now - days * 86_400_000 : 0, first - (now - first) * .03 - 60_000);
  glow.set(curve.trades.filter(t => t[0] >= from), from, now, animate);
  curveLabel(curveTotal(), RANGES[days]);
}

// full = false: chỉ giá vừa nhảy (nhiều lần mỗi giây). full = true: bot vừa gửi số liệu mới, hoặc vừa mở màn hình.
let historyKey = '';
const screens = {
  home(full) {
    drawCards($('home-positions'), 'home', 4);
    if (!full) return;
    const c = state.config, start = state.equity == null ? null : state.equity - state.daily_pnl;
    $('mode').textContent = MODES[c.mode]; $('mode').className = 'chip ' + c.mode;
    $('style').textContent = `${c.interval} · ${c.leverage}x · tối đa ${c.max_positions} lệnh`;
    $('running').textContent = !state.running ? 'Đang dừng' : state.daily_limit_hit ? 'Tạm ngưng: lỗ chạm mức ngày' : 'Đang chạy';
    $('running').className = 'dot' + (state.running ? ' on' : '');
    rollEquity(state.equity);
    paint($('today'), signed(state.daily_pnl) + (start > 0 ? ` (${signed(state.daily_pnl / start * 100)}%)` : ''), sign(state.daily_pnl));
    $('stop').hidden = !state.running; $('start').hidden = state.running;
    $('stats').replaceChildren(...facts([
      ['Tổng đã chốt', signed(state.total_pnl), sign(state.total_pnl)],
      ['Tỷ lệ thắng', state.trades ? fmt(100 * state.wins / state.trades, 0) + '%' : '–'], ['Số lệnh', String(state.trades)]]));
    $('all-positions').hidden = !state.positions.length;
    drawCurve();
  },
  market(full) {
    const held = new Set(state.positions.map(p => p.symbol)), rows = watched();
    for (const b of $('sorts').children) b.setAttribute('aria-pressed', b.dataset.sort === sort);
    drawTops(rows.slice(0, 3));
    if (!rows.length && !scan.time) { // đang quét: giữ nguyên khung xương để nó không giật lại từ đầu
      if (!$('coins').querySelector('.sk')) $('coins').replaceChildren(...coinBones());
      return;
    }
    if (rows.length) arrange($('coins'), rows.map(r => coinRow(r, held.has(r.symbol))));
    else $('coins').replaceChildren(none('Hiện không có coin nào đạt điều kiện.'));
    if (full && coinRows.size > rows.length) for (const name of coinRows.keys()) if (!rows.some(r => r.symbol === name)) coinRows.delete(name);
  },
  positions() {
    const total = state.positions.reduce((a, p) => a + (pnlOf(p).pnl ?? 0), 0);
    put($('count'), `(${state.positions.length})`);
    put($('open-pnl'), signed(total) + ' USDT', sign(total));
    drawCards($('position-list'), 'list');
  },
  history(full) {
    if (!full) return;
    if (log === 'notices') { remember(seen, Math.max(read, state.notices[0]?.id ?? 0)); badges(); }
    const now = [log, state.config.mode, state.history.length, state.history[0]?.id, state.logs[0]?.id, state.notices[0]?.id].join();
    if (now === historyKey) return;
    historyKey = now;
    for (const b of $('logs-switch').children) b.setAttribute('aria-pressed', b.dataset.log === log);
    const trades = () => state.history.map(t => h('div', { className: 'card' },
      h('div', { className: 'card-head' },
        h('div', { className: 'name' }, h('b', { textContent: t.symbol }), h('span', { className: 'tag ' + (t.side > 0 ? 'long' : 'short'), textContent: t.side > 0 ? 'Long' : 'Short' }), h('span', { className: 'tag', textContent: t.reason })),
        h('div', { className: 'pnl ' + sign(t.pnl) }, h('b', { textContent: signed(t.pnl) }), h('span', { textContent: signed(t.pnl / (t.entry * t.qty / t.leverage) * 100) + '%' }))),
      h('dl', { className: 'grid3' }, ...facts([['Giá vào', price(t.entry)], ['Giá ra', price(t.exit)], ['Đóng lúc', when(t.closed_at)]]))));
    const logs = () => state.logs.map(l => h('div', { className: 'log ' + l.level }, h('p', { textContent: l.msg }), h('time', { textContent: when(l.time) })));
    const news = () => state.notices.map(n => h('div', { className: 'news' }, h('i', { className: n.kind }), h('b', { textContent: n.title }), h('time', { textContent: when(n.time) }), h('p', { textContent: n.msg })));
    const list = { trades, notices: news, logs }[log]();
    $('history-list').replaceChildren(...(list.length ? list : [none('Chưa có gì ở đây.')]));
  },
  settings(full) {
    if (!full) return;
    const c = state.config, locked = state.running ? 'Dừng bot để đổi chế độ hoặc kiểu chơi.' : state.positions.length ? 'Đóng hết vị thế để đổi chế độ.' : '';
    for (const b of $('modes').children) { b.setAttribute('aria-pressed', b.dataset.mode === c.mode); b.disabled = !!locked; }
    for (const b of $('styles').children) { b.setAttribute('aria-pressed', b.dataset.style === state.style); b.disabled = state.running; }
    $('locked').textContent = locked; $('locked').hidden = !locked;
    $('key-state').textContent = state.live_key ? 'Đã lưu key tài khoản thật. Dán key mới nếu muốn thay.' : 'Chưa có key tài khoản thật.';
    $('k-check').hidden = !state.live_key;
  },
  chart(full) {
    if (!full && !touched.has(symbol)) return; // mã khác nhảy giá thì không cần vẽ lại
    const r = scan.rows.find(x => x.symbol === symbol), p = state.positions.find(x => x.symbol === symbol), now = lastPrice(symbol) ?? r?.price;
    $('c-name').textContent = symbol;
    const move = r ? moveOf(r) : null;
    paint($('c-price'), price(now), sign(move));
    $('candles').classList.toggle('sk', !base.candles.length);
    paint($('c-change'), move == null ? '' : `${percent(move)} trong 15 phút`, sign(move));
    $('live').textContent = stream.active ? 'Trực tiếp' : 'Đang kết nối'; $('live').className = 'dot' + (stream.active ? ' on' : '');
    const minute = state.config.interval === '1m';
    if (full) {
      $('c-stats').replaceChildren(...(r ? [['Biên độ 24h', fmt(r.range, 1) + '%'], ['KL 24h', compact.format(r.volume_m) + ' triệu'], ['Funding', fmt(r.funding, 3) + '%']] : [])
        .flatMap(([a, b]) => [h('dt', { textContent: a }), h('dd', { textContent: b })]));
      $('frames').hidden = !minute;
      $('frames').replaceChildren(...[1, 3, 5, 15].map(n => { const b = h('button', { textContent: n + 'p', onclick: () => { frame = n; candles.offset = 0; screens.chart(true); } }); b.setAttribute('aria-pressed', n === frame); return b; }));
    }
    const n = minute ? frame : 1;
    candles.set({
      candles: group(stream.merge(symbol, base.candles), n), signals: n === 1 ? base.signals : [], averages: EMAS,
      lines: p ? [{ price: p.entry, label: p.side > 0 ? 'Vào Long' : 'Vào Short', color: '#d7d7d8' }, { price: p.sl, label: 'Cắt lỗ', color: '#ca3f64', dash: true },
        ...(p.tp ? [{ price: p.tp, label: 'Chốt lời', color: '#25a750', dash: true }] : []), ...(p.arm ? [{ price: p.arm, label: 'Khóa lãi từ', color: '#25a750', dash: true }] : [])] : [],
    });
    arrange($('c-position'), p ? [positionCard(p, 'chart')] : []);
  },
};

// Ba mã đứng đầu theo cách xếp đang chọn, mỗi mã một chart nến nhỏ.
let tops = [];
// Nến đã tải, để mở lại chart là thấy ngay. Mã: { at, candles, signals }
const cache = new Map();
async function fetchCandles(s) {
  const mine = scope, data = { ...await api('/candles?symbol=' + encodeURIComponent(s)), at: Date.now() };
  if (mine !== scope) return data; // vừa đổi chế độ hoặc khung nến
  cache.delete(s); cache.set(s, data);
  if (cache.size > 15) cache.delete(cache.keys().next().value);
  return data;
}
// Tải trước nến của các mã dễ được mở nhất.
function preload() {
  for (const s of new Set([...watched().slice(0, 3).map(r => r.symbol), ...state.positions.slice(0, 4).map(p => p.symbol)])) fetchCandles(s).catch(() => {});
}
function drawTops(rows) {
  const names = rows.map(r => r.symbol);
  if (names.join() !== tops.join()) {
    tops = names;
    $('tops').replaceChildren(...names.map(s => h('button', { className: 'top', onclick: () => openChart(s) },
      h('b', { textContent: short(s) }), h('span', { className: 'now' }), h('span', { className: 'pct' }), h('canvas', { ariaLabel: 'Biểu đồ nến ' + s }))));
    loadTops().catch(() => {}); // lần cập nhật sau sẽ thử lại và báo lỗi nếu có
  }
  rows.forEach((r, i) => {
    const [, now, pct, canvas] = $('tops').children[i].children;
    put(now, price(lastPrice(r.symbol) ?? r.price));
    put(pct, percent(moveOf(r)), 'pct ' + sign(moveOf(r)));
    const rows = stream.merge(r.symbol, cache.get(r.symbol)?.candles ?? []).slice(-36);
    canvas.classList.toggle('sk', !rows.length);
    miniCandles(canvas, rows);
  });
}
async function loadTops() {
  if (page !== 'market') return;
  await Promise.all(tops.filter(s => Date.now() - (cache.get(s)?.at ?? 0) > 10_000).map(fetchCandles));
}
function miniCandles(canvas, rows) {
  const key = rows.length + '|' + rows.at(-1);
  if (canvas.$key === key) return;
  canvas.$w ||= canvas.clientWidth; canvas.$h ||= canvas.clientHeight; // đo một lần, đo lại ở mỗi lần giá nhảy rất tốn
  const w = canvas.$w, height = canvas.$h, r = devicePixelRatio || 1;
  if (!w) return;
  canvas.$key = key;
  canvas.width = w * r; canvas.height = height * r;
  if (!rows.length) return;
  const g = canvas.getContext('2d'), lo = Math.min(...rows.map(c => c[3])), hi = Math.max(...rows.map(c => c[2])), slot = w / rows.length;
  const y = v => 1 + (hi - v) / (hi - lo || 1) * (height - 2);
  g.scale(r, r);
  rows.forEach(([, o, top, low, c], i) => {
    const x = (i + .5) * slot, bw = Math.max(slot - 1, 1);
    g.fillStyle = c >= o ? '#25a750' : '#ca3f64';
    g.fillRect(x - .4, y(top), .8, Math.max(y(low) - y(top), 1));
    g.fillRect(x - bw / 2, y(Math.max(o, c)), bw, Math.max(Math.abs(y(o) - y(c)), 1));
  });
}

// Gộp nến 1 phút thành khung lớn hơn.
function group(rows, n) {
  if (n === 1) return rows;
  const out = [], size = n * 60_000;
  for (const [t, o, hi, lo, c, v] of rows) {
    const start = Math.floor(t / size) * size, last = out.at(-1);
    if (last?.[0] === start) { last[2] = Math.max(last[2], hi); last[3] = Math.min(last[3], lo); last[4] = c; last[5] += v; } else out.push([start, o, hi, lo, c, v]);
  }
  return out;
}

const candles = new CandleChart($('candles'), { count: 60, onHover: c => {
  const d = c && digits(c[4]);
  $('ohlc').textContent = c ? `${when(c[0])}  M ${fmt(c[1], d)}  C ${fmt(c[2], d)}  T ${fmt(c[3], d)}  Đ ${fmt(c[4], d)}` : '';
} });
$('legend').replaceChildren(...EMAS.map(a => { const s = h('span', { textContent: 'EMA' + a.period }); s.style.color = a.color; return s; }));

// Không vẽ lại khi ngón tay đang chạm: phần tử bị thay giữa chừng thì cú bấm sẽ mất.
let pressing = false, waiting = false;
addEventListener('pointerdown', () => { pressing = true; }, true);
for (const type of ['pointerup', 'pointercancel']) addEventListener(type, () => setTimeout(() => {
  pressing = false;
  if (waiting) render();
}, 60), true);

// Mất kết nối với bot được ưu tiên hiện trước, kể cả khi giá trực tiếp từ Binance vẫn đang chạy.
let offline = '';
function notice() {
  const text = offline || state?.error || '';
  $('banner').textContent = text; $('banner').hidden = !text;
  $('app').classList.toggle('stale', !!offline);
}

// iOS bỏ qua cú bấm nếu trang đổi nội dung đúng lúc đó (nó tưởng là đang rê chuột), mà trang này cập nhật giá liên tục.
// Vì vậy tự bấm nút ngay khi nhấc ngón tay, trừ khi đang kéo, giữ lâu hoặc trang đang cuộn.
let touch = null, scrolledAt = 0;
addEventListener('scroll', () => { scrolledAt = Date.now(); }, { passive: true });
addEventListener('touchstart', e => {
  const button = e.target.closest?.('button'), t = e.touches[0];
  touch = button && e.touches.length === 1 && Date.now() - scrolledAt > 80 ? { button, x: t.clientX, y: t.clientY, at: Date.now() } : null;
}, { passive: true, capture: true });
addEventListener('touchmove', e => { const t = e.touches[0]; if (touch && Math.hypot(t.clientX - touch.x, t.clientY - touch.y) > 10) touch = null; }, { passive: true, capture: true });
addEventListener('touchcancel', () => { touch = null; }, true);
addEventListener('touchend', e => {
  const tap = touch; touch = null;
  if (!tap || Date.now() - tap.at > 700) return;
  e.preventDefault(); // không để iOS bấm thêm lần nữa
  tap.button.click();
}, { passive: false, capture: true });

function render(full = true) {
  if (document.hidden) return; // mở lại app thì poll() vẽ lại toàn bộ
  if (pressing) { waiting = true; return; }
  waiting = false;
  screens[page](full);
  if (full) notice();
}

let settling = 0;
function show(next) {
  const from = page;
  page = next;
  for (const name of Object.keys(screens)) $(name).hidden = name !== next || !state;
  $('skeleton').hidden = !!state;
  if (!state) $('skeleton').replaceChildren(...bones[next]());
  for (const b of $('nav').children) b.dataset.page === (next === 'chart' ? cameFrom : next) ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current');
  scrollTo(0, 0);
  if (!state) return;
  screens[next](true);
  move(next === 'chart' ? 'push' : from === 'chart' ? 'back' : 'enter');
}
const MOTIONS = ['enter', 'push', 'back'];
function move(motion) {
  const el = $(page);
  el.classList.remove(...MOTIONS); void el.offsetWidth; el.classList.add(motion);
  clearTimeout(settling); settling = setTimeout(() => el.classList.remove(...MOTIONS), 430);
}
function openChart(s) {
  if (page !== 'chart') cameFrom = page;
  const kept = cache.get(s), usable = kept && Date.now() - kept.at < 120_000;
  symbol = s; base = usable ? kept : { candles: [], signals: [] }; loadedAt = usable ? kept.at : 0; candles.offset = 0;
  show('chart');
  loadCandles().then(render, () => {}); // lần cập nhật sau sẽ thử lại và báo lỗi nếu có
}

async function loadCandles() {
  if (page !== 'chart' || base.candles.length && stream.active && Date.now() - loadedAt < 10_000) return;
  const want = symbol, data = await fetchCandles(want);
  if (want === symbol) { base = data; loadedAt = Date.now(); }
}

let busy = false, scope = '';
async function poll() {
  if (timer === -1 || busy) return;
  clearTimeout(timer); busy = true;
  try {
    [state, scan] = await Promise.all([api('/state'), api('/scan'), loadCandles(), loadTops()]);
    okAt = Date.now(); offline = '';
    const now = state.config.mode + state.config.interval;
    if (now !== scope) { scope = now; cache.clear(); }
    stream.watch(state.config.mode, [...new Set([...state.symbols, ...state.positions.map(p => p.symbol)])], state.config.interval);
    for (const r of scan.rows) r.now = moveOf(r); // dùng để xếp thứ tự, chỉ đổi mỗi lần tải để danh sách không nhảy liên tục
    const open = new Set(state.positions.map(p => p.id));
    for (const [name, card] of made) if (!open.has(card.id)) made.delete(name);
    announce(); badges();
    loadCurve().catch(() => {}); // lần cập nhật sau sẽ thử lại
    if (ready) render(); else { ready = true; show(page); notice(); preload(); }
  } catch (e) {
    if (timer !== -1) { offline = e.message + (okAt ? ` Số liệu lúc ${new Date(okAt).toLocaleTimeString('vi-VN')}.` : ''); notice(); }
  } finally { busy = false; }
  if (timer !== -1 && !document.hidden) timer = setTimeout(poll, POLL_MS);
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });

/* ---- thao tác ---- */
$('nav').onclick = e => { const b = e.target.closest('button'); if (b) show(b.dataset.page); };
$('back').onclick = () => show(cameFrom);
$('bell').onclick = $('notice').onclick = () => { if (!state) return; log = 'notices'; dismiss($('notice')); show('history'); };
$('all-positions').onclick = () => show('positions');
$('ranges').onclick = e => { if (e.target.dataset.days) { localStorage.setItem('days', days = +e.target.dataset.days); drawCurve(); } };
$('sorts').onclick = e => { if (e.target.dataset.sort) { sort = e.target.dataset.sort; screens.market(true); } };
$('logs-switch').onclick = e => { if (e.target.dataset.log) { log = e.target.dataset.log; screens.history(true); } };

async function act(button, path, done) {
  button.disabled = true;
  try { const r = await api(path, 'POST'); toast(done(r)); } catch (e) { toast(e.message); } finally { button.disabled = false; poll(); }
}
$('stop').onclick = async () => {
  if (await ask('Dừng bot?', 'Bot ngừng mở lệnh mới. Vị thế đang mở vẫn được theo dõi cắt lỗ và khóa lãi. ', 'Dừng bot'))
    act($('stop'), '/stop', () => 'Đã dừng bot');
};
$('panic').onclick = async () => {
  const n = state.positions.length;
  if (await ask('Dừng khẩn cấp?', `Dừng bot và đóng ${n} vị thế của bot theo giá thị trường (${MODES[state.config.mode].toLowerCase()}). Không thể hoàn tác.`, 'Dừng và đóng hết'))
    act($('panic'), '/panic', r => r.errors.length ? 'Chưa đóng được hết, bot sẽ tự thử lại: ' + r.errors.join('; ') : 'Đã dừng bot và đóng mọi vị thế của bot');
};

/* ---- chạy bot, chế độ, API key ---- */
const liveWarning = c => `Bot sẽ tự đặt lệnh bằng tiền thật trên tài khoản Binance của bạn: đòn bẩy ${c.leverage}x, tối đa ${c.max_positions} vị thế, rủi ro ${fmt(c.risk_pct, 1)}% vốn mỗi lệnh, ngừng mở lệnh khi lỗ ${fmt(c.max_daily_loss_pct, 0)}% trong ngày. Bạn có thể mất toàn bộ số tiền ký quỹ.`;
async function run(button, job) {
  button.disabled = true;
  try { await job(); } catch (e) { toast(e.message); } finally { button.disabled = false; await poll(); }
}
$('start').onclick = async () => {
  const live = state.config.mode === 'live';
  if (live && !await ask('Chạy bằng tiền thật?', liveWarning(state.config), 'Bắt đầu giao dịch', true)) return;
  run($('start'), async () => { await api('/start', 'POST', { confirm: live ? 'LIVE' : '' }, 30_000); toast('Bot đang chạy'); });
};
// Một nút làm trọn: dừng bản giả lập, chuyển chế độ, rồi bắt đầu.
$('k-live').onclick = async () => {
  const fake = state.config.mode === 'paper' ? state.positions.length : 0;
  if (!await ask('Chạy bằng tiền thật?', liveWarning(state.config) + (fake ? ` ${fake} vị thế giả lập sẽ được đóng.` : ''), 'Bắt đầu giao dịch', true)) return;
  run($('k-live'), async () => {
    if (state.config.mode !== 'live') {
      if (state.running || fake) await api('/panic', 'POST', undefined, 30_000);
      await api('/settings', 'PUT', { mode: 'live' }, 30_000);
    }
    await api('/start', 'POST', { confirm: 'LIVE' }, 30_000);
    $('k-live').hidden = true; toast('Bot đang chạy bằng tiền thật'); show('home');
  });
};
$('modes').onclick = e => { const mode = e.target.dataset.mode; if (mode && mode !== state.config.mode) run(e.target, () => api('/settings', 'PUT', { mode }, 30_000)); };
$('styles').onclick = e => { const style = e.target.dataset.style; if (style && style !== state.style) run(e.target, () => api('/settings', 'PUT', { style }, 30_000)); };

function showResults({ results }) {
  $('k-results').replaceChildren(...results.map(([ok, text]) => h('li', { className: ok ? '' : 'bad', textContent: text })));
  // Không giới hạn IP thì vẫn chạy được, các mục khác bắt buộc phải đạt.
  $('k-live').hidden = !results.every(([ok, text]) => ok || text === 'Có giới hạn theo IP') || state.running && state.config.mode === 'live';
  $('k-results').scrollIntoView({ block: 'center', behavior: 'smooth' });
}
$('key-form').onsubmit = e => {
  e.preventDefault();
  $('k-key').blur(); $('k-secret').blur(); $('k-results').replaceChildren(); $('k-live').hidden = true;
  run(e.submitter ?? $('key-form').querySelector('button'), async () => {
    showResults(await api('/keys', 'PUT', { key: $('k-key').value.trim(), secret: $('k-secret').value.trim() }, 40_000));
    $('k-key').value = $('k-secret').value = ''; toast('Đã lưu key trên server');
  });
};
$('k-check').onclick = () => run($('k-check'), async () => showResults(await api('/keys/check', 'POST', undefined, 40_000)));

if (key) { show('home'); poll(); } else unpaired();
const splash = $('splash');
if (window.nativeSplash || !key) {
  splash.remove();
} else {
  // Tính từ lúc logo bắt đầu chạy để mạng chậm không cắt mất đoạn hiện dần.
  const sweep = splash.querySelector('img').getAnimations()[0];
  const elapsed = sweep ? (sweep.currentTime ?? 0) : performance.now();
  setTimeout(() => {
    splash.classList.add('out');
    setTimeout(() => splash.remove(), 400);
    if (ready) move('enter');
  }, Math.max(1800 - elapsed, 0));
}
