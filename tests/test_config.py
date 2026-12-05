from contest_radar.config import load_settings


def test_load_settings(tmp_path):
    (tmp_path/".env").write_text("DISCORD_TOKEN=t\nANTHROPIC_API_KEY=k\nGUILD_ID=1\n")
    (tmp_path/"c.yaml").write_text("sources: {devpost: true, wevity: false}\nblacklist: [포스터]\nwhitelist: [해커톤]\nexcluded_categories: []\n", encoding="utf-8")
    s = load_settings(tmp_path/".env", tmp_path/"c.yaml")
    assert s.guild_id == 1 and s.sources["wevity"] is False
    assert s.mention_min_fit == 70 and s.backlog_min_days == 7
