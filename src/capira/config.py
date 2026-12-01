from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Capira RWA Engine"
    app_version: str = "1.0.0"
    environment: str = "development"
    debug: bool = False

    # Database: PostgreSQL in production/docker, SQLite async fallback for local zero-config dev
    database_url: str = "sqlite+aiosqlite:///./capira_dev.db"
    db_echo: bool = False

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"
    use_inline_workers: bool = True

    # Stellar / Soroban Integration
    stellar_mode: str = "simulated"  # "simulated" | "testnet" | "mainnet"
    stellar_horizon_url: str = "https://horizon-testnet.stellar.org"
    stellar_rpc_urls: str = "https://soroban-testnet.stellar.org"
    stellar_network_passphrase: str = "Test SDF Network ; September 2015"
    stellar_issuer_public_key: str = "GBCAPIRAISSUERACCOUNT000000000000000000000000000000000001"
    stellar_issuer_secret_key: str | None = None
    soroban_registry_contract_id: str = "CCAPIRAREGISTRY000000000000000000000000000000000000000001"
    stellar_explorer_base_url: str = "https://stellar.expert/explorer/testnet"

    # Operational policies (from PRDs)
    idempotency_ttl_hours: int = 24
    clawback_approval_window_hours: int = 72
    default_clawback_quorum: int = 2
    compliance_drift_interval_minutes: int = 15
    compliance_freeze_severity_threshold: int = 3
    disbursement_max_retries: int = 5
    disbursement_batch_size: int = 100
    reconciliation_epsilon: str = "0"

    # CORS
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def rpc_url_list(self) -> list[str]:
        return [u.strip() for u in self.stellar_rpc_urls.split(",") if u.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
