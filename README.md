# Futures Bot

Bot giao dịch tự động Binance USDⓈ-M Futures (hợp đồng vĩnh cửu USDT), có giao diện web, chạy trên máy của bạn.

> Giao dịch futures có đòn bẩy có thể làm mất toàn bộ vốn. Các chiến lược đi kèm là chiến lược kỹ thuật phổ biến,
> không được bảo đảm có lãi. Đây không phải lời khuyên đầu tư.

## Chạy

Cần [uv](https://docs.astral.sh/uv/).

```bash
./start.sh
```

Mở http://127.0.0.1:8788. Bot chỉ hoạt động khi cửa sổ này còn chạy và máy còn thức.
Gập nắp MacBook sẽ làm máy ngủ và bot ngừng hoạt động, kể cả khi `start.sh` đang chạy. Hãy cắm sạc và để mở nắp;
muốn chạy 24/7 thì nên dùng máy chủ. Bot sẽ cảnh báo trên giao diện nếu phát hiện bị gián đoạn.
Nếu đang chạy mà bị tắt, bot tự chạy tiếp khi mở lại (Giả lập và Testnet). Với tiền thật, bot luôn chờ bạn bấm **Bắt đầu** và gõ `LIVE`;
vị thế đang mở vẫn được theo dõi trong lúc chờ.

## Chạy bằng Docker

Cần Docker đang mở. Lần đầu tạo `.env` bằng `cp .env.example .env` (chế độ Giả lập không cần điền key), rồi:

```bash
docker compose up -d
```

Mở http://localhost:8788. Bot chạy nền, tự bật lại khi gặp lỗi và không phụ thuộc cửa sổ Terminal nào. Không cần build:
mã nguồn, `.env` và lịch sử (`data-1m/`) được gắn từ máy này vào container.

- Sau khi sửa mã nguồn hoặc `.env`: `docker compose restart`. Xem nhật ký: `docker compose logs --tail 50`. Tắt: `docker compose down`.
- Đổi cổng, dữ liệu hoặc file env: `PORT=8790 PHONE_PORT=8791 BOT_NAME=bot2 BOT_DATA=./data-2 BOT_ENV=./khac.env docker compose -p bot2 up -d`.
- Dùng app iPhone, hoặc muốn máy Mac không tự ngủ khi bot chạy: chạy `./docker.sh` thay cho lệnh trên (`./docker.sh stop` để tắt, `./docker.sh logs` để xem nhật ký).

Giao diện máy tính chỉ mở cho chính máy này. Không chạy `./start.sh` cùng lúc với Docker. Máy ngủ thì Docker cũng dừng theo.

## Chạy trên server 24/7 bằng Docker Compose

Cần một VPS Ubuntu 24.04, 1 GB RAM, đăng nhập được bằng SSH. Chọn khu vực không bị Binance chặn (tránh Mỹ; Tokyo thường dùng được).

**Cách 1, một lệnh từ máy này.** Tự cài Docker nếu thiếu, chạy bot, rồi ghi địa chỉ server vào app iPhone:

```bash
./deploy/push.sh root@IP_SERVER
```

Server đăng nhập bằng user khác và file khóa (ví dụ AWS): `./deploy/push.sh ubuntu@IP_SERVER ~/đường/dẫn/khóa.pem`.

Chạy lại đúng lệnh đó để cập nhật bản mới.

**Cách 2, tự làm trên server** đã có Docker và mã nguồn:

```bash
cd deploy
echo "PUBLIC_HOST=IP_SERVER" > .env
docker compose up -d --build
```

Sau đó trên máy này chạy `./ios/connect.sh root@IP_SERVER` để ghi địa chỉ vào app.

- File dùng cho server là `deploy/compose.yaml`; `compose.yaml` ở thư mục gốc chỉ dành cho máy Mac (`./docker.sh`).
- Lịch sử, API key, chứng chỉ và khóa truy cập nằm trong volume `futures-bot_data`, giữ nguyên khi cập nhật.
  **Đừng chạy `docker compose down -v`**: tham số `-v` xóa hết những thứ đó.
- Mở cổng TCP 8789 nếu nhà cung cấp VPS có Firewall riêng. Cổng này mã hóa và bắt buộc có khóa. Cổng 8788 không mở ra internet;
  muốn xem giao diện máy tính: `ssh -N -L 8799:127.0.0.1:8788 root@IP_SERVER`, rồi vào http://localhost:8799.
- **Qua Cloudflare Tunnel** (cần tên miền trên Cloudflare): tạo Tunnel, thêm Published application với Service URL `http://bot:8790`,
  rồi chạy `./deploy/tunnel.sh USER@IP_SERVER khóa.pem`, nhập tên miền và token. Lệnh này chỉ đóng cổng 8789 sau khi vào được bot qua tên miền.
  Sau đó cài lại app. Gỡ ra: thêm `--off`. Token nằm ở `/opt/futures-bot/tunnel.env` trên server.
- Nhật ký: `docker logs --tail 50 futures-bot`. Dừng: `docker compose stop` trong `deploy/`.
- Bot tự bật lại cùng server. Riêng chế độ tiền thật thì phải bấm Bắt đầu lại trong app.
- Không chạy hai bot trên cùng một tài khoản Binance (ví dụ cả trên máy và trên server).

## Ba chế độ

| Chế độ | Giá | Tiền | Cần API key |
|---|---|---|---|
| Giả lập | Binance thật | Ảo, khớp lệnh ngay trên máy | Không |
| Testnet | Sàn thử của Binance | Ảo, đặt lệnh qua API | Key testnet |
| Tiền thật | Binance thật | **Thật** | Key tài khoản |

Nên đi theo thứ tự: backtest, giả lập, testnet, rồi mới tới tiền thật với số vốn nhỏ.

### Thêm API key

1. Chạy `./set-key.sh` (tài khoản thật) hoặc `./set-key.sh testnet`. Lệnh này lưu key vào `.env`, rồi kiểm tra kết nối, số dư và các thiết lập bên dưới mà không đặt lệnh.
2. Với key tài khoản thật: chỉ bật quyền Futures, **không** bật quyền rút tiền, giới hạn theo IP.
3. Trên Binance Futures, đặt **One-way Mode** và **Single-Asset Mode**. Bot sẽ từ chối chạy nếu khác.
4. Khởi động lại bot.

## Bot hoạt động thế nào

- Mỗi 4 giây bot đọc giá và đối chiếu vị thế. Tín hiệu chỉ xét khi một nến vừa đóng và sàn đã chốt số liệu nến đó (có nến kế tiếp, hoặc chờ tối đa 10 giây).
- Khối lượng được tính để khi chạm cắt lỗ thì mất khoảng *Rủi ro mỗi lệnh*, và không vượt quá *Ký quỹ mỗi lệnh*.
  Trượt giá mạnh có thể khiến lỗ thực tế lớn hơn.
- Ở testnet và tiền thật, SL/TP là lệnh nằm trên sàn nên vẫn có hiệu lực khi bot tắt. Nếu không đặt được SL, bot đóng vị thế ngay.
- Ở chế độ giả lập, SL/TP do bot tự kiểm tra; khi bật lại, bot xét các nến đã bỏ lỡ.
- Trên mỗi cặp đang giao dịch, bot đặt ký quỹ **Isolated** và mức đòn bẩy trong cấu hình.
- Khi chạm *Lỗ tối đa trong ngày* (theo giờ UTC), bot ngừng mở lệnh mới tới hôm sau. Vị thế đang mở giữ nguyên SL/TP.
- **Dừng**: không nhận tín hiệu mới, vẫn theo dõi vị thế đang mở.
- **Dừng khẩn cấp**: dừng và đóng mọi vị thế của bot theo giá thị trường.
- Bot bỏ qua cặp nào bạn đã có vị thế riêng. Đừng tự giao dịch trên cùng cặp khi bot đang giữ vị thế, vì SL/TP của bot đóng toàn bộ vị thế của cặp đó.

## Màn hình chart

- Chọn từ 1 đến 50 chart cùng lúc. Bấm tên mã để phóng to, bấm lần nữa để quay lại lưới.
- Mỗi ô có giá trực tiếp, % thay đổi 24 giờ và 15 phút, khối lượng, EMA, tín hiệu, và vị thế đang mở với lãi/lỗ tạm tính.
- Mã đang có vị thế luôn được hiện. 

## Cấu hình

Giao diện chỉ có ô chọn **Chế độ**; bot dùng cấu hình đã lưu cho mọi thứ khác. Chỉ đổi được chế độ khi bot đang dừng và không còn vị thế.
Các mẫu cấu hình nằm ở `PRESETS` trong `app/config.py`. Để đổi mẫu, dừng bot rồi chạy (thay `scalp` bằng `trend`, `small`, `many`, `wide` hoặc `extreme`):

```bash
uv run python -c "import json; from app.config import PRESETS; print(json.dumps(PRESETS['scalp']['config']))" | curl -X PUT -H 'X-Bot: 1' -H 'Content-Type: application/json' -d @- http://127.0.0.1:8788/api/config
```

## Coin biến động mạnh

Bot quét mọi hợp đồng USDT vĩnh cửu 5 phút một lần và xếp loại theo biên độ 24h (giá cao nhất so với thấp nhất):
**Mạnh** từ 10% đến 20%, **Cực mạnh** từ 20%. Xem danh sách ở tab *Coin biến động*.

- Khi bật `auto_symbols`, bot tự thêm nhóm coin này vào danh sách theo dõi.
- Bộ lọc loại coin có khối lượng thấp, spread rộng hoặc funding cao. 
- Khối lượng lệnh tự giảm khi coin biến động mạnh hơn, vì cắt lỗ đặt theo ATR còn số tiền rủi ro giữ nguyên.
- Bot bỏ qua tín hiệu nếu cắt lỗ xa tới mức có thể bị thanh lý trước. Với nhóm này nên để đòn bẩy thấp.
- Coin rời danh sách khi còn vị thế vẫn được theo dõi tới khi đóng, nhưng bot không mở lệnh mới.
- Giá có thể nhảy qua mức cắt lỗ. Khi đó lỗ thực tế lớn hơn mức rủi ro đã đặt, và backtest hay giả lập không mô phỏng hết được.
- Backtest trên coin đang nóng dễ đẹp hơn thực tế, vì coin được chọn sau khi đã biến động.

## Mẫu cấu hình và phép thử 90 ngày

Hai mẫu `trend` (*Xu hướng 1 giờ*) và `small` (*Vốn nhỏ 10$*) dùng chung một chiến lược: theo dõi 5 coin đang chạy mạnh nhất,
vào khi EMA 9 cắt EMA 21 cùng hướng EMA 200 trên khung 1 giờ, cắt lỗ 2 ATR, dừng theo giá 2,5 ATR, chốt lời 6 ATR, giữ tối đa 60 giờ.

Phép thử: 456 cấu hình, 60 coin có khối lượng lớn nhất, 27/9-25/12/2026, đã trừ phí và trượt giá. Chọn trên 45 ngày đầu, lọc trên 23 ngày giữa,
chỉ xem 22 ngày cuối sau khi đã chọn.

| Khung | Cấu hình có lãi ở 45 ngày đầu | Ở 22 ngày cuối |
|---|---|---|
| 15 phút | 0/152 | 19/152 |
| 30 phút | 2/152 | 120/152 |
| 1 giờ | 19/152 | 142/152 |

- Cấu hình được chọn: 202 lệnh, thắng 45%, tổng lãi / tổng lỗ 1,52, trung bình +0,21 lần số tiền rủi ro mỗi lệnh.
- Mẫu *Lướt nhanh* 15 phút trước đây lỗ ở cả ba giai đoạn nên đã bị bỏ.
- Đặt chốt lời gần và cắt lỗ xa cho tỷ lệ thắng trên 80% nhưng chỉ 1 trong 55 cấu hình kiểu đó có lãi ở cả hai giai đoạn đầu.

Kết quả này vẫn dễ đẹp hơn thực tế: danh sách coin lấy theo khối lượng hôm nay, cấu hình được chọn từ hàng trăm cấu hình,
bỏ 5 coin tốt nhất thì lãi gần như hết, và chưa tính funding.

### Vốn 10 USDT và đòn bẩy

Xáo ngẫu nhiên các tuần trong dữ liệu, 300 lần, mỗi lần 13 tuần, bắt đầu với 10 USDT:

| Cách chơi | Trung vị cuối kỳ | Khả năng mất hơn nửa vốn | Nếu chiến lược không có lợi thế |
|---|---|---|---|
| Rủi ro 5%, 5x, 3 vị thế (mẫu *Vốn nhỏ 10$*) | 44 USDT | 0% | 5% mất hơn nửa |
| Ký quỹ 10% mỗi lệnh, 10x, 10 vị thế | 35 USDT | 23% | 76% mất hơn nửa |
| Ký quỹ 10% mỗi lệnh, 20x, 10 vị thế | 2,4 USDT | 100% | 100% mất hơn nửa |

Bảng trên lạc quan hơn thực tế. Khi phát lại 70 ngày giá thật qua đúng engine của bot (có bỏ qua lệnh khi cắt lỗ quá xa so với đòn bẩy),
10 USDT thành 18,50 USDT sau 113 lệnh, sụt tối đa 36%, và gần như đi ngang trong khoảng 57 ngày đầu.

Cắt lỗ của nhóm coin này thường cách giá vào 7-8%, trong khi ở 20x chỉ cần giá đi ngược khoảng 2,5% là bị thanh lý.

### Theo dõi bao nhiêu cặp

Mẫu `wide` theo dõi 50 cặp (giữ tối đa 8 vị thế). Mô phỏng bắt đầu với 10 USDT cho thấy thêm cặp làm kết quả kém đi:

| Số cặp | Khung 1 giờ, 90 ngày, 3 vị thế 5x | Khung 1 phút, hai tuần, 8 vị thế 10x |
|---|---|---|
| 5 cặp nóng nhất | 66,17 USDT | 10,52 / 13,55 USDT |
| 10 | 20,80 | 9,10 / 7,85 |
| 20 | 9,59 | 6,65 / 4,95 |
| Tất cả (60 cặp / 45 cặp) | 3,02 | 4,96 / 4,83 |

Số tuyệt đối lạc quan hơn thực tế, chỉ nên dùng để so các dòng với nhau.

### Chỉ đánh coin cực mạnh

Mẫu `extreme` chỉ theo dõi 5 coin đang chạy mạnh nhất trong nhóm biên độ 24h từ 20%, giữ tối đa 3 vị thế, 5x, khung 1 phút.
Chốt lời trung bình cách giá vào khoảng 3% (mọi coin: 0,8%). Mô phỏng 10 USDT, mỗi tuần bắt đầu lại, chọn từ 1.800 cách trên hai tuần sau:

| Tuần | Kết quả | Sụt tối đa |
|---|---|---|
| 4-11/12 (không dùng khi chọn) | 8,36 USDT | 49% |
| 11-18/12 | 22,61 | 47% |
| 18-25/12 | 16,24 | 37% |

### Bộ lọc xu hướng và biên độ

Các mẫu 1 phút chỉ vào lệnh cùng chiều EMA 200 (`params.trend`) và khi ATR từ 0,6% giá (`min_atr_pct`). Mô phỏng 10 USDT, 10 coin cực mạnh:

| Tuần | Không lọc | Có lọc |
|---|---|---|
| 27/11-4/12 (chỉ dùng để kiểm tra) | 3,78 USDT | 4,72 |
| 4-11/12 | 5,29 | 12,55 |
| 11-18/12 | 18,80 | 29,23 |
| 18-25/12 | 4,68 | 15,39 |

Bộ lọc giúp kết quả tốt hơn ở cả bốn tuần nhưng tuần kiểm tra vẫn lỗ nặng. Gộp 881 lệnh, lãi trung bình +0,12% mỗi lệnh,
khoảng tin cậy 90% từ -0,05% đến +0,28%; bỏ 3 coin tốt nhất thì chỉ còn +0,02%. Chưa đủ để kết luận là có lãi.

### Khóa lãi thay cho chốt lời cứng

Các mẫu 1 phút không đóng lệnh ngay khi lãi 3 ATR. Từ mức đó (`trail_start_atr`), mức dừng chuyển sang dương và bám theo giá tốt nhất,
cách 1 ATR (`trail_atr`). Trên sàn dùng lệnh Trailing Stop của Binance với giá kích hoạt, nên phản ứng tức thì kể cả khi bot tắt.
Cắt lỗ 2 ATR luôn nằm trên sàn song song. Phát lại nến 1 phút qua engine của bot, 10 USDT mỗi tuần:

| Tuần | Chốt lời cứng 3 ATR | Khóa lãi |
|---|---|---|
| 27/11-4/12 | 4,70 USDT | 5,75 |
| 4-11/12 | 12,31 | 16,80 |
| 11-18/12 | 26,86 | 42,50 |
| 18-25/12 | 15,16 | 25,26 |

Nến 1 phút không cho biết giá đi thế nào bên trong nến, nên phần cải thiện thật có thể nhỏ hơn. Mức này được chọn từ 45 cách khóa lãi.

### Khung 1 phút và 30 giây

Mẫu *Lướt 1 phút (thử nghiệm)* chưa có lợi thế được chứng minh. Đã thử 448 cách chơi trên hai tuần nến 1 phút của 45 coin:

- Chọn trên tuần 18-25/12, chỉ 4 cách có lãi ở cả hai nửa sau khi trừ phí và spread; cả 4 đều lỗ trên tuần 11-18/12.
- Phí và spread tốn trung bình 0,16% giá trị mỗi lệnh, trong khi lãi gộp trung bình của kiểu thuận đà chỉ 0,01%.
- Cách đỡ nhất (Supertrend, đang dùng trong mẫu): 10 USDT thành 6,51 ở tuần trước và 15,47 ở tuần sau, khoảng 75 lệnh mỗi ngày.
- Vào bằng lệnh chờ để giảm phí cũng không có lãi ở tuần trước.

Mẫu *Nhiều lệnh (thử nghiệm)* mở tới 8 vị thế trên 10 coin với đòn bẩy 10x, khoảng 90-100 lệnh mỗi ngày. Trong mô phỏng 10 USDT còn 9,10
ở tuần trước và 7,85 ở tuần sau. Mười kiểu đánh dày khác nhau đều lỗ ở ít nhất một tuần, đa số còn khoảng 5 USDT
rồi không đủ mức tối thiểu để đặt lệnh. Mẫu *Lướt 1 phút* với cùng cách tính (có giới hạn lỗ ngày) đánh 35-57 lệnh mỗi ngày.

Binance Futures không cung cấp nến 30 giây; nến nhỏ nhất là 1 phút. Khung càng nhỏ thì phí càng lớn so với biên độ giá.

Chạy song song một bot thứ hai, có vốn giả lập và lịch sử riêng, tại http://127.0.0.1:8787:

```bash
PORT=8787 BOT_DATA_DIR=data ./start.sh
```

## Giới hạn của số liệu

- Lãi/lỗ của bot chưa gồm phí funding. Vốn ở testnet và tiền thật đọc từ Binance nên đã gồm.
- Backtest chạy từng cặp riêng, nếu một nến chạm cả SL và TP thì tính là SL, và không áp dụng giới hạn lỗ ngày hay số vị thế tối đa.

## Mã nguồn

| File | Vai trò |
|---|---|
| `app/strategies.py` | Các chiến lược. Thêm hàm mới và khai báo trong `STRATEGIES` là hiện trên giao diện |
| `app/scanner.py` | Quét và lọc coin biến động |
| `app/risk.py` | Tính khối lượng, SL, TP |
| `app/engine.py` | Vòng lặp giao dịch |
| `app/brokers.py` | Khớp lệnh giả lập và đặt lệnh trên Binance |
| `app/binance.py` | Gọi API Binance |
| `app/backtest.py` | Backtest |
| `app/main.py`, `app/static/` | API cục bộ và giao diện |

Dữ liệu nằm trong `data-1m/bot.db`. Chạy test: `uv run pytest`.

### Vốn 20$ và trượt giá thật (26/12)

Khối lượng tính theo % vốn nên 10$, 20$ hay 30$ cho cùng tỷ lệ lãi/lỗ. 13 lệnh thật đầu tiên trượt trung bình 0,16% lúc vào,
cao hơn mức bản mô phỏng cũ giả định. Phát lại 4 tuần từ 20$, cộng thêm 0,07% trượt giá mỗi chiều:

| Cấu hình | 27/11-4/12 | 4-11/12 | 11-18/12 | 18-25/12 |
|---|---|---|---|---|
| Cũ (rủi ro 5%, 3 vị thế x 33%) | 9,93 | 27,77 | 57,30 | 36,50 |
| Bản 26/12 (rủi ro 3%, 4 vị thế x 25%) | 11,42 | 22,16 | 39,62 | 44,92 |
| Đòn bẩy 8x | 10,41 | 24,14 | 51,51 | 33,63 |

Phản hồi đặt lệnh của Binance thật thiếu `avgPrice`; bản cũ vì vậy đặt cắt lỗ trễ một vòng lặp (khoảng 4 giây).

### Giữ 5-10 lệnh cùng lúc, nhiều cặp hơn (28/12)

Phát lại từ 30$, cộng 0,07% trượt giá mỗi chiều. Cột cuối là 3 ngày không dùng để chọn cấu hình.

| Cấu hình | 27/11-4/12 | 4-11/12 | 11-18/12 | 18-25/12 | 25-28/12 |
|---|---|---|---|---|---|
| Bản 26/12: 10 cặp, 4 vị thế x 25% | 14,79 | 32,60 | 66,20 | 51,27 | 26,86 |
| **Đang dùng**: 20 cặp biên độ từ 10%, 10 vị thế x 10%, 5x | 20,00 | 27,38 | 42,09 | 42,31 | 27,67 |

Bản mới sụt vốn nhẹ hơn (nặng nhất 35% thay vì 54%) nhưng lãi ít hơn ở tuần tốt. Trung bình vẫn chỉ mở 0,2-0,4 lệnh cùng lúc.
Vốn dưới khoảng 10$ thì mỗi lệnh nhỏ hơn mức tối thiểu 5 USDT nên bot không vào lệnh.

### Kiểu Nhiều lệnh (28/12)

Mẫu `many` (chọn ở *Kiểu chơi*): Supertrend(10, 3) khung 1 phút cùng phía EMA200, 30 coin biên độ 24h từ 10%, ATR từ 0,3%,
cắt lỗ 8 ATR, khóa lãi từ 12 ATR lùi 4 ATR, giữ tối đa 16 giờ, 10 vị thế x 10% ký quỹ, 5x, rủi ro 1,5%.
Mẫu này thay cho `many` cũ (8 vị thế, 10x) được nhắc ở mục phía trên.

Phát lại từng phút qua đúng `Engine` + `PaperBroker`, từ 30$, cộng 0,07% trượt giá mỗi chiều:

| | 27/11-4/12 | 4-11/12 | 11-18/12 | 18-25/12 | 25-28/12 (không dùng để chọn) |
|---|---|---|---|---|---|
| Vốn cuối | 28,34 | 48,67 | 30,64 | 40,52 | 33,91 |
| Số lệnh mở trung bình | 5,0 | 6,5 | 5,9 | 8,1 | 8,0 |

Chọn từ khoảng 20 cấu hình; các cấu hình lân cận cũng cho kết quả tương tự, và với trượt giá 0,25% mỗi chiều vẫn không lỗ trung bình.
Mỗi lệnh giữ trung bình khoảng 5 giờ, 25-35 lệnh đóng mỗi ngày. Chưa tính phí funding. Vốn 20$ kém hơn vì nhiều lệnh nhỏ hơn mức tối thiểu 5 USDT.

Kiểu luôn lấp đầy 10 chỗ mà không chờ tín hiệu mới đã thử và bỏ: bản tốt nhất lỗ trung bình khoảng 4% mỗi tuần.
Khung 2 phút (gộp từ nến 1 phút, Binance không có sẵn) không tốt hơn khung 1 phút.

## App iPhone

App nằm ở `ios/FuturesBot.xcodeproj` (Swift, không dùng thư viện ngoài, cần iOS 17 trở lên).

1. Ghi địa chỉ server vào app: `./deploy/push.sh root@IP_SERVER` tự làm việc này. Làm riêng thì chạy `./ios/connect.sh root@IP_SERVER`,
   hoặc `./ios/connect.sh` để dùng bot trên máy này (iPhone phải cùng mạng).
2. Cắm iPhone vào Mac, mở dự án bằng Xcode, chọn iPhone ở thanh trên cùng, bấm Run (⌘R).
3. Lần đầu: bật *Chế độ nhà phát triển* trong Cài đặt > Quyền riêng tư & Bảo mật, và tin cậy chứng chỉ trong Cài đặt chung > VPN & Quản lý thiết bị.

Dự án đang ký bằng nhóm cá nhân miễn phí của Apple, nên app hết hạn sau 7 ngày và phải bấm Run lại.

**Thông báo**: bot báo khi mở lệnh, đóng lệnh (lãi hoặc lỗ), chạy, dừng và khi có việc cần chú ý. App đang mở thì báo ngay ở đầu màn hình,
danh sách nằm ở *Lịch sử > Thông báo* hoặc nút chuông. App đang đóng thì iOS thỉnh thoảng mới đánh thức app để hỏi bot, nên thông báo
có thể trễ từ vài phút tới vài giờ, và không có nếu bạn vuốt tắt hẳn app. Báo tức thì cần push của Apple, chỉ có với tài khoản lập trình trả phí.

**Số nhỏ trên thanh menu**: Thị trường là số mã đang theo dõi, Vị thế là số lệnh đang mở, Lịch sử là số thông báo chưa xem.
Cột *% 15 phút* là mức thay đổi trong 15 phút gần nhất, tính tiếp theo giá trực tiếp.

**Sửa giao diện**: sửa `app/static/phone.html`, `phone.css`, `phone.js` (chart màn Tài sản ở `glow.js`). Thời gian màn hình chờ là `SPLASH_MS` trong `phone.js`. Bot chạy trên máy này thì kéo xuống trong app là thấy;
bot chạy trên VPS thì chạy lại `./deploy/push.sh` trước. Không cần build lại app, trừ khi sửa file trong `ios/`.

**An toàn**: `ios/FuturesBot/Server.swift` chứa khóa truy cập, ai có nó là điều khiển được bot (kể cả bật chạy tiền thật). Đừng gửi file đó
hoặc app đã build cho người khác. App chỉ tin server có chứng chỉ trùng dấu vân tay đã ghi. API key chỉ gửi đi một chiều, không đọc lại được.
Đổi khóa khi lộ: trên máy chạy bot, `curl -X POST -H 'X-Bot: 1' http://127.0.0.1:8788/api/phone/reset`, rồi chạy lại `connect.sh` và build lại app.

`app/views.py` là các API chung cho máy tính và điện thoại, `app/phone.py` là cổng 8789.
