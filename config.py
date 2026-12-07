import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")

# local default: storage/audio
# Railway default nếu mount volume /data thì nên set STORAGE_DIR=/data/audio
STORAGE_DIR = os.getenv("STORAGE_DIR", "storage/audio")

DAILY_TOPIC = os.getenv("DAILY_TOPIC", "daily routines at school")
DAILY_LEVEL = os.getenv("DAILY_LEVEL", "A2")
DAILY_DURATION = os.getenv("DAILY_DURATION", "1 min")
_raw_sentence_count = os.getenv("DAILY_SENTENCE_COUNT", "").strip()
DAILY_SENTENCE_COUNT = int(_raw_sentence_count) if _raw_sentence_count.isdigit() else None
DAILY_LESSON_TYPE = "random"

# Danh sách chủ đề xoay vòng theo ngày trong tuần (0: Thứ Hai -> 6: Chủ Nhật)
WEEKLY_TOPICS = {
    0: "Ordering food and drinks at a cozy restaurant",
    1: "Asking for directions and navigating a new city",
    2: "Checking in at a hotel reception and requesting room services",
    3: "Shopping for clothes, asking for sizes and discussing prices",
    4: "Talking about hobbies, weekend plans, and casual interests",
    5: "Making a doctor's appointment and describing common symptoms",
    6: "Small talk with colleagues about workplace projects and coffee breaks",
}