from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "AecusCare Document Intelligence"
    APP_VERSION: str = "1.0.0"
    PIPELINE_VERSION: str = "0.20.1"
    APP_ENV: str = "development"  # development | staging | production
    MAX_FILE_SIZE_MB: int = 15
    INTERNAL_API_KEY: str = "development-secret"
    DATABASE_URL: str = (
        "postgresql+asyncpg://aecuscare:password@127.0.0.1:5433/aecuscare"
    )

    # SSRF / download controls
    ALLOWED_FILE_HOSTS: str = "res.cloudinary.com"
    ALLOWED_URL_PATH_PREFIXES: str = ""  # optional, e.g. /demo/
    DOWNLOAD_CONNECT_TIMEOUT_SEC: float = 5.0
    DOWNLOAD_READ_TIMEOUT_SEC: float = 30.0
    DOWNLOAD_MAX_REDIRECTS: int = 3

    # Text / OCR / recovery limits
    MAX_PAGES_PER_DOCUMENT: int = 10
    PDF_TEXT_MIN_CHARS_PER_PAGE: int = 40
    # Adaptive DPI: start low, re-render at OCR_DPI only when confidence is weak
    OCR_DPI: int = 400
    OCR_DPI_PRIMARY: int = 220
    OCR_ADAPTIVE_DPI: bool = True
    OCR_LANGUAGE: str = "eng"
    OCR_ENGINE: str = "tesseract"  # tesseract | tesseract_sparse | rapidocr
    OCR_ENABLE_FALLBACK_ENGINE: bool = True
    OCR_FALLBACK_ENGINE: str = "rapidocr"
    OCR_FALLBACK_CONF_THRESHOLD: float = 0.50
    # OpenCV vision enhancements
    OCR_DESKEW_ENABLED: bool = True
    OCR_DESKEW_MIN_DEGREES: float = 0.4
    OCR_VISION_ESCALATE: bool = True
    OCR_ESCALATE_CONF_THRESHOLD: float = 0.55
    OCR_ESCALATE_MAX_VARIANTS: int = 2
    OCR_OSD_ENABLED: bool = True
    OCR_PERSPECTIVE_ENABLED: bool = True
    OCR_GLARE_ESCALATE: bool = True
    OCR_MAX_LONG_SIDE: int = 2000
    # Band recovery — skip when primary OCR is already strong
    ENABLE_BAND_RECOVERY: bool = True
    RECOVERY_SKIP_CONF_THRESHOLD: float = 0.72
    RECOVERY_BUDGET_SEC: float = 8.0
    RECOVERY_MAX_ATTEMPTS_PER_FIELD: int = 2
    # Local gap-fill (no external LLM)
    ENABLE_LOCAL_GAPFILL: bool = True
    # Candidate ranker (heuristic always; LightGBM when model file present)
    ENABLE_CANDIDATE_RANKER: bool = True
    CANDIDATE_RANKER_MODEL_PATH: str = "models/candidate_ranker.txt"
    CANDIDATE_RANKER_MIN_SCORE: float = 0.45
    # Shadow ranker: score with secondary model; log agreement only (no values)
    CANDIDATE_RANKER_SHADOW_PATH: str = ""
    ENABLE_RANKER_SHADOW: bool = False
    RETENTION_DAYS: int = 90
    ENABLE_RESULT_CACHE: bool = True
    ENABLE_PAGE_HASH_CACHE_META: bool = True
    # Extraction audit logs (type, field keys, conf, source). Values only if enabled.
    LOG_EXTRACTION_AUDIT: bool = True
    LOG_FIELD_VALUES: bool = False  # set true locally to see extracted values in logs
    # Compact OCR → LLM → FINAL block per /process (recommended for terminal).
    LOG_LEAN: bool = True
    # When false with LOG_LEAN, suppress noisy pipeline_stage / per-field lines.
    LOG_VERBOSE: bool = False
    # Photo quality gate (images / OCR pages)
    ENABLE_PHOTO_QUALITY_GATE: bool = True
    PHOTO_MIN_LONG_SIDE: int = 800
    PHOTO_BLUR_VARIANCE_MIN: float = 60.0
    PHOTO_GLARE_RATIO_MAX: float = 0.12
    PHOTO_EDGE_INK_MAX: float = 0.35
    # Global grounding of extracted values against OCR text
    ENABLE_GLOBAL_GROUNDING: bool = True
    # Optional LLM candidate fallback (Ollama or Groq). Off by default.
    # OCR/specialised path always runs first; LLM gap-fills empty fields only.
    ENABLE_LOCAL_LLM: bool = False
    # "*" / "all" / empty = every document type when use_llm=true.
    # Comma list restricts (e.g. cv,unknown,insurance_policy).
    LLM_ELIGIBLE_DOCUMENT_TYPES: str = "*"
    LOCAL_LLM_PROVIDER: str = "ollama"  # ollama | groq | llama_cpp
    LOCAL_LLM_MODEL: str = "qwen2.5:0.5b"
    LOCAL_LLM_BASE_URL: str = "http://127.0.0.1:11434"
    LOCAL_LLM_TIMEOUT_MS: int = 15000
    LOCAL_LLM_MAX_TOKENS: int = 1024
    LOCAL_LLM_MAX_INPUT_CHARS: int = 12000
    LOCAL_LLM_MAX_CONCURRENCY: int = 1
    # Groq cloud (set GROQ_API_KEY in .env only — never commit secrets).
    GROQ_API_KEY: str = ""
    # Current Groq free-tier chat model (llama-3.1-8b-instant was retired).
    GROQ_MODEL: str = "openai/gpt-oss-20b"
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    # Prefer LangChain ChatGroq + RAG chain when provider=groq (default on).
    ENABLE_LANGCHAIN_GROQ: bool = True
    # Comma-separated fallbacks when configured GROQ_MODEL returns 404.
    GROQ_MODEL_FALLBACKS: str = (
        "openai/gpt-oss-20b,qwen/qwen3.8-27b,openai/gpt-oss-120b"
    )
    # Few-shot RAG from Postgres JSONB embeddings — only when LLM is invoked.
    ENABLE_LLM_RAG: bool = False
    LLM_RAG_TOP_K: int = 3
    LLM_RAG_EMBED_DIM: int = 384
    # When false, few-shot uses in-memory examples only (tests / offline).
    LLM_RAG_USE_DB: bool = True
    # For unknown/unseen docs, also search these types for similar few-shots.
    LLM_RAG_UNSEEN_FALLBACK_TYPES: str = (
        "cv,unknown,insurance_policy,first_aid_certificate,"
        "wwcc,drivers_licence,training_certificate,police_check"
    )
    # When reviewer confirms fields via PATCH, upsert a RAG example (continual learn).
    ENABLE_LLM_RAG_LEARN_FROM_CORRECTIONS: bool = False
    # Phase 4: after grounding, re-ask LLM for UNGROUNDED_VALUE / DATE_UNPARSEABLE fields.
    ENABLE_LLM_FIELD_REPAIR: bool = True
    # Phase 5 shadow: log alternate model id without applying (observability only).
    LLM_SHADOW_MODEL: str = ""
    # Reviewer correction JSONL for ranker retrain / RAG promote / fine-tune export
    CORRECTIONS_JSONL_PATH: str = "data/corrections.jsonl"
    FINETUNE_EXPORT_PATH: str = "data/finetune_export.jsonl"
    # Eval safety gate: max wrong-but-completed rate (synthetic CI)
    EVAL_MAX_WRONG_COMPLETED: float = 0.01
    EVAL_MIN_HIGH_CONF_ACCURACY: float = 0.85

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def allowed_hosts(self) -> list[str]:
        return [h.strip().lower() for h in self.ALLOWED_FILE_HOSTS.split(",") if h.strip()]

    @property
    def allowed_path_prefixes(self) -> list[str]:
        return [
            p.strip() for p in self.ALLOWED_URL_PATH_PREFIXES.split(",") if p.strip()
        ]

    @property
    def max_file_size_bytes(self) -> int:
        return self.MAX_FILE_SIZE_MB * 1024 * 1024


settings = Settings()
