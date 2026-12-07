# Báo Cáo Tổng Quan Hệ Thống Backend — IoT English Listening Device

Tài liệu tổng hợp kiến trúc, luồng xử lý, danh sách module, API endpoints, cơ chế sinh nội dung AI/TTS, thuật toán tiến độ UX và các điểm cần lưu ý khi vận hành server cho thiết bị học nghe tiếng Anh IoT (ESP32).

---

## 1. Tổng Quan & Tech Stack

Backend đóng vai trò trung tâm tạo bài nghe tiếng Anh tự động (theo lịch 00:00 hoặc theo yêu cầu demo), chuyển đổi thành file âm thanh MP3 đa giọng đọc, quản lý phiên bản để ESP32 tự động tải về thẻ nhớ SD, đồng thời theo dõi tiến độ học tập (Chặng 7 ngày, streak, XP, huy hiệu).

| Thành phần | Công nghệ / Phiên bản | Vai trò |
| :--- | :--- | :--- |
| Web Framework | `fastapi==0.115.14`, `pydantic==2.11.7` | REST API, validate dữ liệu, Swagger UI (`/docs`) |
| ASGI Server | `uvicorn==0.35.0` | Chạy ứng dụng FastAPI (`main:app`) |
| Lập lịch tự động | `apscheduler==3.11.0` | Cronjob tạo bài mới lúc `00:00:00` (`Asia/Ho_Chi_Minh`) |
| Sinh kịch bản (LLM) | `google-genai==1.5.0`, `openai==1.99.9` (Groq) | Multi-layer fallback: Gemini -> Groq -> Fallback tĩnh |
| Chuyển văn bản thành giọng nói | `edge-tts==7.3.1` | Tổng hợp MP3 đơn giọng (`podcast`) & 2 giọng (`dialogue`) |
| Runtime triển khai | `python-3.11.11` (`Procfile` trên Railway) | Deploy dạng web service (`web: uvicorn main:app ...`) |

---

## 2. Kiến Trúc Tổng Thể & Luồng Hoạt Động

### Sơ đồ kiến trúc thành phần

```mermaid
flowchart LR
    ESP["ESP32 Hardware"] -->|"GET /api/audio/version"| API["FastAPI Server (main.py)"]
    ESP -->|"GET /api/audio/current"| API
    ESP -->|"GET /lesson/get-audio"| Router["Lesson Router (routers/lesson.py)"]
    Demo["Admin / App / Swagger (/docs)"] -->|"POST /api/generate-lesson-audio"| API
    Demo -->|"POST /api/generate-daily-audio"| API
    Demo -->|"GET /api/progress & POST /api/progress/feedback"| API
    Cron["APScheduler (00:00 VN)"] -->|"is_scheduled=True"| AudioSvc["Audio Service (services/audio_service.py)"]

    API --> AudioSvc
    Router --> VarSvc["UX & Variation Service (services/variation_service.py)"]
    AudioSvc --> VarSvc
    AudioSvc --> LLMSvc["LLM Service (services/llm_service.py)"]
    AudioSvc --> TTSSvc["TTS Service (services/tts_service.py)"]
    Router --> LLMSvc
    Router --> TTSSvc

    LLMSvc -->|"Tầng 1"| Gemini["Google Gemini"]
    LLMSvc -->|"Tầng 2"| Groq["Groq OpenAI-Compatible API"]
    TTSSvc --> Edge["Microsoft Edge TTS"]

    AudioSvc -->|"Atomic Write"| Store["Storage (current.mp3, version.txt)"]
    VarSvc -->|"Atomic Write"| Progress["Storage (progress.json)"]
```

### Luồng đồng bộ MP3 tự động về ESP32

```mermaid
sequenceDiagram
    participant Trigger as "Cron 00:00 / Swagger / Feedback"
    participant AudioSvc as "audio_service.py"
    participant AI as "LLM + Edge-TTS"
    participant Disk as "STORAGE_DIR"
    participant ESP as "ESP32"

    Trigger->>AudioSvc: Tạo bài mới (hoặc regenerate)
    AudioSvc->>AI: Sinh script + tổng hợp bytes MP3
    AI-->>AudioSvc: Trả về audio_bytes (non-empty)
    AudioSvc->>Disk: Ghi tạm + os.replace -> current.mp3
    AudioSvc->>Disk: Tăng version = max(now, old+1) -> version.txt
    loop Polling định kỳ
        ESP->>Disk: GET /api/audio/version (no-store)
        Disk-->>ESP: {"version": "1796624033"}
    end
    Note over ESP: Phát hiện version mới khác version đang lưu
    ESP->>Disk: GET /api/audio/current (no-store)
    Disk-->>ESP: Tải current.mp3 về thẻ SD & phát
```

---

## 3. Cấu Trúc Thư Mục & Trách Nhiệm Các Module

| File | Trách nhiệm chính |
| :--- | :--- |
| [main.py](main.py) | Khởi tạo `FastAPI`, `lifespan` + `AsyncIOScheduler` (00:00 VN), định nghĩa `LessonRequest`, `FeedbackRequest`, các endpoint `/api/*`, header chống cache `NO_CACHE_HEADERS`. |
| [routers/lesson.py](routers/lesson.py) | Router `/lesson/get-audio` chọn chủ đề theo ngày VN, CEFR & tốc độ gốc theo khung giờ (`5-11h`: `A2`, `12-17h`: `B1`, còn lại: `B2`), kết hợp tiến độ Chặng 7 ngày và `sync_esp`. |
| [config.py](config.py) | Nạp `.env` (an toàn khi thiếu `python-dotenv`), cấu hình `GEMINI_API_KEY`, `GROQ_API_KEY`, `STORAGE_DIR`, `DAILY_*` và bảng chủ đề 7 ngày `WEEKLY_TOPICS`. |
| [services/audio_service.py](services/audio_service.py) | Điều phối tạo bài hằng ngày/demo (`generate_daily_audio`), ghi nguyên tử (`_atomic_write_bytes`, `_atomic_write_text`) có `asyncio.Lock` qua `save_current_audio()`, đảm bảo `version.txt` luôn tăng đơn điệu (`get_current_version()`). |
| [services/llm_service.py](services/llm_service.py) | Chuẩn hoá `lesson_type` (`resolve_lesson_type`: `"conversation"`/`"dialogue"` -> `"dialogue"`), tạo prompt theo CEFR + số câu, gọi LLM đa tầng + làm sạch markdown/ngoặc (`_sanitize_llm_script`). |
| [services/tts_service.py](services/tts_service.py) | Làm sạch text (`_clean_spoken_text`), chuyển tốc độ sang phần trăm Edge-TTS (`_rate_to_edge_percentage`), đọc 1 giọng (`podcast`) hoặc ghép 2 giọng A/B (`dialogue`). |
| [services/variation_service.py](services/variation_service.py) | Động cơ tiến độ UX Chặng 7 ngày (`STAGE_PHASES`), lưu trữ `progress.json` thread-safe, tính streak, XP, cấp bậc (`RANK_TIERS`), huy hiệu (`BADGE_CATALOG`) và phản hồi thích ứng. |
| [worker.py](worker.py) | Worker độc lập chạy scheduler 00:00 (hiện tại `main.py` đã tích hợp sẵn nên chỉ dùng nếu tách service). |
| [scripts/run_daily_audio.py](scripts/run_daily_audio.py) | Script CLI chạy thủ công 1 lần quy trình `generate_daily_audio(is_scheduled=True)`. |
| [Procfile](Procfile), [requirements.txt](requirements.txt), [runtime.txt](runtime.txt) | Cấu hình deploy Railway và danh sách thư viện/runtime Python. |

---

## 4. Danh Sách Toàn Bộ API Endpoints

| Method | Endpoint | Đối tượng gọi | Tham số chính | Phản hồi / Ghi chú |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/` | Healthcheck | — | JSON `{"status": "ok", ...}` |
| `GET` | `/api/audio/version` | ESP32 (polling) | — | JSON tối giản `{"version": "..."}` kèm header `Cache-Control: no-store` |
| `GET` | `/api/audio/current` | ESP32 / Admin | — | Trả `current.mp3` (`audio/mpeg`, `no-store`); tự tạo bù nếu thiếu file |
| `POST` | `/api/generate-daily-audio` | Demo / Admin | `custom_topic`, `force_random_topic`, `lesson_type`, `sentence_count`, `advance_day`, `user_action` | Cập nhật `current.mp3` + `version.txt`, trả JSON `data` (gồm `version`, `script`, `progress`) |
| `POST` | `/api/generate-lesson-audio` | Demo / Client | Body `LessonRequest` (`topic_detail`, `cefr_level`, `sentence_count` 2–40, `lesson_type`, `speech_rate`) + query `sync_esp=true` | Trả trực tiếp bytes MP3 + header `X-Audio-Version` & bộ `X-*` tiến độ; mặc định đồng bộ ESP32 |
| `POST` | `/api/generate-lesson` | Client / Test text | Body `LessonRequest` | Chỉ sinh kịch bản text + metadata `progress`, không tạo MP3 |
| `GET` | `/lesson/get-audio` | ESP32 / Client | `hour`, `user_action`, `day_of_week`, `lesson_type`, `sentence_count`, `sync_esp=true` | Tự chọn CEFR/tốc độ theo giờ, trả MP3 + header `X-CEFR-Level`, `X-Lesson-Topic`, `X-*` tiến độ |
| `GET` | `/api/progress` | App / Web / OLED | — | Trả snapshot tiến độ Chặng 7 ngày, streak, XP, cấp bậc, huy hiệu, mục tiêu tiếp theo |
| `POST` | `/api/progress/feedback` | ESP32 button / App | Body `FeedbackRequest` (`action`: `completed` \| `too_hard` \| `too_easy`, `advance_day`, `regenerate_audio`) | Cập nhật XP/streak/tốc độ nền, tuỳ chọn tạo lại `current.mp3` ngay |
| `POST` | `/api/progress/reset` | Demo / QA | — | Reset tiến độ về `Stage 1 - Day 1/7` |

---

## 5. Tầng AI Sinh Kịch Bản & Chuyển Giọng Nói (TTS)

### Cơ chế Fallback LLM 3 tầng ([services/llm_service.py](services/llm_service.py))
1. **Tầng 1 — Google Gemini** (`timeout=10.0s` mỗi model): lần lượt thử `gemini-3.8-flash` -> `gemini-3.7-flash` -> `gemini-3.5-flash`.
2. **Tầng 2 — Groq** (`timeout=12.0s` mỗi model, `temperature=0.4`, `max_tokens` co giãn từ `500` đến `2500` theo `sentence_count * 45`): thử `GROQ_MODEL` (mặc định `qwen/qwen3.8-27b`) -> `openai/gpt-oss-20b` -> `openai/gpt-oss-120b`.
3. **Tầng 3 — Fallback tĩnh an toàn**: trả kịch bản mẫu theo `topic_detail` (tách riêng format `A:/B:` cho hội thoại và văn xuôi cho podcast) để server không bao giờ gãy luồng tạo audio.

### Chuẩn hoá & Tổng hợp giọng đọc ([services/tts_service.py](services/tts_service.py))
- `podcast`: dùng 1 giọng `en-US-AriaNeural`.
- `dialogue` (bao gồm cả input `"conversation"`): tách từng dòng theo nhãn `A:` / `B:` (hoặc `Person A/B`, `Speaker A/B`), ghép luân phiên `en-US-AriaNeural` (A) và `en-US-GuyNeural` (B).
- Làm sạch toàn bộ ký tự markdown (`*`, `#`, `_`, `` ` ``, `~`), ghi chú trong ngoặc `[...]` / `(...)` trước khi đọc.

---

## 6. Cơ Chế Lưu Trữ, Versioning & Chống Cache Cho ESP32

- **Vị trí lưu trữ:** đọc từ biến môi trường `STORAGE_DIR` (mặc định `storage/audio`; khuyến nghị `/data/audio` khi mount Volume trên Railway).
- **An toàn ghi đè (`save_current_audio`):**
  - Khoá đồng thời theo event loop (`WeakKeyDictionary[AbstractEventLoop, asyncio.Lock]`).
  - Chỉ ghi khi `audio_bytes` khác rỗng; không xoá `current.mp3` cũ trước khi tạo xong bài mới (tránh mất file nếu LLM/TTS lỗi giữa chừng).
  - Ghi qua file tạm `.tmp` rồi `os.replace()` lên `current.mp3` và `version.txt`.
- **Version đơn điệu:** tính `max(int(time.time()), old_version + 1)`, giữ dạng chuỗi số Unix timestamp 10 chữ số (tương thích cả so sánh chuỗi lẫn `int32` trên ESP32) và đảm bảo luôn tăng ngay cả khi gọi liên tiếp trong 1 giây hoặc lệch đồng hồ.
- **Chống cache:** `/api/audio/version`, `/api/audio/current` và `/api/progress` đều gắn `Cache-Control: no-store, no-cache, must-revalidate, max-age=0`, `Pragma: no-cache`, `Expires: 0`.
- **Tương thích ESP32:** MP3 hoàn toàn thuần nội dung bài học (không chèn lời dẫn TTS); toàn bộ header tiến độ `X-*` đều là ASCII (`latin-1` safe).

---

## 7. Động Cơ Tiến Độ UX Chặng 7 Ngày (`services/variation_service.py`)

Thay thế sóng tam giác cũ bằng đường cong bất đối xứng **7 ngày / chặng** xung quanh tốc độ nền cá nhân `comfort_rate` (lưu trong `progress.json`):
- **Nhịp chặng:** `Warm-up (-0.05)` -> `Steady Flow (0.00)` -> `Step Up (+0.04)` -> `Consolidate (+0.04, giữ nhịp để thích nghi)` -> `Push Pace (+0.08)` -> `Boss Challenge (+0.13, bài gọn -1 câu)` -> `Victory Review (+0.02, câu dài +2 củng cố thành tựu)`.
- **Thăng cấp liên chặng:** hoàn thành Ngày 7 tăng `stage` lên +1 và tự nâng `comfort_rate` thêm `+0.02` (nếu chặng đó không bấm `too_hard` ở chế độ auto-daily, hoặc luôn nâng khi chủ động hoàn thành qua feedback).
- **Cơ chế giữ chân:** 4 cấp bậc (`Listener Novice`, `Steady Explorer`, `Fluent Challenger`, `Audio Master`), 6 huy hiệu (`First Step`, `3-Day Spark`, `Weekly Warrior`, `Boss Conqueror`, `Stage Finisher`, `Fast Ear`), bảo vệ streak khi người dùng bấm `too_hard`.

---

## 8. Lưu Ý Kỹ Thuật & Vận Hành

> [!WARNING]
> **Thiếu `python-dotenv` trong `requirements.txt`:** [config.py](config.py#L3-L7) đã được bọc `try/except ImportError` nên server trên Railway sẽ **không crash** khi deploy bằng [requirements.txt](requirements.txt). Tuy nhiên ở local, nếu chạy bằng môi trường chưa cài `python-dotenv`, file `.env` sẽ không tự nạp.

> [!NOTE]
> **Trạng thái file phụ trợ & kiểm thử:**
> - [test_local.py](test_local.py#L2-L3) vẫn import `generate_english_lesson` và `text_to_speech_bytes` từ phiên bản đầu (không còn tồn tại trong `services/llm_service.py` và `services/tts_service.py`), trong khi [test_server.py](test_server.py) gọi `GET /lesson/get-audio` vẫn tương thích.
> - [services/llm_service.py](services/llm_service.py#L121-L153) đang cấu hình các model `gemini-3.8-flash` / `qwen/qwen3.8-27b`; nếu gặp lỗi model không tồn tại trên API key thực tế, hệ thống sẽ tự rơi xuống các model dự phòng hoặc fallback tĩnh.
> - Trên Railway, **không** cần chạy thêm service `worker.py` song song với `web` vì [main.py](main.py) đã chạy sẵn `AsyncIOScheduler` và nên mount Volume vào `STORAGE_DIR` (vd `/data/audio`) để không mất `current.mp3`, `version.txt` và `progress.json` sau mỗi lần redeploy.
