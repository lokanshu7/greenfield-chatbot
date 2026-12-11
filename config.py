import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Project directories
BASE_DIR = Path(__file__).resolve().parent
STARTER_DATA_DIR = BASE_DIR / "starter_data"
DATA_DIR = BASE_DIR / "data"
VECTOR_INDEX_DIR = BASE_DIR / "vector_index"

# Gemini configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL")

# File paths
KNOWLEDGE_BASE_PATH = STARTER_DATA_DIR / "knowledge_base.md"
SLOTS_PATH = DATA_DIR / "slots.json"
BOOKINGS_PATH = DATA_DIR / "bookings.json"

# Application configuration
TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")
TOP_K = 3
MAX_RECOMMENDED_SLOTS = 3

# Create required directories
DATA_DIR.mkdir(exist_ok=True)
VECTOR_INDEX_DIR.mkdir(exist_ok=True)
