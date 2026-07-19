"""Central settings, loaded from environment variables with sane offline defaults."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SUPPORT_", env_file=".env", extra="ignore")

    # LLM
    live: bool = False  # SUPPORT_LIVE=1 uses the real Anthropic API
    model: str = "claude-opus-4-8"
    max_tokens: int = 16000

    # Paths
    docs_dir: Path = PROJECT_ROOT / "docs"
    data_dir: Path = PROJECT_ROOT / "data"

    # Retrieval
    retrieval_top_k: int = 4
    chunk_max_chars: int = 1600

    # Guardrails
    injection_block_threshold: float = 0.7

    # Escalation
    confidence_escalation_threshold: float = 0.55

    # Agent loop
    max_tool_iterations: int = 6

    @property
    def db_path(self) -> Path:
        return self.data_dir / "support.db"

    @property
    def traces_jsonl_path(self) -> Path:
        return self.data_dir / "traces.jsonl"


def get_settings(**overrides) -> Settings:
    return Settings(**overrides)
