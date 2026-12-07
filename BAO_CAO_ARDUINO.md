# Báo cáo kỹ thuật: Hệ thống đồng bộ & phát audio MP3 IoT trên ESP32-D0WD-V3

## 1. Tổng quan hệ thống & cấu hình phần cứng

Firmware được thiết kế cho bo **ESP32-D0WD-V3 (`ESP32-32D`, không có PSRAM — `Psram=0`)**, kết nối Wi-Fi để kiểm tra phiên bản bài nghe từ backend trên Render, tải file MP3 về thẻ nhớ SD qua bus VSPI, lưu phiên bản vào `/version.txt` và giải mã/phát âm thanh ra ampli I2S **MAX98357A**.

### Nguồn cấp & lưu ý mạch điện thực tế
* **Nguồn `5.5V` ngoài cho thẻ SD & loa MAX98357A:** Cả module thẻ SD và ampli **MAX98357A** đều được cấp nguồn `5.5V` từ nguồn ngoài riêng, **không lấy dòng tải lớn từ chân 5V/3V3 của ESP32**.
* **Nối chung GND (Common Ground):** Bắt buộc nối chung **GND** của nguồn `5.5V` ngoài với **GND** của ESP32-32D làm tham chiếu chung cho tín hiệu SPI (`GPIO 5, 18, 19, 23`) và I2S (`GPIO 16, 17, 21`).
* **Bảo vệ mức điện áp logic `3.3V`:** GPIO của ESP32 hoạt động ở mức `3.3V`. Cần xác nhận module thẻ SD tương thích điện áp cấp/tín hiệu an toàn với ESP32 (không đẩy `5.5V` ngược vào chân `MISO` / GPIO của ESP32), còn MAX98357A nhận tín hiệu I2S `3.3V` từ ESP32 khi cấp nguồn `5V–5.5V` cho mạch công suất/loa.

### Sơ đồ chân kết nối

| Thành phần | Tín hiệu / Nguồn | Chân / Nguồn kết nối | Ghi chú cấu hình trong code |
| :--- | :--- | :--- | :--- |
| **Nguồn ngoài** | `VCC` (`5.5V`) | Cấp cho module thẻ SD & MAX98357A | Nguồn `5.5V` ngoài độc lập |
| **Nguồn ngoài & ESP32** | `GND` | Nối chung `GND` nguồn `5.5V` + `GND` ESP32-32D | Bắt buộc để ổn định tín hiệu SPI & I2S |
| **Thẻ SD (VSPI)** | `CS` | `GPIO 5` | `SD_CS = 5` |
| **Thẻ SD (VSPI)** | `SCK` | `GPIO 18` | `SD_SCK = 18` |
| **Thẻ SD (VSPI)** | `MISO` | `GPIO 19` | `SD_MISO = 19` |
| **Thẻ SD (VSPI)** | `MOSI` | `GPIO 23` | `SD_MOSI = 23` |
| **MAX98357A (I2S)** | `BCLK` | `GPIO 16` | `I2S_BCLK = 16` |
| **MAX98357A (I2S)** | `LRC` / `WS` | `GPIO 17` | `I2S_LRC = 17` |
| **MAX98357A (I2S)** | `DIN` / `SD` | `GPIO 21` | `I2S_DIN = 21` |
| **UART Debug** | `TX` / `RX` / `Serial` | `COM8` (`115200` baud) | Theo dõi log `[HEAP]`, `[POLL]`, `[SYNC]`, `[DL]`, `[AUDIO]` |

---

## 2. Cấu trúc thư viện & thiết lập Arduino IDE / Tools

### Thư viện sử dụng
* **Thư viện chuẩn ESP32 / Arduino:** `Arduino.h`, `WiFi.h`, `HTTPClient.h`, `SPI.h`, `SD.h`, `time.h`, `math.h`, `driver/i2s.h`, `freertos/FreeRTOS.h`, `freertos/task.h`.
* **`minimp3.h` (single-header):** Đặt file `minimp3.h` **cùng thư mục với file `.ino`** (`IoT_English_Listening_Model.ino`), kích hoạt phần cài đặt bằng `#define MINIMP3_IMPLEMENTATION` trước `#include "minimp3.h"`.
* **Không dùng `ESP8266Audio` / `ESP32-audioI2S`:** Tránh lỗi liên kết (`ld.exe` `undefined reference`), xung đột API I2S trên core ESP32 mới và lỗi cấp phát bộ đệm lớn gây `OOM` trên bo `Psram=0`.

### Lưu ý khi thiết lập Tools trên Arduino IDE
* **Board:** Chọn đúng dòng bo ESP32 (`ESP32-D0WD-V3` / ESP32 Dev Module tương thích core ESP32 đã cài, ví dụ `3.3.12`).
* **PSRAM:** Bo không có PSRAM (`Psram=0`), không phụ thuộc PSRAM khi cấp phát buffer; giữ buffer đọc/giải mã ở mức nhỏ gọn và khai báo tĩnh (`static`) để tránh phân mảnh heap.
* **Port & Baud:** Chọn đúng cổng serial (ví dụ `COM8`), mở **Serial Monitor ở `115200` baud**.
* **Upload Speed & Reset/Boot:** Nếu nạp ở `921600` bị rớt kết nối/nhiễu lúc reset (`Serial data stream stopped`), có thể hạ **Upload Speed** xuống `460800` hoặc `115200`, hoặc giữ **BOOT** khi upload và nhấn **EN/RST** để xem log khởi động.
* **Quản lý file header trong sketch:** Arduino IDE không có cây thư mục như VS Code; file `.h` đặt cùng thư mục sketch sẽ tự xuất hiện dưới dạng **tab ngang** phía trên vùng soạn thảo khi mở lại sketch.

---

## 3. Phân tích kiến trúc & luồng hoạt động của code

### A. Khởi tạo (`setup()`)
1. Khởi tạo `Serial` ở `115200` baud và in `[HEAP:Boot]` để theo dõi `Free`, `MaxAlloc`, `Psram`.
2. Khởi tạo thẻ SD qua `initSDCard()` (`VSPI`, tần số `4 MHz`) và driver I2S qua `initI2S()` (`I2S_NUM_0`, `16-bit`, `SAMPLE_RATE = 16000` mặc định, tự cập nhật theo sample rate thực tế của frame MP3).
3. Đọc `version` đã lưu từ `/version.txt` trên thẻ SD qua `loadSavedVersion()`.
4. Kết nối Wi-Fi (`WIFI_SSID`, `WIFI_PASS`, tắt `WiFi.setSleep(false)`) và đồng bộ thời gian NTP múi giờ `GMT+7` (`GMT_OFFSET_SEC = 7 * 3600`).
5. Gọi `checkAndSyncNewMP3(FORCE_DOWNLOAD_ON_FIRST_SYNC)` để kiểm tra và đồng bộ lần đầu.

### B. Cơ chế Poll, Sync và Download (`/api/audio/version` & `/api/audio/current`)
* **`fetchRemoteVersion(outDownloadUrl)`:** Gửi `HTTP GET` tới `STATUS_URL` (`timeout = 5000 ms`), trích xuất trường `version` (hoặc `audio_version` / `id` / plain text) và tùy chọn `mp3_url` / `audio_url` qua `extractJsonField()`.
* **`checkAndSyncNewMP3(forceDownload)`:** Bỏ qua nếu thẻ SD chưa sẵn sàng, mất Wi-Fi, hoặc đang phát MP3 (`g_isPlayingMP3 == true`). Khi `shouldForce` đúng hoặc `remoteVer != currentVersion`, hệ thống gọi `downloadAndReplaceMP3()`.
* **`downloadAndReplaceMP3(url, newVersion)`:** Dừng task phát nếu đang chạy (`stopMP3TaskIfRunning()`), tải file qua `HTTPClient` (có bật theo dõi redirect), xóa `/lesson.mp3` cũ nếu có, ghi streaming theo từng khối `256` bytes xuống thẻ SD, cập nhật `currentVersion` và lưu vào `/version.txt`.

### C. Giải mã & phát MP3 đa luồng (`mp3PlaybackTask`)
* Chạy trên task FreeRTOS riêng bằng `xTaskCreatePinnedToCore(mp3PlaybackTask, "MP3PlayTask", 28672, nullptr, 1, &g_audioTaskHandle, 1)`.
* **Lý do dùng task riêng + stack `28672` bytes + `vTaskDelay`:**
  * Đưa giải mã MP3 phần mềm ra khỏi `loopTask` và gọi `vTaskDelay(...)` định kỳ giúp tránh lỗi **Timer Group 1 Watchdog reset (`TG1WDT_SYS_RESET`)**.
  * Cấp stack `28672` bytes (28 KB) khắc phục lỗi tràn stack (`Stack canary watchpoint triggered (MP3PlayTask)`) do khung biến bên trong `mp3dec_decode_frame()`.
* **Xử lý định dạng âm thanh:** Tự động gọi `i2s_set_sample_rates(I2S_PORT, info.hz)` khi đổi tần số lấy mẫu và trộn 2 kênh stereo về 1 kênh mono khi `info.channels == 2`, sau đó khôi phục `SAMPLE_RATE` mặc định khi kết thúc.

### D. Lập lịch & đồng bộ định kỳ trong `loop()`
* Mỗi chu kỳ `POLL_INTERVAL_MS` (`5000 ms`), nếu không đang phát MP3 (`!g_isPlayingMP3`): kiểm tra kết nối Wi-Fi (tự `WiFi.reconnect()` nếu rớt) hoặc gọi `checkAndSyncNewMP3(false)`.
* Kiểm tra thời gian NTP `GMT+7` qua `getLocalTime(&timeinfo, 200)`:
  * **00:00 mỗi ngày (`tm_hour == 0 && tm_min == 0`):** Đồng bộ cưỡng bức (`checkAndSyncNewMP3(true)`) mỗi ngày một lần (`lastMidnightSyncDay`).
  * **Giờ hẹn `TARGET_HOUR:TARGET_MINUTE` (`07:00` mặc định):** Phát bài học mỗi ngày một lần (`lastPlayedDay`); nếu chưa có `/lesson.mp3` trên SD thì đồng bộ trước rồi gọi `playLocalMP3()`.

---

## 4. Lưu ý vận hành & điểm dễ gặp lỗi khi thực tế

1. **Nguồn `5.5V` ngoài và GND chung:** Luôn nối chung `GND` giữa nguồn `5.5V` ngoài và ESP32-32D; nếu quên nối chung `GND`, thẻ SD hoặc MAX98357A dễ mất tín hiệu, ù/rè hoặc lỗi đọc file.
2. **Đồng bộ `version` phía backend:** ESP32 chỉ tự động tải & ghi đè `/lesson.mp3` trong chu kỳ poll khi `remoteVer != currentVersion`. Nếu server tạo/cập nhật file MP3 mới ở `/api/audio/current` nhưng `/api/audio/version` vẫn trả về `version` cũ, ESP32 sẽ không tự phát hiện bản mới (trừ khi ép tải lại khi khởi động với `FORCE_DOWNLOAD_ON_FIRST_SYNC = true`).
3. **Độ trễ / sleep của server Render:** Gói miễn phí hoặc server cold-start có thể phản hồi chậm; kiểm tra log `[POLL] HTTP loi` nếu request vượt quá `5000 ms`.
4. **Chất lượng & dung lượng file MP3:** Với bo không PSRAM, ưu tiên file MP3 hợp lệ, bitrate/sample rate gọn nhẹ và tránh file lỗi/rỗng (`0` bytes).
5. **Cấu hình trước khi nạp:** Điền đúng `WIFI_SSID`, `WIFI_PASS`, `STATUS_URL`, `MP3_URL`, cùng `TARGET_HOUR` / `TARGET_MINUTE` và `PLAY_IMMEDIATELY_ON_NEW_MP3` theo kịch bản test hoặc vận hành thực tế.