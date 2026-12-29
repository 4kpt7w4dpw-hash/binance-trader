// Biểu đồ pixel phát sáng ở màn Tài sản. Vẽ sẵn hai lớp (sáng và mờ) một lần, lúc rê tay chỉ ghép lại nên rất nhẹ.
import { when } from './chart.js';

const COLUMNS = 80, TOP = 22; // TOP: chỗ cho dòng ngày giờ khi rê tay
const COLORS = {
  up: { line: '#8be83a', glow: '#3dff3a', area: '70, 200, 40', head: '#d4ff3f' },
  down: { line: '#ff5c7f', glow: '#ff2456', area: '214, 50, 90', head: '#ffb3c4' },
};
const calm = matchMedia('(prefers-reduced-motion: reduce)');

export class GlowChart {
  // onScrub(điểm) khi rê tay, onScrub(null) khi thả ra. Điểm: { time, value }
  constructor(canvas, onScrub) {
    Object.assign(this, { canvas, onScrub, points: [], at: null, frame: 0, shown: 1 });
    const pick = e => {
      if (!this.points.length) return;
      const box = canvas.getBoundingClientRect();
      const at = Math.min(Math.max(Math.floor((e.clientX - box.left) / box.width * COLUMNS), 0), COLUMNS - 1);
      if (at === this.at) return;
      this.at = at; this.draw(); onScrub(this.points[at]);
    };
    const clear = () => { if (this.at == null) return; this.at = null; this.draw(); onScrub(null); };
    canvas.addEventListener('pointerdown', pick);
    canvas.addEventListener('pointermove', pick);
    for (const type of ['pointerup', 'pointercancel', 'pointerleave']) canvas.addEventListener(type, clear);
    new ResizeObserver(() => { if (canvas.clientWidth && canvas.clientWidth !== this.w) { this.bake(); this.draw(); } }).observe(canvas);
  }

  // trades: [[lúc đóng, lãi/lỗ]] theo thứ tự thời gian. Mỗi cột là tổng đã chốt tính tới thời điểm của cột đó.
  set(trades, from, to, animate) {
    let sum = 0, i = 0;
    this.points = Array.from({ length: COLUMNS }, (_, c) => {
      const time = from + (to - from) * (c + 1) / COLUMNS;
      while (i < trades.length && trades[i][0] <= time) sum += trades[i++][1];
      return { time, value: sum };
    });
    this.at = null;
    this.bake();
    cancelAnimationFrame(this.frame);
    if (!animate || calm.matches) { this.shown = 1; this.draw(); return; }
    const began = performance.now();
    const step = now => {
      const k = Math.min(Math.max((now - began) / 900, 0), 1);
      this.shown = 1 - (1 - k) ** 3;
      this.draw();
      if (k < 1) this.frame = requestAnimationFrame(step);
    };
    this.frame = requestAnimationFrame(step);
  }

  layer(paint) {
    const c = document.createElement('canvas');
    c.width = this.canvas.width; c.height = this.canvas.height;
    const g = c.getContext('2d');
    g.scale(this.ratio, this.ratio);
    paint(g);
    return c;
  }

  bake() {
    const { canvas, points } = this;
    this.w = canvas.clientWidth; this.h = canvas.clientHeight; this.ratio = devicePixelRatio || 1;
    if (!this.w || !points.length) return;
    canvas.width = this.w * this.ratio; canvas.height = this.h * this.ratio;
    const pitch = this.pitch = this.w / COLUMNS, size = pitch - 1, rows = Math.floor((this.h - TOP) / pitch);
    const values = points.map(p => p.value), lo = Math.min(...values), hi = Math.max(...values);
    // Chừa 3 hàng trên và 6 hàng dưới cho quầng sáng. Không đổi gì thì là một đường ngang ở giữa.
    const line = this.line = values.map(v => hi > lo ? Math.round(3 + (hi - v) / (hi - lo) * (rows - 9)) : Math.round(rows / 2));
    const color = this.color = COLORS[values.at(-1) < 0 ? 'down' : 'up'];
    const cell = (g, c, r) => g.fillRect(c * pitch, TOP + r * pitch, size, size);

    const area = g => line.forEach((top, c) => {
      for (let r = top + 1; r < rows; r++) { g.fillStyle = `rgba(${color.area}, ${.34 * (1 - (r - top) / (rows - top)) ** 1.6})`; cell(g, c, r); }
    });
    const stroke = g => line.forEach((r, c) => {
      const before = c ? line[c - 1] : r, step = Math.sign(before - r); // nối dọc với cột trước
      cell(g, c, r);
      for (let y = r + step; step && y !== before; y += step) cell(g, c, y);
    });
    this.grid = this.layer(g => {
      g.fillStyle = 'rgba(255, 255, 255, .035)';
      for (let c = 0; c < COLUMNS; c++) for (let r = 0; r < rows; r++) cell(g, c, r);
      const fade = g.createLinearGradient(0, TOP, 0, this.h); // lưới tan dần ở mép trên và dưới
      fade.addColorStop(0, '#000'); fade.addColorStop(.25, '#0000'); fade.addColorStop(.75, '#0000'); fade.addColorStop(1, '#000');
      g.fillStyle = fade; g.fillRect(0, 0, this.w, this.h);
    });
    this.lit = this.layer(g => {
      area(g);
      g.fillStyle = color.line; g.shadowColor = color.glow;
      for (const blur of [16, 6]) { g.shadowBlur = blur * this.ratio; stroke(g); }
    });
    this.dim = this.layer(g => { g.globalAlpha = .4; area(g); g.fillStyle = color.line; stroke(g); });
  }

  draw() {
    if (!this.w || !this.lit) return;
    const { canvas, w, h, pitch, at } = this, g = canvas.getContext('2d');
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, canvas.width, canvas.height);
    g.drawImage(this.grid, 0, 0);
    const part = (layer, x0, x1) => { // x theo điểm ảnh của canvas
      const width = Math.round(x1) - Math.round(x0);
      if (width > 0) g.drawImage(layer, Math.round(x0), 0, width, canvas.height, Math.round(x0), 0, width, canvas.height);
    };
    const edge = (at == null ? this.shown : (at + 1) / COLUMNS) * canvas.width;
    part(this.lit, 0, edge);
    if (at == null) return;
    part(this.dim, edge, canvas.width);

    g.scale(this.ratio, this.ratio);
    const x = (at + .5) * pitch - .5, y = TOP + this.line[at] * pitch;
    g.strokeStyle = this.color.head; g.globalAlpha = .7; g.setLineDash([2, 3]); g.lineWidth = 1;
    g.beginPath(); g.moveTo(x, TOP - 4); g.lineTo(x, h); g.stroke();
    g.setLineDash([]); g.globalAlpha = 1;
    g.fillStyle = g.shadowColor = this.color.head; g.shadowBlur = 10 * this.ratio;
    g.fillRect(at * pitch - .5, y - 1.5 * pitch, pitch, pitch * 4);
    g.shadowBlur = 0;
    g.font = '12px -apple-system, system-ui, sans-serif'; g.fillStyle = '#b8b8b8'; g.textAlign = 'center'; g.textBaseline = 'top';
    g.fillText(when(this.points[at].time), Math.min(Math.max(x, 44), w - 44), 0);
  }
}
