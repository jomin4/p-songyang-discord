from __future__ import annotations

from contest_radar.collectors import build_collectors
from contest_radar.config import missing_required_env


def test_missing_required_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DISCORD_TOKEN=t\nANTHROPIC_API_KEY=\nGUILD_ID=abc\n")
    assert missing_required_env(env) == ["ANTHROPIC_API_KEY", "GUILD_ID"]


def test_missing_required_env_no_file(tmp_path):
    assert missing_required_env(tmp_path / "nope.env") == [
        "DISCORD_TOKEN", "ANTHROPIC_API_KEY", "GUILD_ID"]


def test_required_env_ok(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DISCORD_TOKEN=t\nANTHROPIC_API_KEY=k\nGUILD_ID=123\n")
    assert missing_required_env(env) == []


def test_build_collectors_enabled_and_registered_only(settings):
    s = settings.model_copy(update={"sources": {
        "devpost": True, "ctftime": False, "dev_event": True, "no_such_source": True}})
    names = [c.name for c in build_collectors(s)]
    assert names == ["devpost", "dev_event"]  # 구현되지 않은 수집처는 건너뛴다
