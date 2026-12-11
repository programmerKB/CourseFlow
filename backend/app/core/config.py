# 【檔案用途】讀取環境設定（.env 或環境變數），並在啟動時檢查格式；設定錯誤時程式直接停止並說明原因。
# 【使用方式】其他檔案 from ..core.config import settings，再讀 settings.xxx。

from functools import lru_cache
import logging
from typing import Literal
from uuid import UUID
from pydantic import AnyHttpUrl, AwareDatetime, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


# 把網址正規化成「協定://主機:埠」，用於同源檢查（不允許路徑或帳密）。
def normalize_origin(value: str) -> str:
    url = AnyHttpUrl(value.strip())
    if (url.path not in ('', '/') or url.username is not None or url.password is not None
            or url.query is not None or url.fragment is not None or '*' in (url.host or '')):
        raise ValueError('Use an exact HTTP or HTTPS origin without paths, parameters, or wildcards.')
    return str(url).rstrip('/')


# 所有設定項目與預設值（資料庫、Llama、Gmail、語音、選課時段…）；欄位名稱對應大寫的環境變數。
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore', hide_input_in_errors=True)
    database_url: str = 'postgresql+psycopg://course_app:course_app@localhost:5432/courses'
    public_database_url: str = 'postgresql+psycopg://course_public:course_public@localhost:5432/courses'
    database_password: SecretStr | None = None
    public_database_password: SecretStr | None = None
    app_origin: str = 'http://localhost:8080'
    app_allowed_origins: str = ''
    cookie_secure: bool = False
    public_initial_term_id: str = ''
    initial_start_at: AwareDatetime | None = None
    initial_end_at: AwareDatetime | None = None
    # Optional add/drop window for the 115-1 term (set both). Without it, a configured initial period
    # that would overlap add/drop moves add/drop to start when initial registration ends.
    add_drop_start_at: AwareDatetime | None = None
    add_drop_end_at: AwareDatetime | None = None
    session_hours: int = 24
    chat_stub: bool = False
    # Both assistants use the local Llama 3.2 3B behind an Ollama or OpenAI-compatible endpoint:
    # English add/drop (FR-21/22) and the Chinese assistant's query plans. No cloud model is used.
    llama_base_url: str = ''
    llama_api_style: Literal['ollama', 'openai'] = 'ollama'
    llama_model: str = 'llama3.2:3b'
    llama_api_key: SecretStr = SecretStr('')
    llama_timeout_seconds: float = 45.0
    # Record each agent call's latency, tokens/s and model RAM/VRAM (Ollama /api/ps) for the admin
    # page and python -m app.cli.llm_perf. Message text is never recorded.
    llm_metrics_enabled: bool = True
    # Ollama does not report the hardware, so the model host's capacity is configured for the memory
    # chart (the Windows host's GPU VRAM and system RAM, in MB; 0 = not set).
    llm_host_vram_mb: int = 0
    llm_host_ram_mb: int = 0
    # Voice input (FR-15/16): speech-to-text runs in the API process with faster-whisper.
    whisper_model: str = 'base'
    whisper_model_dir: str = ''
    whisper_device: Literal['cpu', 'cuda', 'auto'] = 'cpu'
    whisper_compute_type: str = 'int8'
    whisper_cpu_threads: int = 2
    whisper_preload: bool = False
    # Email transport. api (default, teacher spec "Email Service: Gmail API"): OAuth refresh token and
    # users.messages.send. smtp: Gmail SMTP with an app password (smtp.gmail.com:587, STARTTLS), or the
    # bundled Mailpit when SMTP_HOST=mailpit. The older value dev-smtp is accepted as smtp.
    gmail_transport: Literal['smtp', 'api'] = 'api'
    smtp_host: str = 'mailpit'
    smtp_port: int = 1025
    smtp_user: str = ''
    smtp_password: SecretStr = SecretStr('')
    smtp_from: str = ''
    smtp_starttls: bool = False
    gmail_client_id: str = ''
    gmail_client_secret: SecretStr = SecretStr('')
    gmail_refresh_token: SecretStr = SecretStr('')
    gmail_sender: str = ''
    # 示範帳號（@example.test）的信改寄到這個信箱；空白時使用寄件人（GMAIL_SENDER 或 SMTP 帳號）。
    demo_inbox: str = ''
    # 登入通知信：每次成功登入寄信告知裝置、IP 與時間。
    login_alert_enabled: bool = True
    # 可採用 X-Real-IP 的代理（逗號分隔的 CIDR 或主機名稱）。Docker 部署為 frontend 與 https 兩個 Nginx 容器；
    # 預設只信任本機，直接呼叫 API 的請求不能自填 IP。
    login_alert_trusted_proxies: str = '127.0.0.1,::1'

    # 檢查 LLAMA_BASE_URL 必須是 http(s) 網址。
    @field_validator('llama_base_url')
    @classmethod
    def validate_llama_base_url(cls, value: str) -> str:
        value = value.strip().rstrip('/')
        if value:
            url = AnyHttpUrl(value)
            if url.username is not None or url.password is not None or url.query is not None:
                raise ValueError('LLAMA_BASE_URL must be a plain HTTP(S) base URL without credentials or parameters.')
        return value

    # 文字設定去掉前後空白。
    @field_validator('smtp_host', 'smtp_user', 'smtp_from', 'gmail_sender', 'gmail_client_id', 'demo_inbox', mode='before')
    @classmethod
    def strip_text(cls, value):
        # A stray space after a value in .env must not turn into a DNS or login failure.
        return value.strip() if isinstance(value, str) else value

    # 相容舊設定：GMAIL_TRANSPORT 空白時使用預設值。
    @field_validator('gmail_transport', mode='before')
    @classmethod
    def legacy_transport(cls, value):
        value = value.strip().lower() if isinstance(value, str) else value
        if value in ('', None):
            return 'api'
        return 'smtp' if value == 'dev-smtp' else value

    # 語音辨識的 CPU 執行緒數必須在 0–64。
    @field_validator('whisper_cpu_threads')
    @classmethod
    def validate_whisper_threads(cls, value: int) -> int:
        if not 0 <= value <= 64:
            raise ValueError('WHISPER_CPU_THREADS must be between 0 and 64 (0 lets CTranslate2 choose).')
        return value

    # 模型主機的 VRAM / RAM 容量（MB）範圍檢查。
    @field_validator('llm_host_vram_mb', 'llm_host_ram_mb')
    @classmethod
    def validate_host_capacity(cls, value: int) -> int:
        if not 0 <= value <= 16 * 1024 * 1024:
            raise ValueError('LLM_HOST_VRAM_MB and LLM_HOST_RAM_MB are sizes in MB (0 when unknown).')
        return value

    # Llama 逾時秒數必須在 1–300。
    @field_validator('llama_timeout_seconds')
    @classmethod
    def validate_llama_timeout(cls, value: float) -> float:
        if not 1 <= value <= 300:
            raise ValueError('LLAMA_TIMEOUT_SECONDS must be between 1 and 300.')
        return value

    # Gmail API 需要的四個設定（用戶端 ID、密鑰、refresh token、寄件者）是否都有。
    @property
    def gmail_configured(self) -> bool:
        return bool(self.gmail_client_id.strip() and self.gmail_client_secret.get_secret_value().strip()
                    and self.gmail_refresh_token.get_secret_value().strip() and self.gmail_sender.strip())

    # 正規化網站來源網址。
    @field_validator('app_origin')
    @classmethod
    def validate_app_origin(cls, value: str) -> str:
        return normalize_origin(value)

    # 正規化額外允許的來源（逗號分隔，例如區網 IP）。
    @field_validator('app_allowed_origins')
    @classmethod
    def validate_app_allowed_origins(cls, value: str) -> str:
        return ','.join(normalize_origin(origin) for origin in value.split(',') if origin.strip())

    # 所有允許的瀏覽器來源（同源檢查使用）。
    @property
    def browser_origins(self) -> frozenset[str]:
        return frozenset((self.app_origin, *filter(None, self.app_allowed_origins.split(','))))

    # 公開學期 ID 必須是 UUID（空白代表不限制）。
    @field_validator('public_initial_term_id')
    @classmethod
    def validate_public_initial_term_id(cls, value: str) -> str:
        value = value.strip()
        return str(UUID(value)) if value else ''

    # 選填的日期設定：空白視為沒設定。
    @field_validator('initial_start_at', 'initial_end_at', 'add_drop_start_at', 'add_drop_end_at', mode='before')
    @classmethod
    def optional_initial_date(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value

    # 初選、加退選時段必須成對設定，且開始早於結束。
    @model_validator(mode='after')
    def validate_initial_window(self):
        if (self.initial_start_at is None) != (self.initial_end_at is None):
            raise ValueError('INITIAL_START_AT 與 INITIAL_END_AT 須同時設定。')
        if self.initial_start_at is not None and self.initial_start_at >= self.initial_end_at:
            raise ValueError('INITIAL_START_AT 須早於 INITIAL_END_AT。')
        if (self.add_drop_start_at is None) != (self.add_drop_end_at is None):
            raise ValueError('ADD_DROP_START_AT 與 ADD_DROP_END_AT 須同時設定。')
        if self.add_drop_start_at is not None and self.add_drop_start_at >= self.add_drop_end_at:
            raise ValueError('ADD_DROP_START_AT 須早於 ADD_DROP_END_AT。')
        # Whether add/drop starts after initial registration is checked by app.cli.configure_initial against
        # the period actually in effect (INITIAL_* is skipped once an allocation is published).
        return self

    # 把個別設定的資料庫密碼套進連線字串。
    @model_validator(mode='after')
    def apply_database_passwords(self):
        if self.database_password is not None:
            self.database_url = make_url(self.database_url).set(
                password=self.database_password.get_secret_value()).render_as_string(hide_password=False)
        if self.public_database_password is not None:
            self.public_database_url = make_url(self.public_database_url).set(
                password=self.public_database_password.get_secret_value()).render_as_string(hide_password=False)
        return self


# 建立設定物件；格式錯誤時印出清楚的說明並停止程式。
@lru_cache
def get_settings():
    try:
        return Settings()
    except PermissionError as error:
        if error.filename != '.env':
            raise
        logging.getLogger('courses').warning('目前執行帳號無法讀取 .env，將使用程序環境變數和預設值。')
        return Settings(_env_file=None)


settings = get_settings()
