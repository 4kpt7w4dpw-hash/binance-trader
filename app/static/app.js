import { curveChart, digits, fmt, when } from './chart.js';
import { ChartGrid, LAYOUTS } from './grid.js';

const $ = id => document.getElementById(id);
const MODES = { paper: 'Giả lập', testnet: 'Testnet', live: 'Tiền thật' };
const TIER = { strong: 'Mạnh', extreme: 'Cực mạnh' }, NORMAL = 'Thường';
let meta, state, market, symbol, starting = false;

function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k.includes('-') || k === 'role' ? el.setAttribute(k, v) : el[k] = v;
  el.append(...kids.filter(k => k != null));
  return el;
}
const sign = v => v > 0 ? 'up' : v < 0 ? 'down' : '';
const money = v => v == null ? '–' : (v > 0 ? '+' : '') + fmt(v);
const sideName = s => s > 0 ? 'LONG' : 'SHORT';
const price = v => v == null ? '–' : fmt(v, digits(v));

async function api(path, method = 'GET', body) {
  let r;
  try {
    r = await fetch('/api' + path, { method, headers: { 'X-Bot': '1', 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
  } catch { throw new Error('Mất kết nối tới bot. Kiểm tra cửa sổ Terminal đang chạy bot.'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Lỗi ${r.status}`);
  return data;
}

let toastTimer;
function toast(msg) {
  $('toast').textContent = msg; $('toast').hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, 6000);
}

// Chạy một thao tác, khóa nút trong lúc chờ, báo lỗi nếu có.
async function act(button, fn) {
  button.disabled = true;
  try { await fn(); } catch (e) { toast(e.message); } finally { button.disabled = false; await refresh(); }
}

function ask({ title, text, ok, typed = false }) {
  $('c-title').textContent = title; $('c-text').textContent = text; $('c-ok').textContent = ok;
  $('c-label').hidden = !typed; $('c-input').value = ''; $('c-ok').disabled = typed;
  $('c-input').oninput = () => { $('c-ok').disabled = typed && $('c-input').value !== 'LIVE'; };
  $('confirm').returnValue = 'cancel'; $('confirm').showModal();
  return new Promise(done => $('confirm').addEventListener('close', () => done($('confirm').returnValue === 'ok' ? $('c-input').value || true : null), { once: true }));
}

/* ---- biểu đồ ---- */
const AVERAGE_COLORS = { fast: '#ffa726', slow: '#27c6da', trend: '#ec407a' };
let layout = Number(localStorage.getItem('layout')), lastGrid = 6;
if (!LAYOUTS[layout]) layout = 0; // chưa chọn: tự lấy lưới vừa đủ số coin đang theo dõi

const grid = new ChartGrid($('charts'), {
  load: s => api('/candles?symbol=' + encodeURIComponent(s)),
  onPick: s => { symbol = s; setLayout(layout === 1 ? lastGrid : 1); },
  onLive: on => { $('live').textContent = on ? 'Trực tiếp' : 'Đang kết nối giá trực tiếp…'; $('live').className = 'status' + (on ? ' on' : ''); },
});

// Vẽ đúng các đường EMA mà chiến lược dùng; chiến lược không dùng EMA thì vẽ EMA 9/21 để tham khảo.
function averages() {
  const p = state.config.params, own = 'fast' in p ? p : { fast: 9, slow: 21, trend: p.trend };
  return Object.keys(AVERAGE_COLORS).filter(k => own[k] > 0).map(k => ({ period: own[k], color: AVERAGE_COLORS[k] }));
}

function setLayout(n) {
  layout = n;
  if (n > 1) lastGrid = n;
  localStorage.setItem('layout', n);
  renderSymbols(); loadCharts().catch(e => toast(e.message));
}

function loadCharts() {
  const c = state.config;
  return grid.update({
    mode: c.mode, interval: c.interval, strategy: c.strategy + JSON.stringify(c.params), symbols: state.symbols,
    positions: state.positions, rows: new Map((market?.rows ?? []).map(r => [r.symbol, r])), averages: averages(),
  }, layout, symbol);
}

function renderSymbols() {
  const list = [...new Set([...state.symbols, ...state.positions.map(p => p.symbol)])];
  if (!layout) layout = Object.keys(LAYOUTS).map(Number).find(n => n > 1 && n >= list.length) ?? 50;
  if (layout > 1) lastGrid = layout;
  if (!list.includes(symbol)) symbol = list[0];
  if (!$('bt-symbol').value && symbol) $('bt-symbol').value = symbol;
  $('layouts').replaceChildren(...Object.keys(LAYOUTS).map(n => h('button', {
    type: 'button', 'aria-pressed': String(Number(n) === layout), 'aria-label': `Xem ${n} chart`, textContent: n, onclick: () => setLayout(Number(n)),
  })));
  $('legend').replaceChildren(...averages().map(a => {
    const line = h('i'); line.style.background = a.color;
    return h('span', {}, line, 'EMA ' + a.period);
  }));
  $('symbols').hidden = layout !== 1;
  $('symbols').replaceChildren(...list.map(s => h('button', {
    type: 'button', 'aria-pressed': String(s === symbol), textContent: s, onclick: () => { symbol = s; setLayout(1); },
  })));
}

const UNIT = { m: 60, h: 3600, d: 86400 };
setInterval(() => {
  if (!state) return;
  const iv = state.config.interval, size = parseInt(iv) * UNIT[iv.at(-1)], left = Math.ceil(size - Date.now() / 1000 % size);
  const pad = n => String(n).padStart(2, '0'), hours = Math.floor(left / 3600);
  $('countdown').textContent = `Nến ${iv} đóng sau ${hours ? hours + ':' : ''}${pad(Math.floor(left / 60) % 60)}:${pad(left % 60)}`;
}, 1000);

/* ---- bảng ---- */
function table(cols, rows, empty) {
  if (!rows.length) return h('p', { className: 'empty', textContent: empty });
  return h('table', {},
    h('thead', {}, h('tr', {}, ...cols.map(c => h('th', { className: c.num ? 'num' : '', textContent: c.name })))),
    h('tbody', {}, ...rows.map(r => h('tr', {}, ...cols.map(c => {
      const v = c.get(r);
      return h('td', { className: [c.num ? 'num' : '', c.cls?.(r) || ''].join(' ').trim() }, v instanceof Node ? v : String(v));
    })))));
}

const tradeCols = [
  { name: 'Đóng lúc', get: t => when(t.closed_at) },
  { name: 'Chiều', get: t => sideName(t.side), cls: t => sign(t.side) },
  { name: 'Giá vào', num: 1, get: t => price(t.entry) },
  { name: 'Giá thoát', num: 1, get: t => price(t.exit) },
  { name: 'Lãi/lỗ (USDT)', num: 1, get: t => money(t.pnl), cls: t => sign(t.pnl) },
  { name: 'Lý do', get: t => t.reason },
];

function renderTables() {
  // Không vẽ lại khi người dùng đang bấm hoặc focus vào nút trong bảng.
  if (!$('positions').contains(document.activeElement)) $('positions').replaceChildren(table([
    { name: 'Cặp', get: p => p.symbol },
    { name: 'Chiều', get: p => `${sideName(p.side)} ${p.leverage}x`, cls: p => sign(p.side) },
    { name: 'Khối lượng', num: 1, get: p => p.qty.toLocaleString('vi-VN', { maximumFractionDigits: 8 }) },
    { name: 'Giá vào', num: 1, get: p => price(p.entry) },
    { name: 'Giá hiện tại', num: 1, get: p => price(p.price) },
    { name: 'Cắt lỗ', num: 1, get: p => price(p.sl) },
    ...(state.positions.some(p => p.tp) ? [{ name: 'Chốt lời', num: 1, get: p => price(p.tp) }] : []),
    ...(state.positions.some(p => p.arm) ? [{ name: 'Khóa lãi từ', num: 1, get: p => price(p.arm) }] : []),
    ...(state.positions.some(p => p.trail) ? [{ name: 'Dừng theo giá', num: 1, get: p => p.trail ? 'lùi ' + fmt(p.trail, 1) + '%' : '–' }] : []),
    { name: 'Lãi/lỗ tạm tính', num: 1, get: p => p.status === 'opening' ? 'Đang xác nhận' : money(p.unrealized), cls: p => sign(p.unrealized) },
    { name: '', get: p => h('button', {
      type: 'button', className: 'danger small', textContent: 'Đóng',
      onclick: async e => {
        const b = e.currentTarget;
        if (await ask({ title: `Đóng vị thế ${p.symbol}?`, text: `Đóng ${sideName(p.side)} ${p.symbol} theo giá thị trường (${MODES[state.config.mode].toLowerCase()}).`, ok: 'Đóng vị thế' }))
          await act(b, () => api('/close/' + p.id, 'POST'));
        b.blur();
      },
    }) },
  ], state.positions, state.running ? 'Chưa có vị thế. Bot đang chờ tín hiệu ở nến đóng tiếp theo.' : 'Chưa có vị thế. Bấm Bắt đầu để bot chờ tín hiệu.'));
  $('history-table').replaceChildren(table([{ name: 'Cặp', get: t => t.symbol }, ...tradeCols], state.history, 'Chưa có lệnh nào đã đóng ở chế độ này.'));
  $('logs').replaceChildren(table([
    { name: 'Thời gian', get: l => new Date(l.time).toLocaleString('vi-VN') },
    { name: 'Nội dung', get: l => l.msg, cls: l => 'msg ' + l.level },
  ], state.logs, 'Chưa có nhật ký.'));
}

function renderScan() {
  if (!market || $('scan-table').contains(document.activeElement)) return;
  const want = $('scan-tier').value, watching = new Set(state.symbols);
  const live = market.rows.some(r => r.speed != null);
  const rows = (live ? [...market.rows].sort((a, b) => (b.speed ?? 0) - (a.speed ?? 0)) : market.rows).filter(r => (!want || r.tier === want) && (!$('scan-ok').checked || !r.rejection));
  $('scan-note').textContent = market.time ? `${rows.length} coin trong ${market.total} hợp đồng, quét lúc ${new Date(market.time).toLocaleTimeString('vi-VN')}, mỗi ${live ? '1 phút' : '5 phút'} một lần` : 'Đang quét thị trường…';
  $('scan-table').replaceChildren(table([
    { name: 'Coin', get: r => r.symbol },
    { name: 'Mức', get: r => h('span', { className: 'tier ' + (r.tier ?? ''), textContent: TIER[r.tier] ?? NORMAL }) },
    ...(live ? [
      { name: 'Dao động mỗi phút', num: 1, get: r => r.speed == null ? '–' : fmt(r.speed, 2) + '%' },
      { name: '15 phút qua', num: 1, get: r => r.move15 == null ? '–' : (r.move15 > 0 ? '+' : '') + fmt(r.move15, 1) + '%', cls: r => sign(r.move15) },
    ] : []),
    { name: 'Biên độ 24h', num: 1, get: r => fmt(r.range, 1) + '%' },
    { name: 'Thay đổi 24h', num: 1, get: r => (r.change > 0 ? '+' : '') + fmt(r.change, 1) + '%', cls: r => sign(r.change) },
    { name: 'Khối lượng (triệu)', num: 1, get: r => fmt(r.volume_m, 0) },
    { name: 'Spread', num: 1, get: r => fmt(r.spread, 3) + '%' },
    { name: 'Funding', num: 1, get: r => fmt(r.funding, 3) + '%' },
    { name: '', get: r => watching.has(r.symbol) ? 'Đang theo dõi' : r.rejection || '' },
  ], rows, market.time ? 'Hiện không có coin nào đạt điều kiện.' : 'Đang quét thị trường…'));
}
$('scan-tier').onchange = $('scan-ok').onchange = renderScan;

function renderTop() {
  const { config: c, running } = state;
  const locked = running ? 'Dừng bot để đổi chế độ' : state.positions.length ? 'Đóng hết vị thế để đổi chế độ' : '';
  if (document.activeElement !== $('mode')) $('mode').value = c.mode;
  $('mode').disabled = !!locked; $('mode').title = locked; $('mode').className = c.mode;
  if (document.activeElement !== $('style')) $('style').value = c.sl_atr === meta.presets.many.config.sl_atr ? 'many' : 'extreme';
  $('style').disabled = running;
  $('style').title = running ? 'Dừng bot để đổi kiểu chơi' : '';
  $('reset').hidden = c.mode !== 'paper' || !state.history.length; $('reset').disabled = running;
  const s = meta.strategies[c.strategy];
  $('plan').textContent = `${s.name}, khung ${c.interval}, ${c.leverage}x`;
  $('status').textContent = !running ? 'Đang dừng' : state.daily_limit_hit ? 'Đang chạy, tạm ngưng vào lệnh vì chạm giới hạn lỗ ngày' : 'Đang chạy';
  $('status').className = 'status' + (running ? ' on' : '');
  if (!starting) { $('toggle').disabled = false; $('toggle').textContent = running ? 'Dừng' : 'Bắt đầu'; $('toggle').className = running ? '' : 'primary'; }
  const recent = state.gap && Date.now() - state.gap.to < 3600_000;
  const gap = recent ? `Bot bị gián đoạn từ ${when(state.gap.from)} đến ${when(state.gap.to)}, có thể do máy ngủ. Hãy cắm sạc và mở nắp máy khi chạy bot.` : '';
  $('error').textContent = [state.error, gap].filter(Boolean).join(' · '); $('error').hidden = !$('error').textContent;
  const fig = (name, value, cls = '', note = '') => h('div', {}, h('dt', { textContent: name }), h('dd', { className: cls }, value, note && h('small', { textContent: ' ' + note })));
  $('figures').replaceChildren(
    fig('Vốn hiện tại', fmt(state.equity), '', 'USDT'),
    fig('Lãi/lỗ hôm nay (UTC)', money(state.daily_pnl), sign(state.daily_pnl)),
    fig('Tổng lãi/lỗ đã chốt', money(state.total_pnl), sign(state.total_pnl)),
    fig('Tỷ lệ thắng', state.trades ? fmt(100 * state.wins / state.trades, 0) + '%' : '–', '', `${state.trades} lệnh`),
    fig('Vị thế đang mở', String(state.positions.length), '', `/ ${c.max_positions}`));
}

let loading = false;
async function refresh() {
  if (loading) return;
  loading = true;
  try { [state, market] = await Promise.all([api('/state'), api('/scan')]); renderTop(); renderScan(); renderSymbols(); renderTables(); await loadCharts(); }
  catch (e) { $('error').hidden = false; $('error').textContent = e.message; }
  finally { loading = false; }
}

/* ---- chế độ ---- */
$('mode').onchange = () => act($('mode'), async () => {
  const mode = $('mode').value;
  $('mode').blur();
  await api('/config', 'PUT', { mode });
  toast('Đã chuyển sang chế độ ' + MODES[mode]);
});
$('style').onchange = () => act($('style'), async () => {
  const style = $('style').value, name = $('style').selectedOptions[0].textContent;
  $('style').blur();
  await api('/config', 'PUT', meta.presets[style].config);
  toast('Đã chuyển sang kiểu ' + name);
});
$('reset').onclick = async e => {
  const b = e.currentTarget;
  if (await ask({ title: 'Xóa lịch sử giả lập?', text: 'Mọi vị thế và lệnh giả lập sẽ bị xóa, vốn quay về mức ban đầu. Không thể hoàn tác.', ok: 'Xóa lịch sử' }))
    act(b, () => api('/paper/reset', 'POST'));
};

/* ---- nút chính ---- */
$('toggle').onclick = async () => {
  if (state.running) return act($('toggle'), () => api('/stop', 'POST'));
  let confirm = '';
  if (state.config.mode === 'live') {
    confirm = await ask({ title: 'Chạy bằng tiền thật?', typed: true, ok: 'Bắt đầu giao dịch',
      text: `Bot sẽ tự đặt lệnh trên tài khoản Binance thật: ${state.symbols.join(', ') || 'chưa có cặp nào'}${state.config.auto_symbols ? ` (bot tự đổi tối đa ${state.config.auto_count} coin biến động liên tục)` : ''}, đòn bẩy ${state.config.leverage}x, tối đa ${state.config.max_positions} vị thế cùng lúc, rủi ro ${fmt(state.config.risk_pct, 1)}% vốn mỗi lệnh, ngừng mở lệnh khi lỗ ${fmt(state.config.max_daily_loss_pct, 0)}% trong ngày. Bạn có thể mất toàn bộ số tiền ký quỹ.` });
    if (!confirm) return;
  }
  starting = true;
  await act($('toggle'), () => api('/start', 'POST', { confirm }));
  starting = false; renderTop();
};
$('panic').onclick = async () => {
  const n = state?.positions.length ?? 0;
  if (await ask({ title: 'Dừng khẩn cấp?', text: `Dừng bot và đóng ${n} vị thế của bot theo giá thị trường.`, ok: 'Dừng và đóng hết' }))
    act($('panic'), async () => {
      const { errors } = await api('/panic', 'POST');
      toast(errors.length ? 'Chưa đóng được hết, bot sẽ tự thử lại: ' + errors.join('; ') : 'Đã dừng bot và đóng mọi vị thế của bot');
    });
};

$('views').onclick = e => {
  const v = e.target.dataset.view;
  if (!v) return;
  for (const b of $('views').children) { b.setAttribute('aria-selected', String(b === e.target)); $(b.dataset.view).hidden = b !== e.target; }
};

/* ---- backtest ---- */
$('bt-form').onsubmit = async e => {
  e.preventDefault();
  const b = e.submitter; b.disabled = true; b.textContent = 'Đang chạy…';
  try {
    const r = await api('/backtest', 'POST', { symbol: $('bt-symbol').value, bars: Number($('bt-bars').value) });
    const stat = (n, v, cls = '') => h('div', {}, h('dt', { textContent: n }), h('dd', { className: cls, textContent: v }));
    const pct = v => (v > 0 ? '+' : '') + fmt(v, 1) + '%';
    const canvas = h('canvas', { id: 'curve', 'aria-label': 'Vốn theo thời gian' });
    $('bt-result').replaceChildren(
      h('dl', { className: 'bt-stats' },
        stat('Lợi nhuận', pct(r.return_pct), sign(r.return_pct)), stat('Mua và giữ', pct(r.hold_pct), sign(r.hold_pct)),
        stat('Sụt giảm tối đa', fmt(r.max_drawdown_pct, 1) + '%'), stat('Số lệnh', String(r.trades)),
        stat('Tỷ lệ thắng', r.win_rate == null ? '–' : fmt(r.win_rate, 0) + '%'), stat('Tổng lãi / tổng lỗ', fmt(r.profit_factor))),
      h('p', { className: 'hint', textContent: `${r.symbol} khung ${r.interval}, ${r.bars.toLocaleString('vi-VN')} nến, từ ${new Date(r.from).toLocaleDateString('vi-VN')} đến ${new Date(r.to).toLocaleDateString('vi-VN')}. Đã trừ phí và trượt giá ${fmt(r.slippage_pct, 3)}%, chưa tính funding.`
        + (r.skipped ? ` Bỏ qua ${r.skipped} tín hiệu vì khối lượng quá nhỏ hoặc cắt lỗ quá xa.` : '') + ' Kết quả quá khứ không bảo đảm cho tương lai.' }),
      canvas, table(tradeCols, r.list.slice(0, 200), 'Chiến lược không tạo ra lệnh nào trong giai đoạn này.'));
    curveChart(canvas, r.curve, r.start);
  } catch (err) { toast(err.message); }
  b.disabled = false; b.textContent = 'Chạy backtest';
};

/* ---- khởi động ---- */
async function init() {
  try {
    meta = await api('/meta'); state = await api('/state');
    $('symbol-list').replaceChildren(...meta.symbols.map(s => h('option', { value: s })));
  } catch (e) { $('error').hidden = false; $('error').textContent = e.message; return setTimeout(init, 3000); }
  await refresh();
  setInterval(refresh, 2500);
}
init();
