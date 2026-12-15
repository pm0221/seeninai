import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = "openai/gpt-oss-120b"

CHROMADB_PATH               = "./chroma_db"
CONTEXT_COLLECTION          = "brand_consumer_context"
DROPPED_PATTERNS_COLLECTION = "dropped_query_patterns"
KEYWORDS_COLLECTION         = "company_keywords"

CHROME_PROFILE_PATH = str(BASE_DIR / "chrome_profile")
OUTPUTS_PATH        = "./outputs"
