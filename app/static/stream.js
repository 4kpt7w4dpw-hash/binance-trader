// Nến trực tiếp từ WebSocket của Binance cho nhiều mã, chỉ dùng để vẽ chart. Bot giao dịch không phụ thuộc vào luồng này.
const HOSTS = { paper: 'wss://fstream.binance.com', live: 'wss://fstream.binance.com', testnet: 'wss://demo-fstream.binance.com' };
const SILENT_MS = 20_000; // không có tin trong khoảng này thì coi như đứt và nối lại

export class KlineStream {
  // onUpdate(symbol) khi có giá mới; onUpdate() khi trạng thái kết nối đổi.
  constructor(onUpdate) {
    Object.assign(this, { onUpdate, key: '', scope: '', bars: new Map(), active: false, socket: null, last: 0, retry: 1000, timer: 0 });
    setInterval(() => { if (this.socket && Date.now() - this.last > SILENT_MS) this.drop(); }, 5000);
  }

  watch(mode, symbols, interval) {
    const names = [...symbols].sort(), scope = mode + '|' + interval, key = scope + '|' + names.join();
    if (key === this.key) return;
    this.key = key;
    if (scope !== this.scope) { this.bars.clear(); this.active = false; }
    this.scope = scope;
    for (const s of this.bars.keys()) if (!names.includes(s)) this.bars.delete(s);
    this.url = names.length && `${HOSTS[mode]}/market/stream?streams=` + names.map(s => `${encodeURIComponent(s.toLowerCase())}@kline_${interval}`).join('/');
    this.retry = 1000;
    this.close();
    if (this.url) this.open();
  }

  open() {
    clearTimeout(this.timer);
    const socket = this.socket = new WebSocket(this.url);
    this.last = Date.now();
    socket.onmessage = e => {
      if (socket !== this.socket) return;
      const k = JSON.parse(e.data).data?.k;
      if (!k) return;
      this.last = Date.now(); this.retry = 1000; this.active = true;
      if (!this.bars.has(k.s)) this.bars.set(k.s, new Map());
      const bars = this.bars.get(k.s);
      bars.set(k.t, [k.t, +k.o, +k.h, +k.l, +k.c, +k.v]);
      if (bars.size > 3) bars.delete(Math.min(...bars.keys()));
      this.onUpdate(k.s);
    };
    socket.onclose = () => { if (socket === this.socket) this.drop(); };
  }

  close() {
    clearTimeout(this.timer);
    const old = this.socket;
    this.socket = null;
    old?.close();
  }

  drop() {
    this.close();
    this.bars.clear(); this.active = false; // giá cũ không được đè lên dữ liệu bot vừa tải
    this.onUpdate();
    this.timer = setTimeout(() => this.open(), this.retry);
    this.retry = Math.min(this.retry * 2, 30_000);
  }

  // Ghép nến trực tiếp lên dữ liệu bot đã tải. Trả về mảng mới.
  merge(symbol, candles) {
    if (!candles.length) return candles;
    const out = candles.slice();
    for (const [t, bar] of [...(this.bars.get(symbol) ?? [])].sort((a, b) => a[0] - b[0])) {
      const i = out.findLastIndex(c => c[0] === t);
      if (i >= 0) out[i] = bar; else if (t > out.at(-1)[0]) out.push(bar);
    }
    return out;
  }
}
