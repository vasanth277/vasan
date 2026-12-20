"""Configuration management for NOVA JARVIS AI Brain."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _default_approved_dirs() -> List[Path]:
    home = Path.home()
    candidates = [
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
        home / "Pictures",
        home / "Music",
        home / "Videos",
        PROJECT_ROOT,
        Path("D:/"),
    ]
    return [p.resolve() for p in candidates if p.exists()]


def _load_or_create_auth_token(data_dir: Path) -> str:
    env_token = os.getenv("NOVA_AUTH_TOKEN", "").strip()
    if env_token:
        return env_token

    data_dir.mkdir(parents=True, exist_ok=True)
    token_file = data_dir / ".nova_auth_token"
    if token_file.exists():
        stored = token_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    generated = secrets.token_urlsafe(32)
    token_file.write_text(generated, encoding="utf-8")
    return generated


@dataclass
class BrainConfig:
    """Runtime settings for the NOVA JARVIS brain server."""

    assistant_name: str = "NOVA JARVIS"
    host: str = os.getenv("NOVA_HOST", "127.0.0.1")
    port: int = int(os.getenv("NOVA_PORT", "8000"))
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct")
    ollama_timeout_seconds: float = float(os.getenv("OLLAMA_TIMEOUT", "360"))
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("NOVA_DATA_DIR", str(PROJECT_ROOT / "data"))).resolve())
    memory_context_limit: int = int(os.getenv("NOVA_CONTEXT_LIMIT", "16"))
    approved_directories: List[Path] = field(default_factory=_default_approved_dirs)
    auth_token: str = ""

    def __post_init__(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.auth_token:
            self.auth_token = _load_or_create_auth_token(self.data_dir)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "nova_memory.db"

    @property
    def audit_log_path(self) -> Path:
        return self.data_dir / "nova_actions.log"


def get_config() -> BrainConfig:
    """Create a fresh BrainConfig instance from environment and local state."""
    return BrainConfig()
