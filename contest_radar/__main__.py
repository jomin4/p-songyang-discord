from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import anthropic

from contest_radar.collectors import build_collectors
from contest_radar.config import load_settings, missing_required_env
from contest_radar.db import Repo
from contest_radar.discord_ui.bot import RadarBot
from contest_radar.pipeline.classify import ClaudeClassifier


def main() -> int:
    env_path = Path(os.environ.get("RADAR_ENV_FILE", ".env"))
    yaml_path = Path(os.environ.get("RADAR_CONFIG", "config.yaml"))
    missing = missing_required_env(env_path)
    if missing:
        print(f"필수 환경 변수가 비어 있거나 잘못됐어요: {', '.join(missing)} ({env_path} 확인)",
              file=sys.stderr)
        return 1
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings(env_path, yaml_path)
    repo = Repo(settings.db_path)
    repo.init_schema()
    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    classifier = ClaudeClassifier(client, repo)
    bot = RadarBot(settings, repo, build_collectors(settings), classifier)
    bot.run(settings.discord_token, log_handler=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
