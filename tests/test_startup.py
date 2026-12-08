from __future__ import annotations

from contest_radar.collectors import build_collectors
from contest_radar.config import missing_required_env


def test_missing_required_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DISCORD_TOKEN=t\nANTHROPIC_API_KEY=\nGUILD_ID=abc\n")
    assert missing_required_env(env) == ["GUILD_ID"]  # API 키는 더 이상 필요 없다


def test_missing_required_env_no_file(tmp_path):
    assert missing_required_env(tmp_path / "nope.env") == [
        "DISCORD_TOKEN", "GUILD_ID"]


def test_required_env_ok(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DISCORD_TOKEN=t\nGUILD_ID=123\n")
    assert missing_required_env(env) == []


def test_build_collectors_enabled_and_registered_only(settings):
    s = settings.model_copy(update={"sources": {
        "devpost": True, "ctftime": False, "dev_event": True, "no_such_source": True}})
    names = [c.name for c in build_collectors(s)]
    assert names == ["devpost", "dev_event"]  # 구현되지 않은 수집처는 건너뛴다


def test_main_uses_rule_classifier_without_api_key(tmp_path, monkeypatch):
    import contest_radar.__main__ as entry
    from contest_radar.pipeline.rules import RuleClassifier

    env = tmp_path / ".env"
    env.write_text(f"DISCORD_TOKEN=t\nGUILD_ID=1\nDB_PATH={tmp_path / 'r.db'}\n")
    cfg = tmp_path / "c.yaml"
    cfg.write_text("sources: {}\n", encoding="utf-8")
    monkeypatch.setenv("RADAR_ENV_FILE", str(env))
    monkeypatch.setenv("RADAR_CONFIG", str(cfg))
    seen = {}

    class FakeBot:
        def __init__(self, settings, repo, collectors, classifier):
            seen["classifier"] = classifier

        def run(self, token, log_handler=None):
            seen["token"] = token

    monkeypatch.setattr(entry, "RadarBot", FakeBot)
    assert entry.main() == 0
    assert isinstance(seen["classifier"], RuleClassifier) and seen["token"] == "t"
