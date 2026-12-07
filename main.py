from contextlib import asynccontextmanager
from typing import Literal
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from routers.lesson import router as lesson_router
from services.audio_service import (
    ensure_storage_dir,
    generate_daily_audio,
    get_current_version,
    save_current_audio,
)
from services.llm_service import generate_smart_lesson, resolve_lesson_type
from services.tts_service import text_to_speech_multivoice
from services.variation_service import dynamic_speech_rate

scheduler = AsyncIOScheduler()
NO_CACHE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        storage_dir = ensure_storage_dir()

        if not (storage_dir / "current.mp3").exists():
            print("🔄 No daily audio found yet; generating on startup...")
            await generate_daily_audio()
        else:
            get_current_version()

        # Lịch tự động 0h00 mỗi ngày (chế độ bình thường)
        scheduler.add_job(
            generate_daily_audio,
            trigger=CronTrigger(
                hour=0,
                minute=0,
                second=0,
                timezone=ZoneInfo("Asia/Ho_Chi_Minh")
            ),
            id="daily_audio_job",
            replace_existing=True
        )
        scheduler.start()
        print("✅ Scheduler started; daily audio will generate at 00:00 Asia/Ho_Chi_Minh")
        yield
    finally:
        scheduler.shutdown()
        print("✅ Scheduler shutdown")


app = FastAPI(
    title="IoT English Listening Device API",
    description="Backend chính thức cho thiết bị học tiếng Anh IoT",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(lesson_router)
app.state.lesson_counter = 0


class LessonRequest(BaseModel):
    topic_detail: str = Field(
        default="Ordering coffee at a cafe",
        min_length=1,
        description="Chủ đề bài học tiếng Anh (ví dụ: 'Checking in at a hotel', 'Job interview')",
    )
    cefr_level: Literal["A1", "A2", "B1", "B2", "C1", "C2"] = Field(
        default="A2",
        description="Trình độ tiếng Anh theo khung CEFR",
    )
    sentence_count: int = Field(
        default=8,
        ge=2,
        le=40,
        description="Số lượng câu muốn tạo (2 - 40 câu)",
    )
    lesson_type: Literal["dialogue", "conversation", "podcast", "random"] = Field(
        default="random",
        description="'dialogue' hoặc 'conversation' (hội thoại 2 người), 'podcast' (độc thoại 1 người), hoặc 'random'",
    )
    speech_rate: float = Field(
        default=1.0,
        ge=0.5,
        le=1.5,
        description="Tốc độ đọc (0.8 = chậm, 1.0 = bình thường, 1.2 = nhanh)",
    )


async def _build_lesson_from_request(request: LessonRequest) -> tuple[str, dict, float]:
    chosen_type = resolve_lesson_type(request.lesson_type)
    app.state.lesson_counter += 1
    variation_step = app.state.lesson_counter

    result = await generate_smart_lesson(
        topic_detail=request.topic_detail,
        cefr_level=request.cefr_level,
        lesson_type=chosen_type,
        variation_step=variation_step,
        sentence_count=request.sentence_count,
    )

    dynamic_rate = dynamic_speech_rate(
        base_rate=request.speech_rate,
        step=variation_step,
        spread=0.18,
        phase=0.25,
    )
    return chosen_type, result, dynamic_rate


@app.post("/api/generate-lesson")
async def generate_lesson_endpoint(request: LessonRequest):
    try:
        chosen_type, result, dynamic_rate = await _build_lesson_from_request(request)

        return {
            "status": "success",
            "lesson_type": chosen_type,
            "level": request.cefr_level,
            "sentence_count": result.get("sentence_count", request.sentence_count),
            "speech_rate": dynamic_rate,
            "content": result["script"],
        }

    except Exception as e:
        print(f"❌ Lỗi tại endpoint generate-lesson: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/generate-lesson-audio")
async def generate_lesson_audio_endpoint(
    request: LessonRequest,
    sync_esp: bool = Query(
        default=True,
        description="True (mặc định): Lưu thành current.mp3 và cập nhật version để ESP32 tự động tải về phát."
    )
):
    try:
        chosen_type, result, dynamic_rate = await _build_lesson_from_request(request)

        script = result["script"]
        audio_bytes = await text_to_speech_multivoice(
            script_text=script,
            is_dialogue=(chosen_type == "dialogue"),
            speech_rate=dynamic_rate
        )

        headers = {
            "X-Lesson-Type": chosen_type,
            "X-Sentence-Count": str(result.get("sentence_count", request.sentence_count)),
        }
        if sync_esp:
            _, version_id = await save_current_audio(audio_bytes)
            headers["X-Audio-Version"] = version_id

        return Response(content=audio_bytes, media_type="audio/mpeg", headers=headers)

    except Exception as e:
        print(f"❌ Lỗi audio endpoint: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/generate-daily-audio")
async def generate_daily_audio_endpoint(
    custom_topic: str | None = Query(
        default=None,
        description="(Dùng khi Demo) Nhập chủ đề bất kỳ để ép tạo bài mới ngay lập tức. Để trống nếu chạy theo lịch 0h00."
    ),
    force_random_topic: bool = Query(
        default=False,
        description="(Dùng khi Demo) Đặt True nếu muốn random chủ đề khác trong tuần mà không cần tự gõ."
    ),
    lesson_type: Literal["dialogue", "conversation", "podcast", "random"] | None = Query(
        default=None,
        description="(Tuỳ chọn khi Demo) Chọn 'dialogue'/'conversation', 'podcast', hoặc 'random'."
    ),
    sentence_count: int | None = Query(
        default=None,
        ge=2,
        le=40,
        description="(Tuỳ chọn khi Demo) Số lượng câu muốn tạo (2 - 40 câu)."
    ),
):
    """
    - Bình thường 0h00 Cronjob gọi vào (không truyền tham số) -> Lấy đúng chủ đề của ngày hôm đó.
    - Khi Demo: Nhập custom_topic / lesson_type / sentence_count hoặc bật force_random_topic=True -> Tạo bài mới chen ngang ngay lập tức!
    """
    try:
        info = await generate_daily_audio(
            custom_topic=custom_topic,
            force_random_topic=force_random_topic,
            lesson_type=lesson_type,
            sentence_count=sentence_count,
        )
        return {
            "status": "success",
            "message": "Daily audio generated and overwritten successfully.",
            "data": info
        }
    except Exception as e:
        print(f"❌ Lỗi khi generate daily audio: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/audio/version")
async def get_audio_version():
    """Endpoint nhẹ để ESP32 kiểm tra xem trên Server vừa có bản MP3 mới (do 0h00 hoặc do Demo) hay chưa"""
    return JSONResponse(
        content={"version": get_current_version()},
        headers=NO_CACHE_HEADERS,
    )


@app.get("/api/audio/current")
async def get_current_audio():
    """Endpoint để ESP32 tải file current.mp3 về thẻ nhớ SD"""
    storage_dir = ensure_storage_dir()
    file_path = storage_dir / "current.mp3"

    if not file_path.exists():
        print("⚠️ current.mp3 missing on request, generating now...")
        await generate_daily_audio()

    return FileResponse(
        file_path,
        media_type="audio/mpeg",
        filename="current.mp3",
        headers=NO_CACHE_HEADERS,
    )


@app.get("/")
async def root():
    return {
        "status": "ok",
        "message": "IoT English Listening Device Backend is running."
    }