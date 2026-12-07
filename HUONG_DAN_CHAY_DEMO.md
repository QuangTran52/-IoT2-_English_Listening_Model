# Hướng Dẫn Chạy Server & Thao Tác Demo (ESP32 Auto-Sync MP3)

Tài liệu này hướng dẫn cách chạy Backend FastAPI, giữ nguyên cơ chế tự động tạo bài lúc **00:00 mỗi ngày**, và thao tác tạo bài MP3 mới để demo cho ESP32 tự động tải về phát.

## Link Server Chính Thức (Render)

- **Swagger UI (thao tác demo):** https://iot2-english-listening-model-1.onrender.com/docs
- **Kiểm tra version ESP32:** https://iot2-english-listening-model-1.onrender.com/api/audio/version
- **Tải file MP3 hiện tại:** https://iot2-english-listening-model-1.onrender.com/api/audio/current
- **Xem tiến độ học (Chặng 7 ngày / Streak / XP):** https://iot2-english-listening-model-1.onrender.com/api/progress

---

## 1. Cấu Hình Biến Môi Trường

Thiết lập trong file `.env` (khi chạy local) hoặc **Environment Variables** (trên Render / Railway):

| Biến | Mặc định | Mô tả |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | `""` | API key cho Gemini (tầng LLM chính) |
| `GROQ_API_KEY` | `""` | API key cho Groq (tầng LLM dự phòng) |
| `STORAGE_DIR` | `storage/audio` | Thư mục lưu `current.mp3`, `version.txt` và `progress.json`. Nếu có gắn Persistent Disk/Volume (vd `/data`) nên đặt `/data/audio` |
| `DAILY_LEVEL` | `A2` | Cấp độ CEFR cho bài chạy tự động hằng ngày |
| `DAILY_DURATION` | `1 min` | Độ dài gốc (`1 min`, `1.5 min`, `1.75 min`, `2 min`) nếu không đặt `DAILY_SENTENCE_COUNT` |
| `DAILY_SENTENCE_COUNT` | *(trống)* | Tuỳ chọn: điền số nguyên (vd `10`) nếu muốn cố định số câu cho bài tự động 00:00 |

---

## 2. Cách Chạy Server

### Chạy trên Server chính thức (Render / Railway)
1. Push code mới nhất lên nhánh đang liên kết với Render/Railway và chờ deploy xong (`uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}`).
2. **Không cần** bật thêm service `worker.py` riêng, vì `main.py` đã tích hợp sẵn bộ lập lịch tự động lúc **00:00**.
3. Lưu ý nếu server vừa sleep (Render free tier), request đầu tiên có thể mất vài chục giây để khởi động lại (`cold start`).

### Chạy trên máy cá nhân (Local)
```powershell
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```
*(Muốn tự reload khi sửa code có thể thêm `--reload`.)*

---

## 3. Cơ Chế Tự Động 00:00 Mỗi Ngày

- `main.py` chạy `AsyncIOScheduler` với lịch `00:00:00` theo múi giờ **`Asia/Ho_Chi_Minh`**.
- Khi khởi động server, nếu chưa có `current.mp3` trong `STORAGE_DIR`, server sẽ tự động tạo sẵn một bài đầu tiên.
- Đúng 00:00 mỗi ngày, hàm `generate_daily_audio(is_scheduled=True)` tự động:
  1. Chọn chủ đề theo thứ trong tuần (`WEEKLY_TOPICS` trong `config.py`).
  2. Random kiểu bài giữa `dialogue` (hội thoại 2 người) và `podcast` (1 người nói).
  3. Tiến lên 1 ngày trong **Chặng 7 ngày** (`Warm-up -> Steady Flow -> Step Up -> Consolidate -> Push Pace -> Boss Challenge -> Victory Review`) và tính tốc độ/số câu phù hợp quanh tốc độ nền `comfort_rate` (lưu trong `progress.json` cùng thư mục `STORAGE_DIR`).
  4. Tạo audio MP3 thuần tiếng Anh, ghi đè thành `current.mp3` và tăng mã số trong `version.txt`.
  5. ESP32 khi kiểm tra thấy `version` mới sẽ tự tải `current.mp3` về thẻ nhớ SD và phát.

---

## 4. Thao Tác Tạo Bài Mới Để Demo (Step-by-Step Trên `/docs`)

> Đảm bảo ESP32 đã kết nối Wi-Fi và trỏ đúng domain server đang chạy.

### Bước 1: Mở Swagger UI & ghi nhớ version cũ
1. Mở trình duyệt truy cập: https://iot2-english-listening-model-1.onrender.com/docs *(hoặc `http://127.0.0.1:8000/docs` nếu chạy local)*
2. Mở endpoint **`GET /api/audio/version`** -> bấm **Try it out** -> **Execute**.
3. Ghi lại giá trị `"version"` hiện tại (ví dụ `{"version": "1794883487"}`).

---

### Bước 2: Tạo bài MP3 mới (chọn Cách A hoặc Cách B)

#### Cách A — Tuỳ chỉnh Chủ đề, Conversation/Podcast, Số câu + tải MP3 nghe thử (`POST /api/generate-lesson-audio`)
1. Mở endpoint **`POST /api/generate-lesson-audio`** -> bấm **Try it out**.
2. Ở tham số query **`sync_esp`**: giữ nguyên **`true`** *(bắt buộc để server ghi đè `current.mp3` và tăng `version` cho ESP32)*.
3. Chỉnh phần **Request body** theo ý muốn:
   ```json
   {
     "topic_detail": "Ordering coffee at a cafe",
     "cefr_level": "B2",
     "sentence_count": 10,
     "lesson_type": "conversation",
     "speech_rate": 0.9
   }
   ```
   - `topic_detail`: tự nhập chủ đề tiếng Anh bất kỳ.
   - `cefr_level`: `"A1"`, `"A2"`, `"B1"`, `"B2"`, `"C1"`, hoặc `"C2"`.
   - `sentence_count`: số lượng câu mong muốn, từ `2` đến `40` câu.
   - `lesson_type`:
     - `"conversation"` hoặc `"dialogue"`: hội thoại 2 giọng đọc (`A:` / `B:`).
     - `"podcast"`: độc thoại 1 giọng đọc.
     - `"random"`: server tự chọn ngẫu nhiên.
   - `speech_rate`: tốc độ đọc gốc (`0.5` đến `1.5`; mặc định `1.0`).
4. Bấm **Execute** và chờ vài giây để server tạo bài:
   - Kết quả trả về file MP3 trực tiếp (có nút **Download file** để nghe thử trên máy).
   - Header phản hồi có **`X-Audio-Version`** là mã version mới vừa cập nhật.

#### Cách B — Tạo nhanh kiểu Demo chen ngang (`POST /api/generate-daily-audio`)
1. Mở endpoint **`POST /api/generate-daily-audio`** -> bấm **Try it out**.
2. Tuỳ chỉnh các tham số query:
   - `custom_topic`: nhập nhanh chủ đề bất kỳ (ví dụ `"Checking in at a hotel"`).
   - `force_random_topic`: đặt `true` nếu muốn bốc ngẫu nhiên 1 chủ đề trong tuần (khi để trống `custom_topic`).
   - `lesson_type` *(tuỳ chọn)*: `"conversation"`, `"dialogue"`, `"podcast"`, hoặc `"random"`.
   - `sentence_count` *(tuỳ chọn)*: số lượng câu từ `2` đến `40`.
   - `advance_day` *(tuỳ chọn khi Demo)*: đặt `true` để nhảy sang ngày tiếp theo trong chặng 7 ngày ngay lập tức.
   - `user_action` *(tuỳ chọn khi Demo)*: `"normal"`, `"completed"`, `"too_hard"`, `"too_easy"`.
3. Bấm **Execute**:
   - Server trả về JSON chứa `"status": "success"` và trong `"data"` có `"version"`, `"topic"`, `"lesson_type"`, `"sentence_count"`, `"script"`, và `"progress"` (chặng, ngày, XP, streak, thành tựu).

#### Cách C — Sinh bài theo giả lập khung giờ (`GET /lesson/get-audio`)
- Nằm trong nhóm **`Lesson`** trên `/docs`.
- Có thể chỉnh `hour` (sáng `A2`, chiều `B1`, tối `B2`), `user_action` (`normal` / `too_hard`), `day_of_week` (`0`–`6`), `lesson_type`, `sentence_count`, và giữ `sync_esp = true`.

---

### Bước 3: Xác nhận version mới trên server
1. Gọi lại **`GET /api/audio/version`** -> **Execute**.
2. Kiểm tra giá trị `"version"` đã **lớn hơn** version ở Bước 1.
3. *(Tuỳ chọn)* Muốn tải đúng file đang cấp cho ESP32 về máy nghe thử, gọi **`GET /api/audio/current`** -> **Execute** -> **Download file**.

---

### Bước 4: ESP32 tự động tải về & phát
1. Ở chu kỳ polling tiếp theo, ESP32 gọi `GET /api/audio/version`, thấy `"version"` mới khác với version đã lưu trên thiết bị.
2. ESP32 tự gọi `GET /api/audio/current` để tải `current.mp3` mới về thẻ nhớ SD và phát bài vừa tạo.

---

## 5. Demo Tiến Độ, Phản Hồi Nút Bấm & Thành Tựu (UX Chặng 7 Ngày)

- **Xem tiến độ hiện tại (`GET /api/progress`):**
  Trả về `stage`, `day_in_stage` (`1..7`), `progress_percent`, `phase_label`, `streak_days`, `xp`, `rank`, `comfort_rate`, `badges`, `next_milestone`, và `encouragement` để hiển thị lên App/Web/OLED.
- **Gửi phản hồi nút bấm (`POST /api/progress/feedback`):**
  ```json
  {
    "action": "completed",
    "advance_day": true,
    "regenerate_audio": true
  }
  ```
  - `"completed"`: cộng XP, giữ/tăng `streak_days`, mở khoá huy hiệu (`First Step`, `3-Day Spark`, `Weekly Warrior`, `Boss Conqueror`, `Stage Finisher`, `Fast Ear`) và sang ngày tiếp theo; hoàn thành Ngày 7 sẽ nâng tốc độ nền `comfort_rate` thêm `+0.02`.
  - `"too_hard"`: hạ tốc độ nền `-0.04` và chuyển sang nhịp phục hồi (`Recovery`) mà **không trừ streak/XP**. Nếu đặt `regenerate_audio = true`, server tạo ngay `current.mp3` mới dễ nghe hơn cho ESP32 tải lại.
  - `"too_easy"`: nâng tốc độ nền `+0.03` và thưởng thêm XP.
- **Reset tiến độ khi cần demo lại từ đầu (`POST /api/progress/reset`):**
  Đưa người dùng về lại `Stage 1 - Day 1/7`.

---

## 6. Xử Lý Nhanh Khi Gặp Sự Cố

- **ESP32 không tự tải bài mới:**
  - Kiểm tra lại `GET /api/audio/version` xem `version` đã tăng chưa.
  - Nếu gọi `POST /api/generate-lesson-audio` hoặc `GET /lesson/get-audio`, đảm bảo `sync_esp` đang để `true`.
  - Đảm bảo ESP32 không trỏ nhầm URL local/server cũ, và nhớ chờ Render/Railway deploy commit mới nhất hoàn tất.
  - Nếu ESP32 báo timeout ở lần gọi đầu sau khi server ngủ trên Render, chờ 1 chu kỳ poll kế tiếp hoặc mở sẵn link `/docs` trước khi demo để đánh thức server.
- **Tạo thủ công 1 bài daily bằng script (tuỳ chọn):**
  ```powershell
  python -m scripts.run_daily_audio
  ```
