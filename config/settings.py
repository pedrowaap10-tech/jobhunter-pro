import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).parent.parent

# Database
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://jobhunter:secret@localhost:5432/jobhunter_db")
DATABASE_URL_SYNC = os.getenv("DATABASE_URL_SYNC", "postgresql://jobhunter:secret@localhost:5432/jobhunter_db")

# Anthropic
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-haiku-4-5-20251001")

# Email
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "pedrowaap10@gmail.com")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
EMAIL_DESTINO = os.getenv("EMAIL_DESTINO", "pedrowaap10@gmail.com")

# Scoring thresholds
SCORE_APROVADO = float(os.getenv("SCORE_APROVADO", "0.72"))
SCORE_REVISAO_MIN = float(os.getenv("SCORE_REVISAO_MIN", "0.55"))
SCORE_ALERTA_ALTO = float(os.getenv("SCORE_ALERTA_ALTO", "0.85"))

# Scraper limits
MAX_CANDIDATURAS_POR_HORA = int(os.getenv("MAX_CANDIDATURAS_POR_HORA", "10"))
SCRAPER_DELAY_MIN = float(os.getenv("SCRAPER_DELAY_MIN", "2.0"))
SCRAPER_DELAY_MAX = float(os.getenv("SCRAPER_DELAY_MAX", "8.0"))
CANDIDATURA_DELAY_MIN = float(os.getenv("CANDIDATURA_DELAY_MIN", "5.0"))
CANDIDATURA_DELAY_MAX = float(os.getenv("CANDIDATURA_DELAY_MAX", "15.0"))
MAX_TENTATIVAS_VAGA = int(os.getenv("MAX_TENTATIVAS_VAGA", "3"))

# Scheduler
SCRAPER_INTERVAL_HORAS = int(os.getenv("SCRAPER_INTERVAL_HORAS", "2"))

# Paths
SESSIONS_DIR = BASE_DIR / "sessions"
PDFS_DIR = BASE_DIR / "pdfs"
LOGS_DIR = BASE_DIR / "logs"
SCREENSHOTS_DIR = BASE_DIR / "screenshots"

for d in [SESSIONS_DIR, PDFS_DIR, LOGS_DIR, SCREENSHOTS_DIR]:
    d.mkdir(exist_ok=True)

# Playwright
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"

# Sentence Transformers
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "paraphrase-multilingual-mpnet-base-v2")
EMBEDDING_DIM = 768

# Keywords para filtro sênior
KEYWORDS_SENIOR = [
    "sênior", "senior", "sr.", "5+ anos", "6+ anos", "7+ anos",
    "8+ anos", "10+ anos", "especialista sênior", "lead developer",
    "tech lead", "arquiteto", "principal engineer"
]

# Plataformas ativas
PLATAFORMAS_ATIVAS = {
    "linkedin": os.getenv("LINKEDIN_ATIVO", "true").lower() == "true",
    "gupy": os.getenv("GUPY_ATIVO", "true").lower() == "true",
    "catho": os.getenv("CATHO_ATIVO", "true").lower() == "true",
    "indeed": os.getenv("INDEED_ATIVO", "true").lower() == "true",
    "trampos": os.getenv("TRAMPOS_ATIVO", "true").lower() == "true",
    "remotar": os.getenv("REMOTAR_ATIVO", "true").lower() == "true",
}
