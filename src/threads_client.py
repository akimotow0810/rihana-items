"""Meta公式 Threads API クライアント（投稿・トークン管理）。"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from env_utils import TOKEN_META_PATH, load_json, save_json, update_env_value

THREADS_API_BASE = "https://graph.threads.net"
THREADS_API_VERSION = "v1.0"
MAX_TEXT_LENGTH = 500
# トークンは60日有効・発行24時間後から更新可能。余裕を持って30日経過で自動更新する
REFRESH_INTERVAL_DAYS = 30
MIN_AGE_HOURS_FOR_REFRESH = 24


class ThreadsAPIError(RuntimeError):
    """Threads API呼び出し時のエラー。"""


def _request_json(
    method: str,
    url: str,
    *,
    params: dict[str, str] | None = None,
    form_data: dict[str, str] | None = None,
) -> dict[str, Any]:
    """JSONレスポンスを返すHTTPリクエストを実行する。"""
    if params:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{urllib.parse.urlencode(params)}"

    data_bytes = None
    headers = {"Accept": "application/json", "User-Agent": "threads-rakuten-autopost/1.0"}
    if form_data is not None:
        data_bytes = urllib.parse.urlencode(form_data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise ThreadsAPIError(
            f"Threads APIエラー (HTTP {exc.code}): {body}"
        ) from exc
    except urllib.error.URLError as exc:
        raise ThreadsAPIError(f"Threads APIへの接続に失敗しました: {exc}") from exc


def get_me(access_token: str) -> dict[str, Any]:
    """アクセストークンに紐づくThreadsユーザー情報（id, username）を取得する。"""
    return _request_json(
        "GET",
        f"{THREADS_API_BASE}/{THREADS_API_VERSION}/me",
        params={"fields": "id,username", "access_token": access_token},
    )


def exchange_short_to_long_token(
    short_lived_token: str, app_secret: str
) -> dict[str, Any]:
    """短期トークン（1時間）を長期トークン（60日）に交換し、.envへ保存する。"""
    if not app_secret or app_secret.startswith("your-"):
        raise ThreadsAPIError("THREADS_APP_SECRET が未設定です。.env を確認してください。")
    result = _request_json(
        "GET",
        f"{THREADS_API_BASE}/access_token",
        params={
            "grant_type": "th_exchange_token",
            "client_secret": app_secret,
            "access_token": short_lived_token,
        },
    )
    new_token = result.get("access_token")
    expires_in = int(result.get("expires_in", 5184000))
    if not new_token:
        raise ThreadsAPIError(f"長期トークンの取得に失敗しました: {result}")

    now = datetime.now(timezone.utc)
    update_env_value("THREADS_ACCESS_TOKEN", new_token)
    save_json(
        TOKEN_META_PATH,
        {
            "updated_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=expires_in)).isoformat(),
            "expires_in": expires_in,
        },
    )
    return result


def refresh_long_lived_token(access_token: str, force: bool = False) -> dict[str, Any]:
    """長期トークンが更新時期（30日経過）に達していれば自動でリフレッシュする。"""
    meta = load_json(TOKEN_META_PATH, {})
    now = datetime.now(timezone.utc)

    if not force and meta.get("updated_at"):
        updated_at = datetime.fromisoformat(meta["updated_at"])
        age = now - updated_at
        if age < timedelta(hours=MIN_AGE_HOURS_FOR_REFRESH):
            return {"refreshed": False, "reason": "発行から24時間未満のため更新不要"}
        if age < timedelta(days=REFRESH_INTERVAL_DAYS):
            return {
                "refreshed": False,
                "reason": f"前回更新から{age.days}日目のため更新不要（{REFRESH_INTERVAL_DAYS}日ごとに自動更新）",
            }

    result = _request_json(
        "GET",
        f"{THREADS_API_BASE}/refresh_access_token",
        params={
            "grant_type": "th_refresh_token",
            "access_token": access_token,
        },
    )
    new_token = result.get("access_token")
    expires_in = int(result.get("expires_in", 5184000))
    if not new_token:
        raise ThreadsAPIError(f"トークンのリフレッシュに失敗しました: {result}")

    update_env_value("THREADS_ACCESS_TOKEN", new_token)
    save_json(
        TOKEN_META_PATH,
        {
            "updated_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=expires_in)).isoformat(),
            "expires_in": expires_in,
        },
    )
    return {
        "refreshed": True,
        "access_token": new_token,
        "expires_in": expires_in,
    }


def validate_post_text(text: str, post_type: str) -> str:
    """投稿文の文字数・PR表記（アフィリエイト投稿時）を検証する。"""
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("投稿本文が空です。")
    if len(cleaned) > MAX_TEXT_LENGTH:
        raise ValueError(
            f"投稿本文が{len(cleaned)}文字あります。Threadsの上限（{MAX_TEXT_LENGTH}文字以内）に収めてください。"
        )
    if post_type == "affiliate":
        first_line = cleaned.splitlines()[0]
        if not any(tag in first_line for tag in ("PR", "広告", "AD")):
            raise ValueError(
                "アフィリエイト投稿の1行目（冒頭）に「PR」または「広告」表記が含まれていません。"
            )
    return cleaned


def _wait_for_container_ready(
    creation_id: str, access_token: str, max_wait_seconds: int = 45
) -> None:
    """画像コンテナの処理完了をポーリング待機する。"""
    deadline = time.time() + max_wait_seconds
    while time.time() < deadline:
        status_resp = _request_json(
            "GET",
            f"{THREADS_API_BASE}/{THREADS_API_VERSION}/{creation_id}",
            params={
                "fields": "status,error_message",
                "access_token": access_token,
            },
        )
        status = status_resp.get("status")
        if status == "FINISHED":
            return
        if status == "ERROR":
            raise ThreadsAPIError(
                f"メディアコンテナの処理に失敗しました: {status_resp.get('error_message')}"
            )
        time.sleep(3)
    # ステータスが取得完了にならないまま上限に達した場合も最後の公開試行へ進める


def publish_post(
    *,
    user_id: str,
    access_token: str,
    text: str,
    image_url: str | None = None,
    reply_to_id: str | None = None,
) -> dict[str, Any]:
    """Threads APIの2段階プロセス（コンテナ作成→公開）で投稿（または返信）を実行する。"""
    form_data: dict[str, str] = {
        "text": text,
        "access_token": access_token,
    }
    if reply_to_id:
        form_data["reply_to_id"] = str(reply_to_id)
    if image_url:
        form_data["media_type"] = "IMAGE"
        form_data["image_url"] = image_url
    else:
        form_data["media_type"] = "TEXT"

    container = _request_json(
        "POST",
        f"{THREADS_API_BASE}/{THREADS_API_VERSION}/{user_id}/threads",
        form_data=form_data,
    )
    creation_id = container.get("id")
    if not creation_id:
        raise ThreadsAPIError(f"コンテナの作成に失敗しました: {container}")

    if image_url:
        _wait_for_container_ready(creation_id, access_token)
    else:
        time.sleep(2)

    published = _request_json(
        "POST",
        f"{THREADS_API_BASE}/{THREADS_API_VERSION}/{user_id}/threads_publish",
        form_data={
            "creation_id": creation_id,
            "access_token": access_token,
        },
    )
    return {
        "creation_id": creation_id,
        "post_id": published.get("id"),
        "reply_to_id": reply_to_id,
        "raw": published,
    }
