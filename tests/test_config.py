from pathlib import Path

from contest_radar.config import load_settings


def test_load_settings(tmp_path):
    (tmp_path/".env").write_text("DISCORD_TOKEN=t\nANTHROPIC_API_KEY=k\nGUILD_ID=1\n")
    (tmp_path/"c.yaml").write_text("sources: {devpost: true, wevity: false}\nblacklist: [포스터]\nwhitelist: [해커톤]\nexcluded_categories: []\n", encoding="utf-8")
    s = load_settings(tmp_path/".env", tmp_path/"c.yaml")
    assert s.guild_id == 1 and s.sources["wevity"] is False
    assert s.mention_min_fit == 70 and s.backlog_min_days == 7


def _yaml(tmp_path):
    (tmp_path/"c.yaml").write_text("sources: {}\n", encoding="utf-8")
    return tmp_path/"c.yaml"


def test_env_falls_back_to_process_environment(tmp_path, monkeypatch):
    from contest_radar.config import missing_required_env
    monkeypatch.setenv("DISCORD_TOKEN", "t")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("GUILD_ID", "7")
    monkeypatch.setenv("DB_PATH", "x/y.db")
    missing_file = tmp_path/"nope.env"
    assert missing_required_env(missing_file) == []
    s = load_settings(missing_file, _yaml(tmp_path))
    assert s.discord_token == "t" and s.guild_id == 7 and str(s.db_path) == str(Path("x/y.db"))


def test_env_file_wins_over_process_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", "from-env")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k-env")
    monkeypatch.setenv("GUILD_ID", "9")
    monkeypatch.delenv("DB_PATH", raising=False)
    (tmp_path/".env").write_text("DISCORD_TOKEN=from-file\nANTHROPIC_API_KEY=\nGUILD_ID=1\n")
    s = load_settings(tmp_path/".env", _yaml(tmp_path))
    assert s.discord_token == "from-file" and s.guild_id == 1
    assert s.anthropic_api_key == "k-env"


def test_missing_required_env_reports_when_nowhere(tmp_path, monkeypatch):
    from contest_radar.config import missing_required_env
    for k in ("DISCORD_TOKEN", "ANTHROPIC_API_KEY", "GUILD_ID"):
        monkeypatch.delenv(k, raising=False)
    assert len(missing_required_env(tmp_path/"nope.env")) == 3
