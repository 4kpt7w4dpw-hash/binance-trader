// Biểu đồ vẽ bằng canvas, không phụ thuộc thư viện ngoài.
const C = { up: '#26a550', down: '#ca3f64', grid: '#1c1d1d', text: '#969696', ink: '#ffffff', panel: '#000000', line: '#bdfb37' };
const FONT = '12px system-ui, -apple-system, sans-serif';
const AXIS_W = 74, AXIS_H = 22;

export const digits = p => (p >= 1000 ? 1 : p >= 10 ? 2 : p >= 1 ? 4 : p >= 0.01 ? 5 : p > 0 ? Math.min(Math.ceil(-Math.log10(p)) + 3, 10) : 2);
export const fmt = (v, d = 2) => v == null ? '–' : v.toLocaleString('vi-VN', { minimumFractionDigits: d, maximumFractionDigits: d });
export const when = t => new Date(t).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });

function setup(canvas) {
  const { width, height } = canvas.getBoundingClientRect(), r = devicePixelRatio || 1;
  canvas.width = width * r; canvas.height = height * r;
  const g = canvas.getContext('2d');
  g.scale(r, r); g.font = FONT; g.textBaseline = 'middle';
  return { g, w: width, h: height };
}

function ticks(lo, hi, n) {
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map(m => m * mag).find(s => s >= raw) ?? raw;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(v);
  return out;
}

function tag(g, x, y, text, bg, ink) {
  g.fillStyle = bg; g.fillRect(x, y - 9, AXIS_W, 18);
  g.fillStyle = ink; g.textAlign = 'left'; g.fillText(text, x + 6, y);
}

export function ema(values, n) {
  const out = new Array(values.length).fill(null);
  if (values.length < n) return out;
  let prev = values.slice(0, n).reduce((a, b) => a + b, 0) / n;
  out[n - 1] = prev;
  for (let i = n; i < values.length; i++) out[i] = prev += (values[i] - prev) * 2 / (n + 1);
  return out;
}
const compact = new Intl.NumberFormat('vi-VN', { notation: 'compact', maximumFractionDigits: 1 });

export class CandleChart {
  // small: chart nhỏ trong lưới. Cuộn chuột vẫn cuộn trang, giữ Ctrl hoặc ⌘ để thu phóng.
  constructor(canvas, { small = false, count = small ? 70 : 130, onHover = () => {} } = {}) {
    Object.assign(this, { canvas, onHover, small, data: [], signals: new Map(), lines: [], averages: [], count, offset: 0, mouse: null, frame: 0 });
    canvas.addEventListener('wheel', e => {
      if (small && !e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      this.count = Math.min(Math.max(this.count * (e.deltaY > 0 ? 1.1 : 0.9), 25), Math.max(this.data.length, 25));
      this.draw();
    }, { passive: false });
    // Chuột: kéo để xem nến cũ, rê để xem số liệu. Cảm ứng: kéo để xem nến cũ, chụm để thu phóng, giữ yên để xem số liệu.
    const touches = new Map(), gap = () => { const [a, b] = [...touches.values()]; return Math.max(Math.abs(a - b), 20); };
    let hold = 0;
    const at = e => { const b = canvas.getBoundingClientRect(); return { x: e.clientX - b.left, y: e.clientY - b.top }; };
    const release = e => { touches.delete(e.pointerId); clearTimeout(hold); this.drag = this.pinch = null; if (e.pointerType === 'touch') { this.mouse = null; this.draw(); } };
    canvas.addEventListener('pointerdown', e => {
      canvas.setPointerCapture(e.pointerId);
      this.drag = { x: e.clientX, offset: this.offset };
      if (e.pointerType !== 'touch') return;
      touches.set(e.pointerId, e.clientX); clearTimeout(hold); this.mouse = null;
      if (touches.size === 2) this.pinch = { gap: gap(), count: this.count };
      else { const spot = at(e); hold = setTimeout(() => { this.drag = null; this.mouse = spot; this.draw(); }, 300); }
    });
    canvas.addEventListener('pointerup', release);
    canvas.addEventListener('pointercancel', release);
    canvas.addEventListener('pointermove', e => {
      if (touches.has(e.pointerId)) touches.set(e.pointerId, e.clientX);
      if (this.pinch) this.count = Math.min(Math.max(this.pinch.count * this.pinch.gap / gap(), 25), Math.max(this.data.length, 25));
      else if (this.drag) {
        if (Math.abs(e.clientX - this.drag.x) > 6) clearTimeout(hold);
        this.offset = this.drag.offset + (e.clientX - this.drag.x) / ((canvas.clientWidth - AXIS_W) / this.count);
      }
      if (e.pointerType !== 'touch' || !this.drag && !this.pinch) this.mouse = at(e);
      this.draw();
    });
    canvas.addEventListener('pointerleave', () => { this.mouse = null; this.draw(); });
    this.resize = new ResizeObserver(() => this.draw());
    this.resize.observe(canvas);
  }

  destroy() { this.resize.disconnect(); cancelAnimationFrame(this.frame); }

  // averages: [{ period, color }]
  set({ candles, signals, lines, averages }) {
    const close = candles.map(c => c[4]);
    Object.assign(this, { data: candles, signals: new Map(signals), lines, averages: averages.map(a => ({ ...a, values: ema(close, a.period) })) });
    this.draw();
  }

  // Gộp nhiều lần cập nhật vào một khung hình để lưới nhiều chart không bị giật.
  draw() { cancelAnimationFrame(this.frame); this.frame = requestAnimationFrame(() => this.paint()); }

  paint() {
    const { g, w, h } = setup(this.canvas), n = this.data.length;
    if (!w || !h) return;
    if (!n) {
      g.fillStyle = C.text; g.textAlign = 'center'; g.fillText('Đang tải dữ liệu nến…', w / 2, h / 2);
      return this.onHover(null);
    }
    this.offset = Math.min(Math.max(this.offset, 0), Math.max(n - this.count, 0));
    const pw = w - AXIS_W, end = n - Math.round(this.offset), start = Math.max(0, end - Math.round(this.count));
    const full = h - AXIS_H, volH = full * 0.17, ph = full - volH - 6;
    const view = this.data.slice(start, end), slot = pw / Math.round(this.count);
    let lo = Math.min(...view.map(c => c[3])), hi = Math.max(...view.map(c => c[2]));
    const span = hi - lo || hi * 0.01;
    // Đưa đường SL/TP vào khung nhìn nếu không quá xa làm bẹp nến.
    for (const l of this.lines) if (l.price > lo - span && l.price < hi + span) { lo = Math.min(lo, l.price); hi = Math.max(hi, l.price); }
    const pad = (hi - lo || span) * 0.07; lo -= pad; hi += pad;
    const y = v => ph - (v - lo) / (hi - lo) * ph, x = i => (i + 0.5) * slot, d = digits(view.at(-1)[4]);

    const last = this.data.at(-1), tagged = [...this.lines.map(l => l.price), last[4]];
    g.textAlign = 'left'; g.lineWidth = 1;
    for (const v of ticks(lo, hi, Math.max(2, Math.round(ph / 55)))) {
      g.strokeStyle = C.grid; g.beginPath(); g.moveTo(0, y(v)); g.lineTo(pw, y(v)); g.stroke();
      if (y(v) > 8 && tagged.every(p => Math.abs(y(p) - y(v)) > 16)) { g.fillStyle = C.text; g.fillText(fmt(v, d), pw + 6, y(v)); }
    }
    g.textAlign = 'center';
    const every = Math.ceil(105 / slot);
    view.forEach((c, i) => { if ((start + i) % every === 0 && x(i) > 40 && x(i) < pw - 40) { g.fillStyle = C.text; g.fillText(when(c[0]), x(i), h - AXIS_H / 2); } });

    const bw = Math.max(1, Math.min(slot - (slot > 4 ? 2 : 1), 16)), top = Math.max(...view.map(c => c[5])) || 1;
    view.forEach((c, i) => {
      const [t, o, high, low, cl, vol] = c;
      g.strokeStyle = g.fillStyle = cl >= o ? C.up : C.down;
      g.globalAlpha = 0.45; g.fillRect(x(i) - bw / 2, full - vol / top * volH, bw, vol / top * volH); g.globalAlpha = 1;
      g.beginPath(); g.moveTo(x(i), y(high)); g.lineTo(x(i), y(low)); g.stroke();
      g.fillRect(x(i) - bw / 2, y(Math.max(o, cl)), bw, Math.max(1, Math.abs(y(o) - y(cl))));
      const s = this.signals.get(t);
      if (s) {
        const my = s > 0 ? y(low) + 6 : y(high) - 6, r = this.small ? 4 : 5;
        g.fillStyle = C.ink; g.beginPath(); g.moveTo(x(i), my); g.lineTo(x(i) - r, my + 1.8 * r * s); g.lineTo(x(i) + r, my + 1.8 * r * s); g.fill();
      }
    });

    g.save(); g.beginPath(); g.rect(0, 0, pw, ph); g.clip(); g.lineWidth = this.small ? 1.25 : 1.5; g.lineJoin = 'round';
    for (const a of this.averages) {
      g.strokeStyle = a.color; g.beginPath();
      let on = false;
      view.forEach((_, i) => { const v = a.values[start + i]; if (v == null) return; on ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v)); on = true; });
      g.stroke();
    }
    g.restore();

    for (const l of this.lines) {
      if (l.price < lo || l.price > hi) continue;
      g.strokeStyle = l.color; g.setLineDash(l.dash ? [5, 4] : []);
      g.beginPath(); g.moveTo(0, y(l.price)); g.lineTo(pw, y(l.price)); g.stroke(); g.setLineDash([]);
      const tw = g.measureText(l.label).width + 10;
      g.fillStyle = C.panel; g.fillRect(4, y(l.price) - 9, tw, 18);
      g.fillStyle = C.ink; g.textAlign = 'left'; g.fillText(l.label, 9, y(l.price));
      if (Math.abs(y(l.price) - y(last[4])) > 17) tag(g, pw, y(l.price), fmt(l.price, d), '#232525', C.ink);
    }
    if (last[4] > lo && last[4] < hi) tag(g, pw, y(last[4]), fmt(last[4], d), last[4] >= last[1] ? C.up : C.down, '#000000');

    let hover = last;
    if (this.mouse && this.mouse.x < pw && this.mouse.y < full) {
      const i = Math.min(Math.max(Math.floor(this.mouse.x / slot), 0), view.length - 1);
      hover = view[i];
      g.strokeStyle = '#696969'; g.setLineDash([3, 3]); g.beginPath();
      g.moveTo(x(i), 0); g.lineTo(x(i), full);
      if (this.mouse.y < ph) { g.moveTo(0, this.mouse.y); g.lineTo(pw, this.mouse.y); }
      g.stroke(); g.setLineDash([]);
      if (this.mouse.y < ph) tag(g, pw, this.mouse.y, fmt(lo + (ph - this.mouse.y) / ph * (hi - lo), d), '#404040', C.ink);
      if (this.small) {
        const text = `${when(hover[0])}  Đóng ${fmt(hover[4], d)}  KL ${compact.format(hover[5])}`, tw = g.measureText(text).width + 12;
        g.fillStyle = '#232525'; g.fillRect(2, 2, tw, 18); g.fillStyle = C.ink; g.textAlign = 'left'; g.fillText(text, 8, 11);
      }
    }
    this.onHover(hover);
  }
}

export function curveChart(canvas, points, base) {
  let mouse = null;
  const draw = () => {
    if (!canvas.isConnected) return;
    const { g, w, h } = setup(canvas), pw = w - AXIS_W, ph = h - AXIS_H;
    const vals = points.map(p => p[1]).concat(base);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const pad = (hi - lo || base * 0.01) * 0.08; lo -= pad; hi += pad;
    const y = v => ph - (v - lo) / (hi - lo) * ph, x = i => i / (points.length - 1) * (pw - 8) + 4;
    for (const v of ticks(lo, hi, 4)) {
      g.strokeStyle = C.grid; g.beginPath(); g.moveTo(0, y(v)); g.lineTo(pw, y(v)); g.stroke();
      g.fillStyle = C.text; g.textAlign = 'left'; g.fillText(fmt(v, hi - lo < 5 ? 2 : 0), pw + 6, y(v));
    }
    g.strokeStyle = '#696969'; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(0, y(base)); g.lineTo(pw, y(base)); g.stroke(); g.setLineDash([]);
    g.fillStyle = C.text; g.fillText(when(points[0][0]), 2, h - AXIS_H / 2);
    g.textAlign = 'right'; g.fillText(when(points.at(-1)[0]), pw, h - AXIS_H / 2);
    g.strokeStyle = C.line; g.lineWidth = 2; g.lineJoin = 'round'; g.beginPath();
    points.forEach((p, i) => i ? g.lineTo(x(i), y(p[1])) : g.moveTo(x(i), y(p[1]))); g.stroke(); g.lineWidth = 1;
    if (mouse != null) {
      const i = Math.min(Math.max(Math.round((mouse - 4) / (pw - 8) * (points.length - 1)), 0), points.length - 1), p = points[i];
      g.strokeStyle = '#696969'; g.beginPath(); g.moveTo(x(i), 0); g.lineTo(x(i), ph); g.stroke();
      g.fillStyle = C.panel; g.beginPath(); g.arc(x(i), y(p[1]), 6, 0, 7); g.fill();
      g.fillStyle = C.line; g.beginPath(); g.arc(x(i), y(p[1]), 4, 0, 7); g.fill();
      const text = `${when(p[0])}   ${fmt(p[1])} USDT`, tw = g.measureText(text).width + 16;
      const tx = Math.min(Math.max(x(i) - tw / 2, 0), pw - tw);
      g.fillStyle = '#232525'; g.fillRect(tx, 2, tw, 22); g.fillStyle = C.ink; g.textAlign = 'left'; g.fillText(text, tx + 8, 13);
    }
  };
  canvas.addEventListener('pointermove', e => { mouse = e.clientX - canvas.getBoundingClientRect().left; draw(); });
  canvas.addEventListener('pointerleave', () => { mouse = null; draw(); });
  new ResizeObserver(draw).observe(canvas);
}
