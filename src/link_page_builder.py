"""GitHub Pages向けのスマホ最適化・楽天愛用品リンク集（docs/index.html）自動生成モジュール。"""

from __future__ import annotations

import html
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from env_utils import PROJECT_ROOT, TOPICS_PATH, load_history, load_json

DOCS_DIR = PROJECT_ROOT / "docs"
DOCS_ASSETS_DIR = DOCS_DIR / "assets"
ICON_SOURCE_PATH = PROJECT_ROOT / "assets" / "profile_icon.jpg"
SITE_HTML_PATH = DOCS_DIR / "index.html"
SITE_ITEMS_JSON_PATH = DOCS_DIR / "items.json"


def _copy_profile_icon() -> bool:
    """プロフィールアイコンをdocs/assetsへコピーする。"""
    if not ICON_SOURCE_PATH.exists():
        return False
    DOCS_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ICON_SOURCE_PATH, DOCS_ASSETS_DIR / "profile_icon.jpg")
    return True


def _extract_affiliate_items(history: dict[str, Any]) -> list[dict[str, Any]]:
    """投稿履歴からリンク集掲載対象のアフィリエイト商品を新着順で抽出する。"""
    items: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    for post in reversed(history.get("posts", [])):
        if post.get("post_type") != "affiliate":
            continue
        affiliate_url = str(post.get("affiliate_url") or "").strip()
        if not affiliate_url:
            continue
        item_code = str(post.get("item_code") or "").strip()
        if item_code and item_code in seen_codes:
            continue
        if item_code:
            seen_codes.add(item_code)
        items.append(
            {
                "item_code": item_code,
                "item_name": str(post.get("item_name") or "楽天おすすめアイテム").strip(),
                "price": int(post.get("price") or 0),
                "review_average": float(post.get("review_average") or 0.0),
                "review_count": int(post.get("review_count") or 0),
                "category_id": str(post.get("category_id") or "other"),
                "category_label": str(post.get("category_label") or "おすすめ"),
                "affiliate_url": affiliate_url,
                "image_url": str(post.get("image_url") or "").strip(),
                "summary": str(post.get("summary") or post.get("text_preview") or "").strip(),
                "posted_at": str(post.get("posted_at") or ""),
            }
        )
    return items


def _build_sample_items() -> list[dict[str, Any]]:
    """初回プレビュー確認用のサンプル商品リストを返す。"""
    now = datetime.now(timezone.utc).isoformat()
    return [
        {
            "item_code": "sample:childcare-1",
            "item_name": "【サンプル】食洗機OK シリコンお食事ビブ（プチプラ時短）",
            "price": 1480,
            "review_average": 4.72,
            "review_count": 620,
            "category_id": "childcare",
            "category_label": "時短育児グッズ",
            "affiliate_url": "https://www.rakuten.co.jp/",
            "image_url": "",
            "summary": "食べこぼしポケット付きで丸洗いOK。0歳〜3歳の食事後の片付けがぐっとラクになりそうな高評価アイテム。",
            "posted_at": now,
        },
        {
            "item_code": "sample:storage-1",
            "item_name": "【サンプル】キャスター付き 大容量おもちゃ収納ラック",
            "price": 4980,
            "review_average": 4.61,
            "review_count": 310,
            "category_id": "storage",
            "category_label": "散らからない収納",
            "affiliate_url": "https://www.rakuten.co.jp/",
            "image_url": "",
            "summary": "ポイポイ入れるだけで6歳・3歳でも自分で片付けやすい設計。掃除のときに動かせるキャスター付き。",
            "posted_at": now,
        },
        {
            "item_code": "sample:cleaning-1",
            "item_name": "【サンプル】こすらず落とす お風呂用カビ取りジェル",
            "price": 1980,
            "review_average": 4.58,
            "review_count": 890,
            "category_id": "cleaning",
            "category_label": "ズボラお掃除アイテム",
            "affiliate_url": "https://www.rakuten.co.jp/",
            "image_url": "",
            "summary": "塗って放置するだけなので、子どもが寝たあとの5分リセット掃除にもぴったり。",
            "posted_at": now,
        },
    ]


def build_link_page(*, use_sample_if_empty: bool = False) -> dict[str, Any]:
    """`docs/index.html` と `docs/items.json` を生成する。"""
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    has_icon = _copy_profile_icon()

    topics = load_json(TOPICS_PATH, {})
    persona = topics.get("persona", {})
    categories = topics.get("categories", [])
    history = load_history()

    items = _extract_affiliate_items(history)
    is_sample = False
    if not items and use_sample_if_empty:
        items = _build_sample_items()
        is_sample = True

    SITE_ITEMS_JSON_PATH.write_text(
        json.dumps(items, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    page_title = html.escape(persona.get("name", "りはな｜3児ママ（6歳・3歳・0歳）"))
    tagline = html.escape(
        persona.get(
            "tagline",
            "ズボラでも回る家づくり🧸 6歳・3歳・0歳ママの時短・収納・お掃除アイテムまとめ",
        )
    )
    threads_url = html.escape(
        persona.get("threads_url", "https://www.threads.com/@rihana_3kids_life")
    )
    threads_handle = html.escape(persona.get("threads_handle", "@rihana_3kids_life"))
    updated_label = datetime.now().strftime("%Y/%m/%d %H:%M")

    # カテゴリタブ生成
    tab_buttons = [
        '<button class="tab active" data-category="all" type="button">すべて</button>'
    ]
    for cat in categories:
        cid = html.escape(cat["id"])
        clabel = html.escape(cat["label"])
        tab_buttons.append(
            f'<button class="tab" data-category="{cid}" type="button">{clabel}</button>'
        )

    icon_html = (
        '<img class="avatar" src="./assets/profile_icon.jpg" alt="プロフィールイラスト" />'
        if has_icon
        else '<div class="avatar avatar-fallback">🧸</div>'
    )

    items_json_escaped = json.dumps(items, ensure_ascii=False).replace("</", "<\\/")

    html_doc = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{page_title}｜楽天アイテムまとめ</title>
  <meta name="description" content="{tagline}" />
  <style>
    :root {{
      --bg: #fdfaf6;
      --surface: #ffffff;
      --accent: #d98c7a;
      --accent-dark: #bf6d5a;
      --soft: #f5ebe2;
      --text: #3d342f;
      --muted: #7a6d65;
      --border: #ecdcd0;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Yu Gothic UI", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.6;
    }}
    .wrap {{
      max-width: 680px;
      margin: 0 auto;
      padding: 20px 16px 48px;
    }}
    .pr-banner {{
      background: var(--soft);
      color: var(--muted);
      font-size: 12px;
      text-align: center;
      padding: 6px 10px;
      border-radius: 999px;
      margin-bottom: 16px;
    }}
    .profile {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 20px;
      padding: 20px 18px;
      text-align: center;
      box-shadow: 0 4px 16px rgba(105, 76, 57, 0.05);
    }}
    .avatar {{
      width: 96px;
      height: 96px;
      border-radius: 50%;
      object-fit: cover;
      border: 3px solid var(--soft);
      display: block;
      margin: 0 auto 12px;
    }}
    .avatar-fallback {{
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 38px;
      background: var(--soft);
    }}
    h1 {{
      font-size: 18px;
      margin: 0 0 6px;
    }}
    .tagline {{
      font-size: 13px;
      color: var(--muted);
      margin: 0 0 12px;
    }}
    .threads-link {{
      display: inline-block;
      font-size: 13px;
      color: var(--accent-dark);
      text-decoration: none;
      background: var(--soft);
      padding: 6px 14px;
      border-radius: 999px;
      font-weight: 600;
    }}
    .controls {{
      margin: 18px 0 14px;
    }}
    .search-input {{
      width: 100%;
      padding: 10px 14px;
      border: 1px solid var(--border);
      border-radius: 12px;
      font-size: 14px;
      background: var(--surface);
      color: var(--text);
      margin-bottom: 10px;
    }}
    .tabs {{
      display: flex;
      gap: 8px;
      overflow-x: auto;
      padding-bottom: 4px;
    }}
    .tab {{
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      padding: 7px 13px;
      border-radius: 999px;
      font-size: 13px;
      white-space: nowrap;
      cursor: pointer;
    }}
    .tab.active {{
      background: var(--accent);
      border-color: var(--accent);
      color: #ffffff;
      font-weight: 600;
    }}
    .grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 14px;
    }}
    @media (min-width: 560px) {{
      .grid {{
        grid-template-columns: 1fr 1fr;
      }}
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      box-shadow: 0 3px 12px rgba(105, 76, 57, 0.04);
    }}
    /* 楽天規約遵守のため画像をトリミング・文字乗せせず無加工のまま表示 */
    .card-img-box {{
      background: #ffffff;
      width: 100%;
      aspect-ratio: 1 / 1;
      display: flex;
      align-items: center;
      justify-content: center;
      border-bottom: 1px solid var(--soft);
      padding: 10px;
    }}
    .card-img-box img {{
      max-width: 100%;
      max-height: 100%;
      object-fit: contain;
      display: block;
    }}
    .img-placeholder {{
      color: var(--muted);
      font-size: 13px;
    }}
    .card-body {{
      padding: 14px;
      display: flex;
      flex-direction: column;
      flex: 1;
    }}
    .badge {{
      display: inline-block;
      align-self: flex-start;
      font-size: 11px;
      background: var(--soft);
      color: var(--accent-dark);
      padding: 3px 9px;
      border-radius: 999px;
      margin-bottom: 8px;
      font-weight: 600;
    }}
    .item-title {{
      font-size: 14px;
      font-weight: 700;
      margin: 0 0 6px;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}
    .meta {{
      font-size: 13px;
      color: var(--muted);
      margin-bottom: 8px;
    }}
    .price {{
      font-size: 16px;
      font-weight: 700;
      color: var(--accent-dark);
      margin-right: 8px;
    }}
    .summary {{
      font-size: 13px;
      color: var(--text);
      margin: 0 0 12px;
      flex: 1;
      white-space: pre-line;
    }}
    .cta {{
      display: block;
      text-align: center;
      background: var(--accent);
      color: #ffffff;
      text-decoration: none;
      padding: 10px 12px;
      border-radius: 10px;
      font-size: 14px;
      font-weight: 700;
    }}
    .cta:hover {{
      background: var(--accent-dark);
    }}
    .empty {{
      text-align: center;
      color: var(--muted);
      background: var(--surface);
      border: 1px dashed var(--border);
      border-radius: 16px;
      padding: 32px 16px;
      font-size: 14px;
    }}
    footer {{
      text-align: center;
      font-size: 12px;
      color: var(--muted);
      margin-top: 28px;
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="pr-banner">PR｜当ページは楽天アフィリエイトの広告リンクを含みます</div>

    <header class="profile">
      {icon_html}
      <h1>{page_title}</h1>
      <p class="tagline">{tagline}</p>
      <a class="threads-link" href="{threads_url}" target="_blank" rel="noopener noreferrer">Threads ({threads_handle}) を見る</a>
    </header>

    <section class="controls">
      <input id="searchInput" class="search-input" type="search" placeholder="キーワードで探す（例：離乳食、収納、お風呂）" />
      <div class="tabs" id="tabs">
        {"".join(tab_buttons)}
      </div>
    </section>

    <main id="itemGrid" class="grid"></main>
    <div id="emptyState" class="empty" style="display:none;">
      該当するアイテムはまだありません。Threadsの投稿に合わせて随時追加されます。
    </div>

    <footer>
      最終更新：{updated_label} ／ 価格・在庫状況は楽天市場の最新情報をご確認ください。
    </footer>
  </div>

  <script>
    const ITEMS = {items_json_escaped};
    let currentCategory = "all";
    let currentQuery = "";

    const grid = document.getElementById("itemGrid");
    const emptyState = document.getElementById("emptyState");
    const searchInput = document.getElementById("searchInput");
    const tabs = document.querySelectorAll(".tab");

    function escapeHtml(str) {{
      return String(str || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }}

    function formatPrice(price) {{
      return price > 0 ? "¥" + Number(price).toLocaleString("ja-JP") : "";
    }}

    function render() {{
      const q = currentQuery.trim().toLowerCase();
      const filtered = ITEMS.filter((item) => {{
        const matchCat = currentCategory === "all" || item.category_id === currentCategory;
        const hay = (item.item_name + " " + item.summary + " " + item.category_label).toLowerCase();
        const matchQ = !q || hay.includes(q);
        return matchCat && matchQ;
      }});

      if (filtered.length === 0) {{
        grid.innerHTML = "";
        emptyState.style.display = "block";
        return;
      }}
      emptyState.style.display = "none";
      grid.innerHTML = filtered.map((item) => {{
        const imgBlock = item.image_url
          ? `<img src="${{escapeHtml(item.image_url)}}" alt="${{escapeHtml(item.item_name)}}" loading="lazy" />`
          : `<div class="img-placeholder">楽天公式画像（本番投稿時に自動表示）</div>`;
        const reviewBlock = item.review_average > 0
          ? `★${{Number(item.review_average).toFixed(2)}} (${{Number(item.review_count).toLocaleString("ja-JP")}}件)`
          : "";
        return `
          <article class="card">
            <div class="card-img-box">${{imgBlock}}</div>
            <div class="card-body">
              <span class="badge">${{escapeHtml(item.category_label)}}</span>
              <h2 class="item-title">${{escapeHtml(item.item_name)}}</h2>
              <div class="meta">
                <span class="price">${{formatPrice(item.price)}}</span>
                <span>${{reviewBlock}}</span>
              </div>
              <p class="summary">${{escapeHtml(item.summary)}}</p>
              <a class="cta" href="${{escapeHtml(item.affiliate_url)}}" target="_blank" rel="noopener noreferrer sponsored">楽天市場で見る（PR）</a>
            </div>
          </article>
        `;
      }}).join("");
    }}

    tabs.forEach((btn) => {{
      btn.addEventListener("click", () => {{
        tabs.forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        currentCategory = btn.dataset.category;
        render();
      }});
    }});

    searchInput.addEventListener("input", (e) => {{
      currentQuery = e.target.value;
      render();
    }});

    render();
  </script>
</body>
</html>
"""
    SITE_HTML_PATH.write_text(html_doc, encoding="utf-8")
    return {
        "html_path": str(SITE_HTML_PATH),
        "items_json_path": str(SITE_ITEMS_JSON_PATH),
        "item_count": len(items),
        "is_sample": is_sample,
        "has_icon": has_icon,
    }


def git_publish_docs(commit_message: str = "リンク集ページを自動更新") -> dict[str, Any]:
    """docs/ 配下の変更をGitHub Pagesへ自動コミット＆プッシュする。"""
    git_dir = PROJECT_ROOT / ".git"
    if not git_dir.exists():
        return {
            "pushed": False,
            "reason": "Gitリポジトリが未初期化のためローカル生成のみ完了（GitHub連携後に自動push可能）",
        }

    def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            args,
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

    add_res = _run(["git", "add", "docs"])
    if add_res.returncode != 0:
        return {"pushed": False, "reason": f"git add 失敗: {add_res.stderr.strip()}"}

    status_res = _run(["git", "diff", "--cached", "--name-only"])
    if not status_res.stdout.strip():
        return {"pushed": False, "reason": "docs/ に変更がないためスキップしました"}

    commit_res = _run(["git", "commit", "-m", commit_message])
    if commit_res.returncode != 0:
        return {"pushed": False, "reason": f"git commit 失敗: {commit_res.stderr.strip()}"}

    push_res = _run(["git", "push"])
    if push_res.returncode != 0:
        return {"pushed": False, "reason": f"git push 失敗: {push_res.stderr.strip()}"}

    return {"pushed": True, "message": "GitHub Pages（docs/）へ自動反映しました"}
