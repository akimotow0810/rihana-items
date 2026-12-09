# Threads × 楽天アフィリエイト自動投稿 ＋ 愛用品リンク集自動更新スキーム

3児ママ（6歳・3歳・0歳）アカウント `@rihana_3kids_life` 向けの自動実行プロジェクトです。
Python標準ライブラリのみで動作し、Threadsへの自動投稿と同時に、GitHub Pagesで公開する専用リンク集ページ（`docs/index.html`）にも商品カードを自動追加します。

## フォルダ構成

- `.env.example` : APIキー設定の雛形（コピーして `.env` を作成）
- `config/topics.json` : 検索キーワード（3,000円以下の育児グッズ・収納・掃除道具）、レビュー条件、朝の共感テーマ一覧
- `assets/profile_icon.jpg` : 生成済みのプロフィール水彩イラスト
- `docs/index.html` : GitHub Pagesで公開するスマホ最適化リンク集ページ（投稿時に自動更新）
- `src/cli.py` : 商品取得・投稿・リンク集生成・トークン管理の統合CLI
- `src/rakuten_client.py` : 楽天市場商品検索API（新OpenAPI基盤）クライアント
- `src/threads_client.py` : Threads公式API（投稿・長期トークン交換・自動更新）クライアント
- `src/link_page_builder.py` : `docs/index.html` 自動生成と `git push` 反映処理
- `src/env_utils.py` : `.env` と履歴JSONの読み書き

## セットアップ手順

### 1. `.env` ファイルを作成

`.env.example` を同じフォルダ内に `.env` としてコピーし、楽天APIとThreads APIのキーを入力します。

### 2. GitHub Pages（愛用品リンク集）の初回公開

1. GitHubで公開リポジトリ（例：`rihana-items`）を作成します（`.gitignore` により `.env` やAPIキーは絶対にpushされません）。
2. このフォルダでリモートリポジトリを設定し、`docs/` を含めて初回pushします。
3. GitHubリポジトリの「Settings → Pages → Build and deployment」で、Sourceを「Deploy from a branch」、Branchを `main`、フォルダを `/docs` に設定して保存します。
4. 発行されたURL（例：`https://<GitHubユーザー名>.github.io/rihana-items/`）を以下2か所に登録します。
   - Threadsプロフィールの「リンク」欄
   - 楽天アフィリエイトの「登録サイト」一覧（規約対応のため）

以降はThreadsへ商品投稿が実行されるたびに、`docs/index.html` が自動再生成・自動pushされ、数分でリンク集ページに最新商品が反映されます。

### 3. Threadsトークンの長期化と接続確認

```powershell
python src/cli.py init-token
python src/cli.py doctor
```

`"ready": true` と表示されれば準備完了です。

## 主なコマンド

- 商品候補の取得（テスト）：`python src/cli.py fetch-item --dry-run`
- 商品候補の取得（本番）：`python src/cli.py fetch-item`
- 朝の共感テーマ取得：`python src/cli.py pick-morning-topic`
- リンク集プレビュー生成（サンプル）：`python src/cli.py build-site --sample`
- リンク集の再生成＆GitHub公開：`python src/cli.py build-site --push`
- 投稿テスト（直前の商品情報を自動引き継ぎ）：`python src/cli.py post --post-type affiliate --from-fetched --text-file draft.txt --dry-run`

## 規約・安全運用のガード機能

- アフィリエイト投稿の1行目（冒頭）に「PR」「広告」「AD」がない場合は自動で投稿をブロックします。
- 投稿本文が500文字を超える場合は自動でブロックします。
- 投稿済みの `item_code` を `data/posted_history.json` に記録し、同一商品の重複投稿を防ぎます。
- 楽天の商品画像はトリミング・文字乗せを行わず、無加工のまま `object-fit: contain` で表示します。
