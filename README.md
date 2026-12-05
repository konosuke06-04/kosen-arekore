# 高専のあれこれ（記事まとめサイト）

noteのRSS（https://note.com/serene_impala697/rss）から記事を取り、テーマ別に並べた静的サイトを `site/public/` に作ります。Python 3.11以上・標準ライブラリのみ。

## ローカルで確認する（PowerShell、note-ai-media フォルダで）

```powershell
python site/build.py
python -m http.server 8000 -d site/public
```
ブラウザで http://localhost:8000 を開く。止めるときは Ctrl+C。

- ネットにつながらないとき：`python site/build.py --offline`（前回取得したRSS `site/data/feed.xml` を使う）
- noteに新しい記事を出したら、もう一度 `python site/build.py` を実行するだけで反映されます

## ファイル
| ファイル | 役割 |
|---|---|
| `site.toml` | サイト名・noteのID・テーマ（名前・説明・振り分けキーワード） |
| `build.py` | RSS取得 → テーマ振り分け → HTML生成 |
| `static/assets/style.css` | 見た目（見出し画像と同じ「実験レポート」型） |
| `public/` | 生成物（GitHub Pagesで公開するフォルダ。手で編集しない） |

## テーマの振り分け
記事タイトルに `site.toml` の `keywords` のどれかが入っていれば、そのテーマに入ります。
入れたい記事が漏れたら、キーワードを足してください。

## 公開（GitHub Pages）
- 公開URL: https://konosuke06-04.github.io/kosen-arekore/
- `main` にpushすると、GitHub Actions（`.github/workflows/deploy.yml`）がRSSを取り直して公開します
- 毎日7:00（日本時間）にも自動で作り直すので、noteに記事を出せば翌朝には反映されます
- すぐ反映したいときは、GitHubの Actions タブ → build-and-deploy → **Run workflow**
- 60日間pushがないと毎日の自動実行が止まります。止まったら Actions タブの「Enable workflow」で再開
