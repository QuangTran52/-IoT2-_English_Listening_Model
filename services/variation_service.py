import datetime
import json
import os
import threading
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from config import STORAGE_DIR

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
_PROGRESS_LOCK = threading.Lock()

STAGE_LENGTH = 7

STAGE_PHASES: dict[int, dict] = {
    1: {
        "phase": "warmup",
        "label": "Warm-up",
        "difficulty_tag": "Easy",
        "speed_offset": -0.05,
        "sentence_delta": -1,
        "hint": "Khởi động nhẹ nhàng để bắt nhịp tự tin",
    },
    2: {
        "phase": "steady",
        "label": "Steady Flow",
        "difficulty_tag": "Balanced",
        "speed_offset": 0.00,
        "sentence_delta": 0,
        "hint": "Tốc độ chuẩn cá nhân giúp nghe rõ ý chính",
    },
    3: {
        "phase": "step_up",
        "label": "Step Up",
        "difficulty_tag": "Challenging",
        "speed_offset": 0.04,
        "sentence_delta": 1,
        "hint": "Tăng nhẹ tốc độ và độ dài để mở rộng phản xạ",
    },
    4: {
        "phase": "consolidate",
        "label": "Consolidate",
        "difficulty_tag": "Balanced",
        "speed_offset": 0.04,
        "sentence_delta": 0,
        "hint": "Giữ ổn định tốc độ để não thích nghi, tránh bị ngợp",
    },
    5: {
        "phase": "push",
        "label": "Push Pace",
        "difficulty_tag": "Challenging",
        "speed_offset": 0.08,
        "sentence_delta": 1,
        "hint": "Đẩy nhịp thêm một bậc trước ngày thử thách",
    },
    6: {
        "phase": "boss_challenge",
        "label": "Boss Challenge",
        "difficulty_tag": "Peak",
        "speed_offset": 0.13,
        "sentence_delta": -1,
        "hint": "Thử thách tốc độ cao trong bài ngắn gọn để bứt phá",
    },
    7: {
        "phase": "victory_review",
        "label": "Victory Review",
        "difficulty_tag": "Reward",
        "speed_offset": 0.02,
        "sentence_delta": 2,
        "hint": "Nhịp vừa phải, câu dài hơn để củng cố thành tựu tuần",
    },
}

BADGE_CATALOG: dict[str, dict[str, str]] = {
    "first_step": {
        "id": "first_step",
        "name": "First Step",
        "description": "Hoàn thành bài nghe đầu tiên",
    },
    "streak_3": {
        "id": "streak_3",
        "name": "3-Day Spark",
        "description": "Duy trì chuỗi luyện nghe 3 ngày liên tiếp",
    },
    "streak_7": {
        "id": "streak_7",
        "name": "Weekly Warrior",
        "description": "Duy trì chuỗi luyện nghe 7 ngày liên tiếp",
    },
    "boss_conqueror": {
        "id": "boss_conqueror",
        "name": "Boss Conqueror",
        "description": "Vượt qua ngày Boss Challenge (Ngày 6)",
    },
    "stage_finisher": {
        "id": "stage_finisher",
        "name": "Stage Finisher",
        "description": "Hoàn thành trọn vẹn một chặng 7 ngày",
    },
    "fast_ear": {
        "id": "fast_ear",
        "name": "Fast Ear",
        "description": "Đạt tốc độ nền cá nhân từ 1.10x trở lên",
    },
}

RANK_TIERS: list[tuple[int, str, str]] = [
    (1000, "Audio Master", "Làm chủ"),
    (500, "Fluent Challenger", "Chinh phục"),
    (200, "Steady Explorer", "Bền bỉ"),
    (0, "Listener Novice", "Khởi hành"),
]


def _default_progress_state() -> dict:
    return {
        "stage": 1,
        "day_in_stage": 1,
        "comfort_rate": 1.0,
        "streak_days": 0,
        "xp": 0,
        "total_completed": 0,
        "last_active_date": None,
        "last_daily_date": None,
        "last_action": "normal",
        "had_too_hard_in_stage": False,
        "badges": [],
    }


def _get_progress_file() -> Path:
    raw_dir = os.getenv("STORAGE_DIR", STORAGE_DIR)
    storage_dir = Path(raw_dir)
    if not storage_dir.is_absolute():
        storage_dir = Path(__file__).resolve().parent.parent / storage_dir
    storage_dir.mkdir(parents=True, exist_ok=True)
    return storage_dir / "progress.json"


def _atomic_write_json(target: Path, data: dict) -> None:
    tmp_path = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _normalize_state(raw: dict | None) -> dict:
    base = _default_progress_state()
    if not isinstance(raw, dict):
        return base

    base["stage"] = max(1, int(raw.get("stage", 1)))
    day = int(raw.get("day_in_stage", 1))
    base["day_in_stage"] = max(1, min(STAGE_LENGTH, day))
    base["comfort_rate"] = round(max(0.75, min(1.35, float(raw.get("comfort_rate", 1.0)))), 2)
    base["streak_days"] = max(0, int(raw.get("streak_days", 0)))
    base["xp"] = max(0, int(raw.get("xp", 0)))
    base["total_completed"] = max(0, int(raw.get("total_completed", 0)))
    base["last_active_date"] = raw.get("last_active_date")
    base["last_daily_date"] = raw.get("last_daily_date")
    base["last_action"] = str(raw.get("last_action", "normal"))
    base["had_too_hard_in_stage"] = bool(raw.get("had_too_hard_in_stage", False))

    raw_badges = raw.get("badges", [])
    if isinstance(raw_badges, list):
        base["badges"] = [b for b in dict.fromkeys(raw_badges) if b in BADGE_CATALOG]
    return base


def _read_state_unlocked(path: Path) -> dict:
    if not path.exists():
        return _default_progress_state()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return _normalize_state(raw)
    except (OSError, ValueError, TypeError):
        return _default_progress_state()


def load_progress() -> dict:
    with _PROGRESS_LOCK:
        return _read_state_unlocked(_get_progress_file())


def progress_headers(plan: dict) -> dict[str, str]:
    """Tạo bộ HTTP Header thuần ASCII mô tả tiến độ UX cho ESP32 / App."""
    return {
        "X-Stage": str(plan["stage"]),
        "X-Stage-Day": f"{plan['day_in_stage']}/{plan['stage_length']}",
        "X-Stage-Phase": str(plan["phase_label"]),
        "X-Difficulty-Tag": str(plan["difficulty_tag"]),
        "X-Progress-Percent": str(plan["progress_percent"]),
        "X-Streak-Days": str(plan["streak_days"]),
        "X-XP": str(plan["xp"]),
        "X-Comfort-Rate": str(plan["comfort_rate"]),
        "X-Rank": str(plan["rank"]),
    }


def _today_vn() -> datetime.date:
    return datetime.datetime.now(VN_TZ).date()


def get_stage_phase(day_in_stage: int) -> dict:
    clamped_day = ((max(1, day_in_stage) - 1) % STAGE_LENGTH) + 1
    return dict(STAGE_PHASES[clamped_day])


def get_rank_info(xp: int) -> dict[str, object]:
    for threshold, title, label_vi in RANK_TIERS:
        if xp >= threshold:
            return {"title": title, "label": label_vi, "xp": xp}
    return {"title": "Listener Novice", "label": "Khởi hành", "xp": xp}


def _next_milestone_info(state: dict) -> dict | None:
    day = state["day_in_stage"]
    badges = set(state["badges"])

    if "first_step" not in badges:
        return {"id": "first_step", "name": "First Step", "hint": "Hoàn thành bài nghe đầu tiên"}
    if day < 6:
        return {
            "id": "boss_challenge",
            "name": "Boss Challenge",
            "hint": f"Còn {6 - day} ngày nữa tới thử thách Boss (Ngày 6/7)",
        }
    if day == 6:
        return {
            "id": "boss_conqueror",
            "name": "Boss Conqueror",
            "hint": "Hoàn thành bài hôm nay để chinh phục Boss Challenge!",
        }
    if day == 7:
        return {
            "id": "stage_finisher",
            "name": f"Hoàn thành Chặng {state['stage']}",
            "hint": "Hoàn thành hôm nay để lên Chặng mới và tăng nhẹ tốc độ nền!",
        }
    return None


def _build_encouragement(state: dict, phase_info: dict, newly_unlocked: list[dict]) -> str:
    if newly_unlocked:
        names = ", ".join(b["name"] for b in newly_unlocked)
        return (
            f"Mở khoá thành tựu mới: {names}! "
            f"Bạn đang ở Chặng {state['stage']} - Ngày {state['day_in_stage']}/{STAGE_LENGTH}."
        )

    day = state["day_in_stage"]
    pct = round((day / STAGE_LENGTH) * 100)
    if state["last_action"] == "too_hard":
        return (
            f"Đã hạ nhịp về mức dễ chịu ({state['comfort_rate']}x) để bạn nghe thoải mái hơn. "
            f"Chuỗi {state['streak_days']} ngày vẫn được giữ nguyên!"
        )
    if day == 6:
        return (
            f"Chặng {state['stage']} - Ngày 6/7 ({pct}%): Boss Challenge! "
            "Tốc độ nhanh hơn nhưng bài gọn lại — thử sức nào!"
        )
    if day == 7:
        return (
            f"Chặng {state['stage']} - Ngày 7/7 ({pct}%): Victory Review! "
            "Hoàn thành hôm nay để tổng kết tuần và nâng tốc độ nền sang Chặng mới."
        )
    return (
        f"Chặng {state['stage']} - Ngày {day}/{STAGE_LENGTH} ({pct}%): "
        f"{phase_info['label']} — {phase_info['hint']}."
    )


def compute_adaptive_lesson_plan(
    base_rate: float = 1.0,
    base_count: int = 6,
    user_action: str = "normal",
    progress_state: dict | None = None,
    newly_unlocked: list[dict] | None = None,
    use_comfort_rate: bool = True,
) -> dict:
    """
    Tính tốc độ đọc, số câu và metadata UX theo mô hình Chặng 7 ngày + Tốc độ nền cá nhân.
    """
    state = _normalize_state(progress_state) if progress_state is not None else load_progress()
    phase_info = get_stage_phase(state["day_in_stage"])
    unlocked = newly_unlocked or []

    anchor_rate = state["comfort_rate"] if use_comfort_rate else base_rate
    speed_offset = phase_info["speed_offset"]
    sentence_delta = phase_info["sentence_delta"]
    difficulty_tag = phase_info["difficulty_tag"]

    if user_action == "too_hard" or (user_action == "normal" and state["last_action"] == "too_hard"):
        speed_offset = min(speed_offset, -0.06)
        sentence_delta = min(sentence_delta, -1)
        difficulty_tag = "Recovery"

    speech_rate = round(max(0.70, min(1.40, anchor_rate + speed_offset)), 2)
    sentence_count = max(4, min(40, int(base_count) + sentence_delta))
    progress_percent = round((state["day_in_stage"] / STAGE_LENGTH) * 100)
    rank = get_rank_info(state["xp"])

    return {
        "speech_rate": speech_rate,
        "sentence_count": sentence_count,
        "stage": state["stage"],
        "day_in_stage": state["day_in_stage"],
        "stage_length": STAGE_LENGTH,
        "progress_percent": progress_percent,
        "phase": phase_info["phase"],
        "phase_label": phase_info["label"],
        "phase_hint": phase_info["hint"],
        "difficulty_tag": difficulty_tag,
        "comfort_rate": state["comfort_rate"],
        "streak_days": state["streak_days"],
        "xp": state["xp"],
        "total_completed": state["total_completed"],
        "rank": rank["title"],
        "rank_label": rank["label"],
        "badges": [BADGE_CATALOG[b] for b in state["badges"] if b in BADGE_CATALOG],
        "newly_unlocked_badges": unlocked,
        "next_milestone": _next_milestone_info(state),
        "encouragement": _build_encouragement(state, phase_info, unlocked),
    }


def _update_streak(state: dict, today: datetime.date) -> None:
    today_str = today.isoformat()
    yesterday_str = (today - datetime.timedelta(days=1)).isoformat()
    last_active = state.get("last_active_date")

    if last_active == today_str:
        state["streak_days"] = max(1, state["streak_days"])
    elif last_active == yesterday_str:
        state["streak_days"] += 1
    else:
        if last_active:
            try:
                gap = (today - datetime.date.fromisoformat(last_active)).days
                if gap >= 3:
                    state["comfort_rate"] = round(max(0.80, state["comfort_rate"] - 0.02), 2)
            except ValueError:
                pass
        state["streak_days"] = 1

    state["last_active_date"] = today_str


def _advance_stage_day(state: dict, completed_stage_reward: bool) -> list[str]:
    unlocked_ids: list[str] = []
    if state["day_in_stage"] >= STAGE_LENGTH:
        state["stage"] += 1
        state["day_in_stage"] = 1
        state["had_too_hard_in_stage"] = False
        if completed_stage_reward:
            state["comfort_rate"] = round(min(1.30, state["comfort_rate"] + 0.02), 2)
        if "stage_finisher" not in state["badges"]:
            state["badges"].append("stage_finisher")
            unlocked_ids.append("stage_finisher")
    else:
        state["day_in_stage"] += 1
    return unlocked_ids


def _grant_badges(state: dict, candidate_ids: list[str]) -> list[dict]:
    unlocked: list[dict] = []
    checks = [
        ("first_step", state["total_completed"] >= 1),
        ("streak_3", state["streak_days"] >= 3),
        ("streak_7", state["streak_days"] >= 7),
        ("fast_ear", state["comfort_rate"] >= 1.10),
    ]
    for badge_id, ok in checks:
        if ok and badge_id not in state["badges"]:
            state["badges"].append(badge_id)
            unlocked.append(BADGE_CATALOG[badge_id])

    for badge_id in candidate_ids:
        if badge_id in BADGE_CATALOG:
            unlocked.append(BADGE_CATALOG[badge_id])

    deduped = []
    seen = set()
    for b in unlocked:
        if b["id"] not in seen:
            seen.add(b["id"])
            deduped.append(b)
    return deduped


def apply_daily_step(advance_day: bool = False, today: datetime.date | None = None) -> tuple[dict, list[dict]]:
    """
    Cập nhật tiến độ cho lịch tự động 0h00 (tối đa 1 lần/ngày) hoặc khi demo ép nhảy ngày.
    """
    today = today or _today_vn()
    today_str = today.isoformat()

    with _PROGRESS_LOCK:
        path = _get_progress_file()
        state = _read_state_unlocked(path)

        unlocked_stage_ids: list[str] = []
        last_daily = state.get("last_daily_date")
        should_advance = advance_day or (last_daily is not None and last_daily != today_str)

        if should_advance:
            unlocked_stage_ids = _advance_stage_day(state, completed_stage_reward=not state["had_too_hard_in_stage"])

        state["last_daily_date"] = today_str
        state["last_action"] = "normal"
        unlocked = _grant_badges(state, unlocked_stage_ids)
        _atomic_write_json(path, state)

    return state, unlocked


def apply_user_feedback(
    action: str,
    advance_day: bool = True,
    today: datetime.date | None = None,
) -> tuple[dict, list[dict]]:
    """
    Cập nhật tiến độ theo phản hồi người dùng / nút bấm phần cứng:
    - 'completed': hoàn thành bài -> tăng streak, XP, mở khoá thành tựu và qua ngày tiếp theo.
    - 'too_easy': dễ quá -> tăng tốc độ nền +0.03, thưởng XP và qua ngày tiếp theo.
    - 'too_hard': quá khó -> hạ tốc độ nền -0.04 (không trừ streak/XP) để giảm ngợp.
    """
    today = today or _today_vn()
    normalized = (action or "normal").strip().lower()
    if normalized not in ("completed", "too_easy", "too_hard"):
        state = load_progress()
        return state, []

    with _PROGRESS_LOCK:
        path = _get_progress_file()
        state = _read_state_unlocked(path)

        _update_streak(state, today)
        candidate_badges: list[str] = []

        if normalized == "too_hard":
            state["comfort_rate"] = round(max(0.75, state["comfort_rate"] - 0.04), 2)
            state["had_too_hard_in_stage"] = True
            state["last_action"] = "too_hard"
            state["xp"] += 5
        else:
            current_day = state["day_in_stage"]
            state["total_completed"] += 1
            state["last_action"] = normalized

            if current_day == 6:
                state["xp"] += 40
                if "boss_conqueror" not in state["badges"]:
                    state["badges"].append("boss_conqueror")
                    candidate_badges.append("boss_conqueror")
            elif current_day == 7:
                state["xp"] += 50
            else:
                state["xp"] += 25

            if normalized == "too_easy":
                state["comfort_rate"] = round(min(1.35, state["comfort_rate"] + 0.03), 2)
                state["xp"] += 10

            if advance_day:
                candidate_badges.extend(_advance_stage_day(state, completed_stage_reward=True))
                state["last_daily_date"] = today.isoformat()

        unlocked = _grant_badges(state, candidate_badges)
        _atomic_write_json(path, state)

    return state, unlocked


def reset_progress() -> dict:
    with _PROGRESS_LOCK:
        state = _default_progress_state()
        _atomic_write_json(_get_progress_file(), state)
        return state


def dynamic_sentence_count(base_count: int, step: int, spread: int = 2, phase: float = 0.2) -> int:
    """
    Số câu dao động theo chặng 7 ngày (không tụt dốc đơn điệu), kẹp quanh [base_count - spread, base_count + spread].
    """
    day_in_stage = (max(0, int(step)) % STAGE_LENGTH) + 1
    delta = STAGE_PHASES[day_in_stage]["sentence_delta"]
    low = max(2, base_count - spread)
    high = base_count + spread
    return max(low, min(high, base_count + delta))


def dynamic_speech_rate(base_rate: float, step: int, spread: float = 0.18, phase: float = 0.25) -> float:
    """
    Tốc độ đọc theo chặng 7 ngày (leo bậc thang + 1 ngày Boss + phục hồi nhẹ), không tụt sâu gây chán.
    """
    day_in_stage = (max(0, int(step)) % STAGE_LENGTH) + 1
    offset = STAGE_PHASES[day_in_stage]["speed_offset"]
    clamped_offset = max(-spread, min(spread, offset))
    value = base_rate + clamped_offset
    return round(max(0.70, min(1.40, value)), 2)
