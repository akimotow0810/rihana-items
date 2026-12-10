"""楽天アフィリエイト×Threads自動投稿＋GitHub Pagesリンク集自動更新 統合CLI。"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# UTF-8で標準出力を出す（Windows環境での文字化け防止）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from env_utils import (
    DATA_DIR,
    ENV_PATH,
    QUEUE_PATH,
    TOPICS_PATH,
    load_env,
    load_history,
    load_json,
    save_history,
    save_json,
    update_env_value,
)
from link_page_builder import build_link_page, git_publish_docs
from rakuten_client import build_sample_item, search_items, select_candidate_item
from threads_client import (
    exchange_short_to_long_token,
    get_me,
    publish_post,
    refresh_long_lived_token,
    validate_post_text,
)

LAST_FETCHED_PATH = DATA_DIR / "last_fetched_item.json"
LAST_MORNING_TOPIC_PATH = DATA_DIR / "last_morning_topic.json"


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _choose_category(
    categories: list[dict[str, Any]],
    recent_categories: list[str],
    requested_id: str | None,
) -> dict[str, Any]:
    """直近の投稿カテゴリと連続しないようにカテゴリを選択する。"""
    if requested_id:
        for cat in categories:
            if cat["id"] == requested_id:
                return cat
        raise ValueError(f"指定されたカテゴリID '{requested_id}' は設定に存在しません。")

    last_cat = recent_categories[-1] if recent_categories else None
    pool = [c for c in categories if c["id"] != last_cat] or categories
    return random.choice(pool)


def cmd_doctor(_args: argparse.Namespace) -> int:
    """設定ファイルと各種APIキーの入力状況を診断する。"""
    env = load_env()
    required_keys = [
        "RAKUTEN_APPLICATION_ID",
        "RAKUTEN_ACCESS_KEY",
        "RAKUTEN_AFFILIATE_ID",
        "RAKUTEN_REFERER_URL",
        "THREADS_ACCESS_TOKEN",
    ]
    checks: dict[str, str] = {}
    missing: list[str] = []
    for key in required_keys:
        val = env.get(key, "")
        if not val or val.startswith("your-"):
            checks[key] = "未設定"
            missing.append(key)
        else:
            checks[key] = "設定済み"

    app_secret = env.get("THREADS_APP_SECRET", "")
    checks["THREADS_APP_SECRET"] = (
        "設定済み"
        if app_secret and not app_secret.startswith("your-")
        else "未設定（長期トークン取得済みなら不要）"
    )
    user_id = env.get("THREADS_USER_ID", "")
    checks["THREADS_USER_ID"] = "設定済み" if user_id else "未設定（自動取得可能）"

    report: dict[str, Any] = {
        "env_file_exists": ENV_PATH.exists(),
        "config_checks": checks,
        "ready": len(missing) == 0,
    }
    if env.get("THREADS_ACCESS_TOKEN") and not env["THREADS_ACCESS_TOKEN"].startswith("your-"):
        try:
            me = get_me(env["THREADS_ACCESS_TOKEN"])
            report["threads_account"] = me
            if not user_id and me.get("id"):
                update_env_value("THREADS_USER_ID", str(me["id"]))
                report["threads_user_id_saved"] = True
        except Exception as exc:
            report["threads_connection_error"] = str(exc)
            report["ready"] = False

    _print_json(report)
    return 0 if report["ready"] else 1


def cmd_init_token(_args: argparse.Namespace) -> int:
    """短期トークンを60日有効の長期トークンへ交換し、ユーザーIDも保存する。"""
    env = load_env()
    token = env.get("THREADS_ACCESS_TOKEN", "")
    app_secret = env.get("THREADS_APP_SECRET", "")
    if not token or token.startswith("your-"):
        raise SystemExit("THREADS_ACCESS_TOKEN が未設定です。.env を確認してください。")

    exchanged = exchange_short_to_long_token(token, app_secret)
    long_token = exchanged["access_token"]
    me = get_me(long_token)
    if me.get("id"):
        update_env_value("THREADS_USER_ID", str(me["id"]))

    _print_json(
        {
            "status": "ok",
            "message": "長期アクセストークン（60日有効）とユーザーIDを .env に保存しました。",
            "threads_user": me,
            "expires_in_seconds": exchanged.get("expires_in"),
        }
    )
    return 0


def cmd_refresh_token(args: argparse.Namespace) -> int:
    """長期トークンの更新チェックおよびリフレッシュを実行する。"""
    env = load_env()
    token = env.get("THREADS_ACCESS_TOKEN", "")
    if not token or token.startswith("your-"):
        raise SystemExit("THREADS_ACCESS_TOKEN が未設定です。.env を確認してください。")
    result = refresh_long_lived_token(token, force=args.force)
    sanitized = {k: v for k, v in result.items() if k != "access_token"}
    _print_json(sanitized)
    return 0


def _choose_price_tier(
    filters: dict[str, Any], requested_tier: str | None
) -> str:
    """プチプラ枠(petit)と本命高単価枠(hero)を選ぶ。5と0のつく日は高単価比率を上げる。"""
    if requested_tier in ("petit", "hero"):
        return requested_tier
    today_day = datetime.now().day
    is_5_0_day = today_day % 5 == 0
    hero_prob = float(
        filters.get(
            "hero_probability_5_0_day" if is_5_0_day else "hero_probability_normal",
            0.7 if is_5_0_day else 0.35,
        )
    )
    return "hero" if random.random() < hero_prob else "petit"


RAKUTEN_PORTAL_URL = "https://webservice.rakuten.co.jp/app/list"


def check_rakuten_portal_status() -> dict[str, Any]:
    """Rakuten Developersポータルが503エラーから復旧したかを確認する。"""
    req = urllib.request.Request(
        RAKUTEN_PORTAL_URL,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "ja,en;q=0.9",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read(2048).decode("utf-8", errors="replace")
            is_503 = resp.status == 503 or "503 Service Temporarily Unavailable" in body
            return {
                "url": RAKUTEN_PORTAL_URL,
                "status_code": resp.status,
                "recovered": not is_503,
                "message": (
                    "楽天ウェブサービス（Rakuten Developers）が復旧しています！Application IDとAccess Keyを取得してAPIモードへ切り替え可能です。"
                    if not is_503
                    else "楽天ウェブサービスはまだ503エラー継続中です。"
                ),
            }
    except urllib.error.HTTPError as exc:
        recovered = exc.code in (301, 302, 303, 307, 308, 401)
        return {
            "url": RAKUTEN_PORTAL_URL,
            "status_code": exc.code,
            "recovered": recovered,
            "message": (
                "楽天ウェブサービスが応答しています（ログイン画面へ遷移可能）。APIキー取得をお試しください。"
                if recovered
                else f"楽天ウェブサービスはまだ利用不可（HTTP {exc.code}）です。"
            ),
        }
    except Exception as exc:
        return {
            "url": RAKUTEN_PORTAL_URL,
            "status_code": None,
            "recovered": False,
            "message": f"接続確認に失敗しました: {exc}",
        }


def cmd_check_rakuten_portal(_args: argparse.Namespace) -> int:
    """Rakuten Developersポータルの復旧状況を確認してJSON出力する。"""
    status = check_rakuten_portal_status()
    _print_json(status)
    return 0 if status["recovered"] else 1


def _has_rakuten_api_keys(env: dict[str, str]) -> bool:
    app_id = env.get("RAKUTEN_APPLICATION_ID", "")
    access_key = env.get("RAKUTEN_ACCESS_KEY", "")
    return bool(
        app_id
        and access_key
        and not app_id.startswith("your-")
        and not access_key.startswith("your-")
    )


def _select_from_queue(
    *,
    history: dict[str, Any],
    preferred_category_id: str | None,
    preferred_tier: str,
) -> tuple[dict[str, Any] | None, int]:
    """config/item_queue.json から未投稿の商品を優先条件に沿って1件選ぶ。"""
    queue_items = load_json(QUEUE_PATH, [])
    if not isinstance(queue_items, list):
        return None, 0

    posted_codes = set(history.get("posted_item_codes", []))
    recent_cats = history.get("recent_categories", [])
    last_cat = recent_cats[-1] if recent_cats else None

    unposted = [
        item
        for item in queue_items
        if isinstance(item, dict)
        and item.get("item_code")
        and item.get("affiliate_url")
        and item["item_code"] not in posted_codes
    ]
    if not unposted:
        return None, 0

    def _matches_cat(item: dict[str, Any]) -> bool:
        if preferred_category_id:
            return item.get("category_id") == preferred_category_id
        return item.get("category_id") != last_cat

    def _matches_tier(item: dict[str, Any]) -> bool:
        return item.get("price_tier") == preferred_tier

    pools = [
        [i for i in unposted if _matches_cat(i) and _matches_tier(i)],
        [i for i in unposted if _matches_cat(i)],
        [i for i in unposted if _matches_tier(i)],
        unposted,
    ]
    for pool in pools:
        if pool:
            chosen = dict(random.choice(pool))
            chosen["source"] = "queue"
            return chosen, len(unposted) - 1
    return None, 0


def cmd_fetch_item(args: argparse.Namespace) -> int:
    """楽天APIまたは予約キュー(config/item_queue.json)から未投稿商品を1件抽出する。"""
    topics = load_json(TOPICS_PATH, {})
    categories = topics.get("categories", [])
    filters = topics.get("rakuten_filters", {})
    price_tiers = topics.get("price_tiers", {})
    history = load_history()

    category = _choose_category(
        categories,
        history.get("recent_categories", []),
        args.category,
    )
    tier = _choose_price_tier(filters, args.tier)
    tier_cfg = price_tiers.get(tier, {})

    kw_key = "hero_keywords" if tier == "hero" else "petit_keywords"
    keywords = list(category.get(kw_key) or category.get("keywords", []))
    random.shuffle(keywords)
    if args.keyword:
        keywords = [args.keyword]

    # 価格帯（プチプラ: 500〜3,500円 / 本命高単価: 4,000〜25,000円）を適用
    min_price = int(tier_cfg.get("min_price", filters.get("min_price", 500)))
    max_price = int(tier_cfg.get("max_price", filters.get("max_price", 25000)))

    if args.dry_run:
        sample = build_sample_item(category["label"], keywords[0])
        sample["category_id"] = category["id"]
        sample["price_tier"] = tier
        sample["price_tier_label"] = tier_cfg.get("label", tier)
        sample["price"] = 9800 if tier == "hero" else 2480
        sample["source"] = "dry_run"
        save_json(LAST_FETCHED_PATH, sample)
        _print_json(sample)
        return 0

    env = load_env()
    use_api = args.source == "api" or (args.source == "auto" and _has_rakuten_api_keys(env))

    if not use_api:
        selected, remaining = _select_from_queue(
            history=history,
            preferred_category_id=args.category,
            preferred_tier=tier,
        )
        if not selected:
            raise SystemExit(
                "予約キュー（config/item_queue.json）に未投稿の商品が残っていません。商品を補充するか楽天APIキーを設定してください。"
            )
        selected["queue_remaining_after_post"] = remaining
        selected["rakuten_portal_status"] = check_rakuten_portal_status()
        save_json(LAST_FETCHED_PATH, selected)
        _print_json(selected)
        return 0

    posted_codes = set(history.get("posted_item_codes", []))
    for kw in keywords[:5]:
        items = search_items(
            application_id=env.get("RAKUTEN_APPLICATION_ID", ""),
            access_key=env.get("RAKUTEN_ACCESS_KEY", ""),
            affiliate_id=env.get("RAKUTEN_AFFILIATE_ID", ""),
            referer_url=env.get("RAKUTEN_REFERER_URL", ""),
            keyword=kw,
            min_price=min_price,
            max_price=max_price,
            hits=int(filters.get("hits", 30)),
        )
        selected = select_candidate_item(
            items=items,
            posted_item_codes=posted_codes,
            min_review_average=float(filters.get("min_review_average", 4.3)),
            min_review_count=int(filters.get("min_review_count", 30)),
        )
        if selected:
            selected["category_id"] = category["id"]
            selected["category_label"] = category["label"]
            selected["price_tier"] = tier
            selected["price_tier_label"] = tier_cfg.get("label", tier)
            selected["search_keyword"] = kw
            selected["source"] = "api"
            save_json(LAST_FETCHED_PATH, selected)
            _print_json(selected)
            return 0

    raise SystemExit("条件に合う未投稿の商品が見つかりませんでした。キーワードを見直してください。")


def cmd_pick_morning_topic(_args: argparse.Namespace) -> int:
    """直近と被らない朝の共感ポスト用テーマを1件選んでJSON出力する。"""
    topics = load_json(TOPICS_PATH, {})
    all_topics: list[str] = topics.get("morning_empathy_topics", [])
    if not all_topics:
        raise SystemExit("config/topics.json に morning_empathy_topics が設定されていません。")

    history = load_history()
    recent = set(history.get("recent_morning_topics", [])[-4:])
    pool = [t for t in all_topics if t not in recent] or all_topics
    chosen = random.choice(pool)
    payload = {
        "post_type": "empathy",
        "topic": chosen,
        "persona": topics.get("persona", {}),
    }
    save_json(LAST_MORNING_TOPIC_PATH, payload)
    _print_json(payload)
    return 0


def cmd_build_site(args: argparse.Namespace) -> int:
    """GitHub Pages用のリンク集ページ（docs/index.html）を生成し、必要ならpushする。"""
    build_result = build_link_page(use_sample_if_empty=args.sample)
    output: dict[str, Any] = {"build": build_result}
    if args.push:
        output["git"] = git_publish_docs()
    _print_json(output)
    return 0


def _build_reply_text(
    *,
    affiliate_url: str,
    reply_text: str | None,
    reply_text_file: str | None,
    reply_link: bool,
) -> str | None:
    """返信コメント本文を生成・検証する。"""
    if reply_text_file:
        raw = Path(reply_text_file).read_text(encoding="utf-8")
        return validate_post_text(raw, "affiliate")
    if reply_text:
        return validate_post_text(reply_text, "affiliate")
    if not reply_link:
        return None
    if not affiliate_url:
        raise ValueError("--reply-link 指定時は affiliate_url（または --from-fetched）が必要です。")

    full_reply = (
        f"PR｜ご紹介したアイテムはこちら👇\n{affiliate_url}\n\n"
        "過去のまとめはプロフィール下のリンクから見られます🧸"
    )
    if len(full_reply) <= 500:
        return validate_post_text(full_reply, "affiliate")

    compact_reply = f"PR｜ご紹介したアイテムはこちら👇\n{affiliate_url}"
    return validate_post_text(compact_reply, "affiliate")


def cmd_post(args: argparse.Namespace) -> int:
    """Threadsへ投稿し、必要に応じて返信コメント（リンク）とリンク集ページも自動更新する。"""
    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8")
    elif args.text:
        text = args.text
    else:
        raise SystemExit("--text または --text-file のいずれかを指定してください。")

    validated_text = validate_post_text(text, args.post_type)

    # 直近のfetch-item情報があればメタデータを自動補完する
    fetched: dict[str, Any] = {}
    if args.from_fetched and LAST_FETCHED_PATH.exists():
        fetched = load_json(LAST_FETCHED_PATH, {})

    image_url = args.image_url or fetched.get("image_url") or ""
    item_code = args.item_code or fetched.get("item_code") or ""
    category_id = args.category_id or fetched.get("category_id") or ""
    category_label = args.category_label or fetched.get("category_label") or ""
    item_name = args.item_name or fetched.get("item_name") or ""
    affiliate_url = args.affiliate_url or fetched.get("affiliate_url") or ""
    price = args.price if args.price is not None else int(fetched.get("price") or 0)
    review_average = float(fetched.get("review_average") or 0.0)
    review_count = int(fetched.get("review_count") or 0)

    reply_body = _build_reply_text(
        affiliate_url=affiliate_url,
        reply_text=args.reply_text,
        reply_text_file=args.reply_text_file,
        reply_link=args.reply_link,
    )

    if args.dry_run:
        _print_json(
            {
                "dry_run": True,
                "post_type": args.post_type,
                "char_count": len(validated_text),
                "text": validated_text,
                "reply_text": reply_body,
                "reply_char_count": len(reply_body) if reply_body else 0,
                "image_url": image_url or None,
                "item_code": item_code or None,
                "item_name": item_name or None,
                "price": price or None,
                "affiliate_url": affiliate_url or None,
                "category_id": category_id or None,
                "category_label": category_label or None,
            }
        )
        return 0

    env = load_env()
    token = env.get("THREADS_ACCESS_TOKEN", "")
    if not token or token.startswith("your-"):
        raise SystemExit("THREADS_ACCESS_TOKEN が未設定です。.env を確認してください。")

    # 30日以上経過していれば自動で長期トークンを更新
    refresh_result = refresh_long_lived_token(token, force=False)
    if refresh_result.get("refreshed") and refresh_result.get("access_token"):
        token = refresh_result["access_token"]

    user_id = env.get("THREADS_USER_ID", "")
    if not user_id:
        me = get_me(token)
        user_id = str(me["id"])
        update_env_value("THREADS_USER_ID", user_id)

    published = publish_post(
        user_id=user_id,
        access_token=token,
        text=validated_text,
        image_url=image_url or None,
    )

    # 返信コメント（アフィリエイトリンク）をツリー投稿
    reply_published = None
    reply_error = None
    if reply_body and published.get("post_id"):
        time.sleep(3)
        try:
            reply_published = publish_post(
                user_id=user_id,
                access_token=token,
                text=reply_body,
                image_url=None,
                reply_to_id=str(published["post_id"]),
            )
        except Exception as exc:
            reply_error = (
                f"返信コメントの投稿に失敗しました（Metaアプリで threads_manage_replies 権限の追加とトークン再発行が必要です）: {exc}"
            )

    topic_value = args.topic or ""
    if not topic_value and args.from_topic and LAST_MORNING_TOPIC_PATH.exists():
        saved_topic = load_json(LAST_MORNING_TOPIC_PATH, {})
        topic_value = str(saved_topic.get("topic") or "")

    # 履歴を保存
    history = load_history()
    if item_code and item_code not in history["posted_item_codes"]:
        history["posted_item_codes"].append(item_code)
    if category_id:
        history["recent_categories"].append(category_id)
        history["recent_categories"] = history["recent_categories"][-10:]
    if topic_value:
        history["recent_morning_topics"].append(topic_value)
        history["recent_morning_topics"] = history["recent_morning_topics"][-10:]

    # リンク集用の短い紹介文（本文からURL行とリプ案内行を除いた要約）
    summary_lines = [
        line.strip()
        for line in validated_text.splitlines()
        if line.strip()
        and not line.strip().startswith("http")
        and "返信欄" not in line
        and "リプ欄" not in line
    ]
    summary_text = args.summary or "\n".join(summary_lines[:3])[:160]

    history["posts"].append(
        {
            "posted_at": datetime.now(timezone.utc).isoformat(),
            "post_type": args.post_type,
            "post_id": published.get("post_id"),
            "reply_post_id": reply_published.get("post_id") if reply_published else None,
            "item_code": item_code or None,
            "item_name": item_name or None,
            "price": price or 0,
            "review_average": review_average,
            "review_count": review_count,
            "affiliate_url": affiliate_url or None,
            "category_id": category_id or None,
            "category_label": category_label or None,
            "topic": topic_value or None,
            "image_url": image_url or None,
            "summary": summary_text,
            "text_preview": validated_text[:100],
        }
    )
    save_history(history)

    # アフィリエイト投稿時はリンク集（docs/index.html）も自動更新
    site_update = None
    git_result = None
    if args.post_type == "affiliate" and not args.no_site_update:
        site_update = build_link_page(use_sample_if_empty=False)
        if not args.no_git_push:
            git_result = git_publish_docs(
                commit_message=f"リンク集に商品を追加: {item_name[:40] or item_code}"
            )

    _print_json(
        {
            "status": "published",
            "post_id": published.get("post_id"),
            "reply_post_id": reply_published.get("post_id") if reply_published else None,
            "reply_error": reply_error,
            "token_refreshed": bool(refresh_result.get("refreshed")),
            "char_count": len(validated_text),
            "site_update": site_update,
            "git_publish": git_result,
        }
    )
    return 1 if reply_error else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="3児ママアカウント向け 楽天アフィリエイト×Threads自動投稿＋リンク集自動更新CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doctor = sub.add_parser("doctor", help="設定ファイルとThreads接続を確認する")
    p_doctor.set_defaults(func=cmd_doctor)

    p_init = sub.add_parser("init-token", help="短期トークンを長期トークン(60日)へ交換する")
    p_init.set_defaults(func=cmd_init_token)

    p_refresh = sub.add_parser("refresh-token", help="長期トークンの自動更新をチェック・実行する")
    p_refresh.add_argument("--force", action="store_true", help="経過日数に関わらず強制更新する")
    p_refresh.set_defaults(func=cmd_refresh_token)

    p_fetch = sub.add_parser("fetch-item", help="楽天APIまたは予約キューから未投稿商品を1件取得する")
    p_fetch.add_argument(
        "--category",
        help="カテゴリIDを指定 (childcare / storage / cleaning / daily)",
    )
    p_fetch.add_argument(
        "--tier",
        choices=("petit", "hero"),
        help="価格帯枠を手動指定（petit: 500〜3,500円 / hero: 4,000〜25,000円）",
    )
    p_fetch.add_argument(
        "--source",
        choices=("auto", "api", "queue"),
        default="auto",
        help="取得元（auto: APIキーがあればAPI、なければ予約キュー）",
    )
    p_fetch.add_argument("--keyword", help="任意の検索キーワードを指定")
    p_fetch.add_argument("--dry-run", action="store_true", help="APIを呼ばずにサンプルデータを返す")
    p_fetch.set_defaults(func=cmd_fetch_item)

    p_portal = sub.add_parser(
        "check-rakuten-portal",
        help="Rakuten Developersポータルが503から復旧しているか確認する",
    )
    p_portal.set_defaults(func=cmd_check_rakuten_portal)

    p_morning = sub.add_parser("pick-morning-topic", help="朝の共感ポスト用テーマを1件取得する")
    p_morning.set_defaults(func=cmd_pick_morning_topic)

    p_site = sub.add_parser("build-site", help="GitHub Pages用のリンク集ページ(docs/index.html)を生成する")
    p_site.add_argument("--sample", action="store_true", help="投稿履歴が空の場合にサンプル商品で生成する")
    p_site.add_argument("--push", action="store_true", help="生成後にdocs/をgit commit & pushする")
    p_site.set_defaults(func=cmd_build_site)

    p_post = sub.add_parser("post", help="Threadsへ投稿し、アフィリエイト時はリンク集も自動更新する")
    p_post.add_argument(
        "--post-type",
        choices=("affiliate", "empathy"),
        default="affiliate",
        help="投稿種別（affiliateは冒頭PR表記を必須チェック）",
    )
    p_post.add_argument("--text", help="投稿本文")
    p_post.add_argument("--text-file", help="投稿本文を格納したUTF-8テキストファイルのパス")
    p_post.add_argument(
        "--from-fetched",
        action="store_true",
        help="直前のfetch-itemで取得した商品メタデータを自動で引き継ぐ",
    )
    p_post.add_argument("--image-url", help="添付する楽天公式の商品画像URL")
    p_post.add_argument("--item-code", help="重複管理用の楽天商品コード")
    p_post.add_argument("--item-name", help="リンク集表示用の商品名")
    p_post.add_argument("--price", type=int, help="リンク集表示用の価格")
    p_post.add_argument("--affiliate-url", help="リンク集表示用の楽天アフィリエイトリンク")
    p_post.add_argument("--category-id", help="カテゴリローテーション管理用ID")
    p_post.add_argument("--category-label", help="リンク集表示用のカテゴリ名")
    p_post.add_argument("--summary", help="リンク集カードに表示するひとこと説明")
    p_post.add_argument(
        "--reply-link",
        action="store_true",
        help="メイン投稿の直後に、自分の投稿への返信コメントとしてアフィリエイトリンクを自動投稿する",
    )
    p_post.add_argument("--reply-text", help="返信コメントの本文を直接指定する")
    p_post.add_argument("--reply-text-file", help="返信コメント本文を格納したUTF-8ファイルパス")
    p_post.add_argument(
        "--from-topic",
        action="store_true",
        help="直前のpick-morning-topicで保存したテーマを自動で引き継ぐ",
    )
    p_post.add_argument("--topic", help="朝の共感テーマ記録用")
    p_post.add_argument("--no-site-update", action="store_true", help="リンク集ページの自動更新をスキップ")
    p_post.add_argument("--no-git-push", action="store_true", help="GitHub Pagesへの自動pushをスキップ")
    p_post.add_argument("--dry-run", action="store_true", help="実際の投稿を行わず検証結果のみ出力")
    p_post.set_defaults(func=cmd_post)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
