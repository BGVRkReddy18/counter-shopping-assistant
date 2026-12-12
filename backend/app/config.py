from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"), extra="ignore")

    # LLM
    llm_provider: Literal["anthropic", "ollama", "groq"] = "anthropic"
    anthropic_model: str = "claude-opus-5-5"
    router_effort: Literal["low", "medium", "high"] = "low"
    agent_effort: Literal["low", "medium", "high"] = "medium"
    ollama_model: str = "llama3.2"
    ollama_base_url: str = "http://localhost:11434"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"

    # Storage
    db_path: Path = DATA_DIR / "store.sqlite"
    checkpoint_path: Path = DATA_DIR / "checkpoints.sqlite"
    policies_dir: Path = DATA_DIR / "policies"

    # Retrieval
    use_embeddings: bool = True
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    # Agent
    max_tool_rounds: int = 6
    history_turns: int = 8

    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]


settings = Settings()
