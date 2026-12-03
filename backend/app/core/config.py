from functools import lru_cache
from typing import Literal
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    postgres_db: str = Field(validation_alias="POSTGRES_DB")
    postgres_user: str = Field(validation_alias="POSTGRES_USER")
    postgres_password: SecretStr | None = Field(default=None, validation_alias="POSTGRES_PASSWORD")
    postgres_password_file: Path | None = Field(default=None, validation_alias="POSTGRES_PASSWORD_FILE")
    # Fase 9: la API se conecta con un rol sin privilegios de esquema; el dueño solo lo usa el servicio migrate.
    postgres_app_user: str = Field(default="jobhunter_app", pattern=r"^[a-z_][a-z0-9_]{2,62}$", validation_alias="POSTGRES_APP_USER")
    postgres_app_password: SecretStr | None = Field(default=None, validation_alias="POSTGRES_APP_PASSWORD")
    postgres_app_password_file: Path | None = Field(default=None, validation_alias="POSTGRES_APP_PASSWORD_FILE")
    service: str = Field(default="api", pattern=r"^(api|migrate)$", validation_alias="AJH_SERVICE")
    scheduler_enabled: bool = Field(default=True, validation_alias="SCHEDULER_ENABLED")
    db_host: str = Field(default="db", validation_alias="DB_HOST")
    db_port: int = Field(default=5432, ge=1, le=65535, validation_alias="DB_PORT")

    api_token: SecretStr | None = Field(default=None, validation_alias="API_TOKEN")
    api_token_file: Path | None = Field(default=None, validation_alias="API_TOKEN_FILE")
    api_docs_enabled: bool = Field(default=True, validation_alias="API_DOCS_ENABLED")
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"], validation_alias="CORS_ORIGINS")

    # Destinatario del reporte diario: se define en .env (REPORT_TO). Vacío = el reporte se genera pero no se envía.
    report_to: str = ""
    report_time: str = Field(default="20:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    timezone: str = "America/Santiago"
    cv_storage_path: str = "/app/data/cvs"
    daily_application_limit: int = Field(default=10, ge=1, le=100)
    discovery_enabled: bool = True
    discovery_interval_hours: int = Field(default=12, ge=1, le=168)
    # Fase 10 (habilitación gradual): fuentes que lee la búsqueda. getonbrd | companies | pilot
    discovery_sources: list[Literal["getonbrd", "companies", "pilot"]] = Field(
        default_factory=lambda: ["getonbrd", "companies", "pilot"], validation_alias="DISCOVERY_SOURCES")
    # Phase 6: controlled pilot ATS on the internal Docker network (empty = disabled).
    pilot_ats_url: str = Field(default="", validation_alias="PILOT_ATS_URL")
    submission_timeout_seconds: float = Field(default=10, ge=2, le=60)
    submission_max_attempts: int = Field(default=3, ge=1, le=5)
    # Gmail (read only). Both files are Docker secrets; an empty client file keeps the integration off.
    gmail_client_file: Path | None = Field(default=None, validation_alias="GMAIL_CLIENT_FILE")
    gmail_token_key_file: Path | None = Field(default=None, validation_alias="GMAIL_TOKEN_KEY_FILE")
    gmail_redirect_uri: str = Field(default="http://127.0.0.1:8000/api/gmail/oauth/callback", validation_alias="GMAIL_REDIRECT_URI")
    gmail_poll_minutes: int = Field(default=5, ge=2, le=60)
    gmail_lookback_days: int = Field(default=30, ge=1, le=180)
    # Correos que se descargan como máximo en cada pasada (el resto queda en cola para las siguientes).
    gmail_max_messages_per_sync: int = Field(default=300, ge=10, le=1000)
    # Identificadores que se listan como máximo en la ventana; si se alcanza, la pasada queda «parcial» y avisa.
    gmail_list_ceiling: int = Field(default=5000, ge=100, le=20000)
    # Intentos por correo antes de marcarlo como fallido (queda visible; nunca se descarta en silencio).
    gmail_max_attempts: int = Field(default=5, ge=1, le=20)
    # G-B: errores transitorios (red, timeout, 429, 5xx). Dentro de una pasada: pocos intentos por llamada, espera
    # creciente con tope (también para Retry-After) y un tiempo total máximo por pasada.
    gmail_call_attempts: int = Field(default=3, ge=1, le=6)
    gmail_retry_base_seconds: float = Field(default=2.0, ge=0.1, le=60)
    gmail_retry_max_wait_seconds: int = Field(default=30, ge=1, le=300)
    gmail_sync_time_budget_seconds: int = Field(default=240, ge=30, le=3600)
    # Fallos transitorios seguidos que cortan la pasada (red caída) sin gastar intentos del resto de la cola.
    gmail_abort_after_consecutive_errors: int = Field(default=3, ge=1, le=20)
    # Entre pasadas, por correo: espera creciente desde la base hasta el tope (minutos).
    gmail_item_retry_base_minutes: int = Field(default=5, ge=1, le=1440)
    gmail_item_retry_max_minutes: int = Field(default=360, ge=5, le=10080)
    # G-C: una pasada que sigue «running» más allá del tiempo máximo + este margen se marca «interrumpida».
    gmail_run_stale_margin_minutes: int = Field(default=10, ge=1, le=240)
    # G-C: días que se conserva el historial de pasadas (retención diaria).
    gmail_run_retention_days: int = Field(default=90, ge=7, le=3650)
    # Seguimiento: una postulación sin respuesta tras estos días se sugiere para hacer seguimiento.
    followup_days: int = Field(default=10, ge=3, le=60)
    # Privacidad (fase 9): retención de datos que ya no se necesitan.
    retention_ignored_email_days: int = Field(default=90, ge=7, le=3650)
    retention_stale_offer_days: int = Field(default=60, ge=7, le=3650)

    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: SecretStr | None = None
    smtp_password_file: Path | None = Field(default=None, validation_alias="SMTP_PASSWORD_FILE")
    smtp_from: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    @model_validator(mode="after")
    def load_and_validate_secrets(self):
        if self.service == "migrate":
            # migrate: dueño del esquema + contraseña del rol de la API (para crearlo); no necesita el token de la API.
            self.postgres_password = self._load_secret(self.postgres_password, self.postgres_password_file, "POSTGRES_PASSWORD")
            self.postgres_app_password = self._load_secret(self.postgres_app_password, self.postgres_app_password_file, "POSTGRES_APP_PASSWORD")
        else:
            self.api_token = self._load_secret(self.api_token, self.api_token_file, "API_TOKEN")
            if self.postgres_app_password or self.postgres_app_password_file:
                self.postgres_app_password = self._load_secret(self.postgres_app_password, self.postgres_app_password_file, "POSTGRES_APP_PASSWORD")
                if self.postgres_password_file and self.postgres_password_file.exists():
                    self.postgres_password = self._load_secret(None, self.postgres_password_file, "POSTGRES_PASSWORD")
            else:  # instalación anterior a la fase 9: la API usa el dueño
                self.postgres_password = self._load_secret(self.postgres_password, self.postgres_password_file, "POSTGRES_PASSWORD")
        if self.smtp_password_file:
            try:
                value = self.smtp_password_file.read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise ValueError("Cannot read SMTP_PASSWORD secret file") from exc
            self.smtp_password = SecretStr(value) if value else None
        if self.smtp_password and len(self.smtp_password.get_secret_value()) == 0:
            self.smtp_password = None
        return self

    @staticmethod
    def _load_secret(value: SecretStr | None, path: Path | None, name: str) -> SecretStr:
        if path:
            try:
                value = SecretStr(path.read_text(encoding="utf-8").strip())
            except OSError as exc:
                raise ValueError(f"Cannot read {name} secret file") from exc
        if value is None:
            raise ValueError(f"{name} must be supplied through Docker secret or environment")
        secret = value.get_secret_value()
        min_length = 32 if name == "API_TOKEN" else 24 if name.startswith("POSTGRES") else 1
        if len(secret) < min_length or any(word in secret.lower() for word in ("replace", "example", "changeme")):
            raise ValueError(f"{name} must be a unique secret with at least {min_length} characters")
        return value

    @property
    def uses_app_role(self) -> bool:
        return self.service == "api" and self.postgres_app_password is not None

    @property
    def database_url(self) -> URL:
        """Conexión de la aplicación: rol con privilegios mínimos (o el dueño en instalaciones antiguas)."""
        if self.uses_app_role:
            return self._url(self.postgres_app_user, self.postgres_app_password)
        return self.owner_database_url

    @property
    def owner_database_url(self) -> URL:
        if self.postgres_password is None:
            raise ValueError("La contraseña del dueño de la base de datos no está disponible en este servicio")
        return self._url(self.postgres_user, self.postgres_password)

    def _url(self, user: str, password: SecretStr) -> URL:
        return URL.create("postgresql+psycopg", username=user, password=password.get_secret_value(),
                          host=self.db_host, port=self.db_port, database=self.postgres_db)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
