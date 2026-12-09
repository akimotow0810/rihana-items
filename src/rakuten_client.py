"""楽天市場商品検索API（新OpenAPI基盤）クライアント。"""

from __future__ import annotations

import json
import random
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

RAKUTEN_SEARCH_ENDPOINT = (
    "https://openapi.rakuten.co.jp/ichibams/api/IchibaItem/Search/20220601"
)


class RakutenAPIError(RuntimeError):
    """楽天API呼び出し時のエラー。"""


def _extract_origin(referer_url: str) -> str:
    """URLからOriginヘッダー用のスキーム＋ホスト部を抽出する。"""
    parsed = urllib.parse.urlparse(referer_url)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return referer_url.rstrip("/")


def _pick_best_image_url(item: dict[str, Any], verify_head: bool = True) -> str:
    """楽天APIの商品情報から無加工の公式画像URLを取得する。"""
    image_list = item.get("mediumImageUrls") or item.get("smallImageUrls") or []
    if not image_list:
        return ""
    first = image_list[0]
    raw_url = first.get("imageUrl", "") if isinstance(first, dict) else str(first)
    if not raw_url:
        return ""

    # 縮小クエリ(?_ex=128x128)を外したオリジナル画像URLを優先（加工ではなく元画像参照）
    clean_url = raw_url.split("?_ex=")[0]
    if not verify_head or clean_url == raw_url:
        return clean_url

    req = urllib.request.Request(clean_url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if 200 <= resp.status < 300:
                return clean_url
    except Exception:
        pass
    return raw_url


def search_items(
    *,
    application_id: str,
    access_key: str,
    affiliate_id: str,
    referer_url: str,
    keyword: str,
    min_price: int = 800,
    max_price: int = 25000,
    hits: int = 30,
) -> list[dict[str, Any]]:
    """楽天市場商品検索APIから商品リストを取得する。"""
    if not application_id or application_id.startswith("your-"):
        raise RakutenAPIError("RAKUTEN_APPLICATION_ID が未設定です。.env を確認してください。")
    if not access_key or access_key.startswith("your-"):
        raise RakutenAPIError("RAKUTEN_ACCESS_KEY が未設定です。.env を確認してください。")
    if not affiliate_id or affiliate_id.startswith("your-"):
        raise RakutenAPIError("RAKUTEN_AFFILIATE_ID が未設定です。.env を確認してください。")

    params = {
        "applicationId": application_id,
        "accessKey": access_key,
        "affiliateId": affiliate_id,
        "keyword": keyword,
        "format": "json",
        "formatVersion": "2",
        "hits": str(min(max(hits, 1), 30)),
        "sort": "-reviewCount",
        "availability": "1",
        "imageFlag": "1",
        "minPrice": str(min_price),
        "maxPrice": str(max_price),
    }
    url = f"{RAKUTEN_SEARCH_ENDPOINT}?{urllib.parse.urlencode(params)}"
    headers = {
        "User-Agent": "threads-rakuten-autopost/1.0",
        "Accept": "application/json",
    }
    if referer_url:
        headers["Referer"] = referer_url
        headers["Origin"] = _extract_origin(referer_url)

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RakutenAPIError(
            f"楽天APIエラー (HTTP {exc.code}): {body}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RakutenAPIError(f"楽天APIへの接続に失敗しました: {exc}") from exc

    return payload.get("Items", [])


def select_candidate_item(
    *,
    items: list[dict[str, Any]],
    posted_item_codes: set[str],
    min_review_average: float = 4.3,
    min_review_count: int = 30,
    verify_image_head: bool = True,
) -> dict[str, Any] | None:
    """高評価かつ未投稿の商品をスコアリングして1件選出する。"""
    candidates: list[tuple[float, dict[str, Any]]] = []
    for raw in items:
        item = raw.get("Item", raw) if isinstance(raw, dict) else {}
        item_code = str(item.get("itemCode", "")).strip()
        affiliate_url = str(item.get("affiliateUrl", "")).strip()
        review_avg = float(item.get("reviewAverage", 0) or 0)
        review_count = int(item.get("reviewCount", 0) or 0)
        if not item_code or item_code in posted_item_codes:
            continue
        if not affiliate_url:
            continue
        if review_avg < min_review_average or review_count < min_review_count:
            continue

        image_url = _pick_best_image_url(item, verify_head=verify_image_head)
        if not image_url:
            continue

        # レビュー評価と件数のバランスに少しランダム性を加え、上位から自然に入れ替える
        score = (review_avg * 20.0) + min(review_count, 1000) * 0.03 + random.uniform(0, 5)
        caption = str(item.get("itemCaption", "")).replace("\r", " ").replace("\n", " ").strip()
        candidates.append(
            (
                score,
                {
                    "item_code": item_code,
                    "item_name": str(item.get("itemName", "")).strip(),
                    "price": int(item.get("itemPrice", 0) or 0),
                    "shop_name": str(item.get("shopName", "")).strip(),
                    "review_average": review_avg,
                    "review_count": review_count,
                    "affiliate_url": affiliate_url,
                    "item_url": str(item.get("itemUrl", "")).strip(),
                    "image_url": image_url,
                    "caption_excerpt": caption[:300],
                },
            )
        )

    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def build_sample_item(category_label: str, keyword: str) -> dict[str, Any]:
    """ドライラン検証用のサンプル商品データを返す。"""
    return {
        "item_code": "sample-shop:10000001",
        "item_name": f"【テスト商品】{keyword} 3児ママに人気の時短アイテム",
        "price": 2980,
        "shop_name": "サンプルショップ楽天市場店",
        "review_average": 4.68,
        "review_count": 412,
        "affiliate_url": "https://hb.afl.rakuten.co.jp/ichiba/sample-affiliate-link/",
        "item_url": "https://item.rakuten.co.jp/sample-shop/10000001/",
        "image_url": "https://thumbnail.image.rakuten.co.jp/@0_mall/sample/cabinet/sample.jpg",
        "caption_excerpt": "忙しい育児や家事の合間にサッと使えて片付けも簡単な高評価アイテムです。",
        "category_label": category_label,
        "search_keyword": keyword,
        "dry_run": True,
    }
