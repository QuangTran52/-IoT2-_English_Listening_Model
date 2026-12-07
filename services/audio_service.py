import asyncio
import datetime
import os
import random
import time
from pathlib import Path
from uuid import uuid4
from weakref import WeakKeyDictionary
from zoneinfo import ZoneInfo

from config import (
    STORAGE_DIR,
    DAILY_LEVEL,
    DAILY_DURATION,
    DAILY_SENTENCE_COUNT,
    DAILY_LESSON_TYPE,
    WEEKLY_TOPICS,
)
from services.llm_service import generate_smart_lesson, resolve_lesson_type
from services.tts_service import text_to_speech_multivoice
from services.variation_service import (
    apply_daily_step,
    apply_user_feedback,
    compute_adaptive_lesson_plan,
    load_progress,
)

_audio_write_locks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = WeakKeyDictionary()


def _get_audio_write_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _audio_write_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _audio_write_locks[loop] = lock
    return lock


def ensure_storage_dir() -> Path:
    raw_dir = os.getenv("STORAGE_DIR", STORAGE_DIR)
    storage_dir = Path(raw_dir)
    if not storage_dir.is_absolute():
        storage_dir = Path(__file__).resolve().parent.parent / storage_dir

    storage_dir.mkdir(parents=True, exist_ok=True)
    return storage_dir


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    tmp_path = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _atomic_write_text(target: Path, text: str) -> None:
    tmp_path = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        tmp_path.write_text(text, encoding="utf-8")
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def cleanup_old_mp3(exclude_filename: str | None = None) -> None:
    storage_dir = ensure_storage_dir()
    for file in storage_dir.glob("*.mp3"):
        if exclude_filename and file.name == exclude_filename:
            continue
        try:
            file.unlink()
            print(f"🗑️ Deleted old audio: {file.name}")
        except Exception as e:
            print(f"⚠️ Cannot delete {file.name}: {e}")


def get_current_version() -> str:
    """Đọc mã version hiện tại; nếu thiếu version.txt nhưng đã có current.mp3 thì tự khởi tạo."""
    storage_dir = ensure_storage_dir()
    version_file = storage_dir / "version.txt"
    audio_file = storage_dir / "current.mp3"

    if version_file.exists():
        version = version_file.read_text(encoding="utf-8").strip()
        if version:
            return version

    if audio_file.exists():
        fallback_version = str(max(int(time.time()), int(audio_file.stat().st_mtime)))
        _atomic_write_text(version_file, fallback_version)
        return fallback_version

    return "0"


async def save_current_audio(audio_bytes: bytes) -> tuple[Path, str]:
    """Lưu đè current.mp3 an toàn và tăng version.txt để ESP32 phát hiện file mới."""
    if not audio_bytes:
        raise ValueError("Generated audio is empty; skipping overwrite of current.mp3.")

    storage_dir = ensure_storage_dir()
    out_file = storage_dir / "current.mp3"
    version_file = storage_dir / "version.txt"

    async with _get_audio_write_lock():
        old_version = 0
        if version_file.exists():
            try:
                old_version = int(version_file.read_text(encoding="utf-8").strip())
            except ValueError:
                old_version = 0

        version_id = str(max(int(time.time()), old_version + 1))

        _atomic_write_bytes(out_file, audio_bytes)
        cleanup_old_mp3(exclude_filename="current.mp3")
        _atomic_write_text(version_file, version_id)

    print(f"✅ Saved new audio: {out_file} (Version: {version_id})")
    return out_file, version_id


async def generate_daily_audio(
    custom_topic: str | None = None,
    force_random_topic: bool = False,
    lesson_type: str | None = None,
    sentence_count: int | None = None,
    is_scheduled: bool = False,
    advance_day: bool = False,
    user_action: str = "normal",
) -> dict:
    """
    - Khi chạy tự động lúc 0h00 (is_scheduled=True): Tự động chuyển ngày trong chặng 7 ngày, lấy chủ đề theo Thứ.
    - Khi chạy Demo chen ngang: Có thể truyền custom_topic, lesson_type, sentence_count, advance_day, user_action.
    """
    now_vn = datetime.datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
    today_vn = now_vn.date()

    # 1. Chọn chủ đề
    if custom_topic and custom_topic.strip():
        topic = custom_topic.strip()
    elif force_random_topic:
        topic = random.choice(list(WEEKLY_TOPICS.values()))
    else:
        topic = WEEKLY_TOPICS.get(now_vn.weekday(), "Daily conversation and greeting")

    # 2. Xử lý kiểu bài (dialogue / conversation / podcast / random)
    chosen_type = resolve_lesson_type(lesson_type or DAILY_LESSON_TYPE)

    # 3. Cập nhật / tính kế hoạch tốc độ & số câu theo UX 7 ngày
    duration_count_map = {"1 min": 6, "1.5 min": 8, "1.75 min": 10, "2 min": 12}
    base_count = DAILY_SENTENCE_COUNT if DAILY_SENTENCE_COUNT is not None else duration_count_map.get(DAILY_DURATION, 6)

    normalized_action = (user_action or "normal").strip().lower()
    if normalized_action in ("completed", "too_easy", "too_hard"):
        state, unlocked = apply_user_feedback(normalized_action, advance_day=advance_day, today=today_vn)
    elif is_scheduled or advance_day:
        state, unlocked = apply_daily_step(advance_day=advance_day, today=today_vn)
    else:
        state, unlocked = load_progress(), []

    plan = compute_adaptive_lesson_plan(
        base_rate=1.0,
        base_count=base_count,
        user_action=normalized_action,
        progress_state=state,
        newly_unlocked=unlocked,
        use_comfort_rate=True,
    )

    target_sentence_count = sentence_count if sentence_count is not None else plan["sentence_count"]
    speech_rate = plan["speech_rate"]

    print(
        f"🚀 [Generate Audio] Stage {plan['stage']} Day {plan['day_in_stage']}/{plan['stage_length']} "
        f"({plan['phase_label']}) | Kiểu: {chosen_type} | Rate: {speech_rate} | "
        f"Câu: {target_sentence_count} | Chủ đề: {topic}"
    )

    # 4. Gọi LLM sinh kịch bản
    result = await generate_smart_lesson(
        topic_detail=topic,
        cefr_level=DAILY_LEVEL,
        target_duration=DAILY_DURATION,
        lesson_type=chosen_type,
        variation_step=plan["day_in_stage"] - 1,
        sentence_count=target_sentence_count,
    )

    # 5. Chuyển kịch bản thành giọng nói MP3
    audio_bytes = await text_to_speech_multivoice(
        script_text=result["script"],
        is_dialogue=(chosen_type == "dialogue"),
        speech_rate=speech_rate
    )

    # 6. Lưu đè current.mp3 mới và cập nhật mã version (timestamp) cho ESP32
    out_file, version_id = await save_current_audio(audio_bytes)

    return {
        "file": str(out_file),
        "version": version_id,
        "topic": topic,
        "lesson_type": chosen_type,
        "speech_rate": speech_rate,
        "sentence_count": result.get("sentence_count", target_sentence_count),
        "script": result["script"],
        "progress": plan,
    }