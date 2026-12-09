"""環境変数(.env)およびローカルJSONデータの読み書きユーティリティ。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
DATA_DIR = PROJECT_ROOT / "data"
HISTORY_PATH = DATA_DIR / "posted_history.json"
TOKEN_META_PATH = DATA_DIR / "token_meta.json"
TOPICS_PATH = PROJECT_ROOT / "config" / "topics.json"
QUEUE_PATH = PROJECT_ROOT / "config" / "item_queue.json"


def load_env(env_path: Path = ENV_PATH) -> dict[str, str]:
    """`.env`ファイルを読み込み、環境変数と合わせて辞書で返す。"""
    values: dict[str, str] = {}
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            values[key] = val
    # 既存のOS環境変数があればそちらを優先
    merged = dict(values)
    for key in values:
        if key in os.environ and os.environ[key]:
            merged[key] = os.environ[key]
    for key, val in os.environ.items():
        if key.startswith(("RAKUTEN_", "THREADS_")) and val:
            merged[key] = val
    return merged


def update_env_value(key: str, new_value: str, env_path: Path = ENV_PATH) -> None:
    """`.env`ファイル内の指定キーの値を更新する（存在しなければ末尾に追記）。"""
    lines: list[str] = []
    found = False
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                k, _ = stripped.split("=", 1)
                if k.strip() == key:
                    lines.append(f"{key}={new_value}")
                    found = True
                    continue
            lines.append(raw_line)
    if not found:
        lines.append(f"{key}={new_value}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_json(path: Path, default: Any) -> Any:
    """JSONファイルを読み込む。存在しない場合はdefaultを返す。"""
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    """JSONファイルをUTF-8で整形保存する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_history() -> dict[str, Any]:
    """投稿履歴を読み込む。"""
    return load_json(
        HISTORY_PATH,
        {
            "posted_item_codes": [],
            "recent_categories": [],
            "recent_morning_topics": [],
            "posts": [],
        },
    )


def save_history(history: dict[str, Any]) -> None:
    """投稿履歴を保存する。"""
    save_json(HISTORY_PATH, history)
