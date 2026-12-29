// Lưới nhiều chart: mỗi ô một mã, có giá, thay đổi và vị thế ngay trên đầu ô.
import { CandleChart, digits, fmt, when } from './chart.js';
import { KlineStream } from './stream.js';

export const LAYOUTS = { 1: 1, 4: 2, 6: 3, 9: 3, 12: 4, 24: 6, 50: 8 }; // số chart: số cột tối đa
const RELOAD_MS = 10_000;
const cls = v => v > 0 ? 'up' : v < 0 ? 'down' : '';
const signed = (v, d) => (v > 0 ? '+' : '') + fmt(v, d);
const el = (tag, className, textContent = '') => Object.assign(document.createElement(tag), { className, textContent });

class Cell {
  constructor(symbol, small, onPick) {
    Object.assign(this, { symbol, small, loadedAt: 0, base: { candles: [], signals: [] } });
    this.root = el('section', 'cell');
    const head = el('div', 'cell-head'), name = el('button', 'cell-name', small ? symbol.replace(/USDT$/, '') : symbol);
    name.type = 'button';
    name.title = small ? `Phóng to ${symbol}` : 'Quay lại lưới';
    name.onclick = () => onPick(symbol);
    this.price = el('span', 'cell-price'); this.info = el('p', 'cell-info'); this.badge = el('span', 'cell-badge');
    head.append(name, this.price, this.badge);
    this.readout = el('p', 'readout'); this.readout.hidden = small;
    this.canvas = document.createElement('canvas');
    this.canvas.setAttribute('aria-label', 'Biểu đồ nến ' + symbol);
    this.root.append(head, this.info, this.readout, this.canvas);
    this.chart = new CandleChart(this.canvas, { small, onHover: c => this.showBar(c) });
  }

  showBar(c) {
    if (this.small) return;
    const d = c && digits(c[4]);
    this.readout.textContent = c ? `${when(c[0])}  Mở ${fmt(c[1], d)}  Cao ${fmt(c[2], d)}  Thấp ${fmt(c[3], d)}  Đóng ${fmt(c[4], d)}  Khối lượng ${fmt(c[5], 0)}` : '';
  }

  render(stream, { position: p, row, averages }) {
    const candles = stream.merge(this.symbol, this.base.candles), last = candles.at(-1)?.[4];
    const lines = p ? [
      { price: p.entry, label: `Vào ${p.side > 0 ? 'LONG' : 'SHORT'}`, color: '#d7d7d8' },
      { price: p.sl, label: 'Cắt lỗ', color: '#ca3f64', dash: true },
      ...(p.tp ? [{ price: p.tp, label: 'Chốt lời', color: '#26a550', dash: true }] : []),
      ...(p.arm ? [{ price: p.arm, label: 'Khóa lãi từ', color: '#26a550', dash: true }] : []),
    ] : [];
    this.chart.set({ candles, signals: this.base.signals, lines, averages });
    this.price.textContent = last == null ? '' : fmt(last, digits(last));
    this.info.replaceChildren(...(row ? [
      el('span', cls(row.change), signed(row.change, 1) + '%'), ' 24h',
      ...(row.move15 == null ? [] : [' · ', el('span', cls(row.move15), signed(row.move15, 1) + '%'), ' 15p']),
    ] : []));
    this.root.classList.toggle('held', !!p);
    this.badge.hidden = !p;
    if (p) {
      const pnl = p.status === 'opening' || last == null ? p.unrealized : (last - p.entry) * p.side * p.qty - (p.entry_fee || 0);
      this.badge.className = 'cell-badge ' + cls(pnl);
      this.badge.textContent = `${p.side > 0 ? 'LONG' : 'SHORT'} ${this.small ? '' : p.leverage + 'x '}${pnl == null ? '' : signed(pnl, 2)}`;
    }
  }

  destroy() { this.chart.destroy(); this.root.remove(); }
}

export class ChartGrid {
  constructor(root, { load, onPick, onLive }) {
    Object.assign(this, { root, load, onPick, onLive, cells: new Map(), order: [], context: null, key: '' });
    this.stream = new KlineStream(symbol => {
      if (symbol) this.renderCell(this.cells.get(symbol));
      this.onLive(this.stream.active);
    });
  }

  // Giữ nguyên vị trí các ô đang có để chart không nhảy lung tung khi danh sách coin đổi thứ hạng.
  arrange(symbols, held, count) {
    const pool = [...new Set([...held, ...symbols])], keep = this.order.filter(s => pool.includes(s)).slice(0, count);
    for (const s of pool) if (keep.length < count && !keep.includes(s)) keep.push(s);
    // Mã đang có vị thế luôn được hiện, thế chỗ ô cuối cùng không có vị thế.
    for (const s of held) {
      const i = keep.includes(s) ? -1 : keep.findLastIndex(k => !held.includes(k));
      if (i >= 0) keep[i] = s;
    }
    return keep;
  }

  // context: { mode, interval, strategy, symbols, positions, rows, averages }
  async update(context, count, focus) {
    this.context = context;
    const key = [context.mode, context.interval, context.strategy, count === 1].join('|');
    if (key !== this.key) { this.clear(); this.key = key; }
    this.order = count === 1 ? [focus].filter(Boolean) : this.arrange(context.symbols, context.positions.map(p => p.symbol), count);
    for (const [s, cell] of this.cells) if (!this.order.includes(s)) { cell.destroy(); this.cells.delete(s); }
    this.order.forEach((s, i) => {
      if (!this.cells.has(s)) this.cells.set(s, new Cell(s, count > 1, this.onPick));
      const node = this.cells.get(s).root;
      if (this.root.children[i] !== node) this.root.insertBefore(node, this.root.children[i] || null);
    });
    this.root.style.setProperty('--cols', LAYOUTS[count]);
    this.root.dataset.count = count;
    this.stream.watch(context.mode, this.order, context.interval);
    const now = Date.now();
    await Promise.all([...this.cells.values()].map(async cell => {
      if (!this.stream.active || !cell.base.candles.length || now - cell.loadedAt > RELOAD_MS) {
        const base = await this.load(cell.symbol);
        if (this.cells.get(cell.symbol) !== cell) return;
        cell.base = base; cell.loadedAt = now;
      }
      this.renderCell(cell);
    }));
  }

  renderCell(cell) {
    if (!cell || !this.context) return;
    const { positions, rows, averages } = this.context;
    cell.render(this.stream, { averages, position: positions.find(p => p.symbol === cell.symbol), row: rows.get(cell.symbol) });
  }

  clear() { for (const c of this.cells.values()) c.destroy(); this.cells.clear(); this.order = []; }
}
