from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class Settings(BaseModel):
    discord_token: str
    anthropic_api_key: str
    guild_id: int
    db_path: Path = Path("data/radar.db")
    sources: dict[str, bool] = Field(default_factory=dict)
    blacklist: list[str] = Field(default_factory=list)
    whitelist: list[str] = Field(default_factory=list)
    excluded_categories: list[str] = Field(default_factory=list)
    dedupe_threshold: int = 90
    mention_min_fit: int = 70
    backlog_min_days: int = 7
    ctftime_window_days: int = 30


def _parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        values[key.strip()] = val
    return values


REQUIRED_ENV = ("DISCORD_TOKEN", "ANTHROPIC_API_KEY", "GUILD_ID")


def missing_required_env(env_path: Path) -> list[str]:
    """비어 있거나 형식이 틀린 필수 환경 변수 이름을 돌려준다(GUILD_ID는 숫자여야 한다)."""
    env = _parse_env(Path(env_path))
    missing = [k for k in REQUIRED_ENV if not env.get(k, "").strip()]
    gid = env.get("GUILD_ID", "").strip()
    if gid and not gid.isdigit():
        missing.append("GUILD_ID")
    return missing


def load_settings(env_path: Path, yaml_path: Path) -> Settings:
    env = _parse_env(Path(env_path))
    data = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8")) or {}
    data = dict(data)
    data["discord_token"] = env.get("DISCORD_TOKEN", "")
    data["anthropic_api_key"] = env.get("ANTHROPIC_API_KEY", "")
    data["guild_id"] = env.get("GUILD_ID", "")
    if env.get("DB_PATH"):
        data["db_path"] = env["DB_PATH"]
    return Settings(**data)
