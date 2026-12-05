"""noteのRSSから記事を取り、静的サイト（site/public/）を作る。

使い方:
    python site/build.py            # RSSを取りに行く（失敗したら前回の保存分を使う）
    python site/build.py --offline  # ネットに出ず、前回保存したRSSだけで作る

標準ライブラリのみ（Python 3.11以上）。
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
import tomllib
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "site.toml"
CACHE = ROOT / "data" / "feed.xml"
STATIC = ROOT / "static"
PAGES = ROOT / "pages"
OUT = ROOT / "public"
JST = timezone(timedelta(hours=9))
NS = {"media": "http://search.yahoo.com/mrss/", "note": "https://note.com"}


@dataclass
class Article:
    title: str
    url: str
    published: str  # ISO 8601（JST）
    thumbnail: str
    excerpt: str
    themes: list[str]

    @property
    def date_label(self) -> str:
        d = datetime.fromisoformat(self.published)
        return f"{d.year}.{d.month:02d}.{d.day:02d}"


# ---------- RSS ----------

def fetch_feed(note_id: str, offline: bool) -> bytes:
    url = f"https://note.com/{note_id}/rss"
    if not offline:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kosen-site-builder/1.0"})
            with urllib.request.urlopen(req, timeout=20) as res:
                body = res.read()
            ET.fromstring(body)  # 壊れたXMLでキャッシュを上書きしない
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_bytes(body)
            print(f"RSSを取得しました: {url}")
            return body
        except Exception as e:  # noqa: BLE001 - 取得失敗時はキャッシュへ
            print(f"RSSの取得に失敗（{e}）。前回保存した分を使います。", file=sys.stderr)
    if not CACHE.exists():
        sys.exit("RSSが取れず、保存済みのデータもありません。ネット接続を確認してください。")
    return CACHE.read_bytes()


def make_excerpt(desc_html: str, limit: int = 90) -> str:
    text = re.sub(r"<a [^>]*>続きをみる</a>", "", desc_html)
    text = re.sub(r"<br\s*/?>", " ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def parse_feed(xml_bytes: bytes, themes: list[dict]) -> list[Article]:
    root = ET.fromstring(xml_bytes)
    articles = []
    for item in root.iterfind("./channel/item"):
        title = (item.findtext("title") or "").strip()
        pub = parsedate_to_datetime(item.findtext("pubDate")).astimezone(JST)
        articles.append(Article(
            title=title,
            url=(item.findtext("link") or "").strip(),
            published=pub.isoformat(),
            thumbnail=(item.findtext("media:thumbnail", namespaces=NS) or "").strip(),
            excerpt=make_excerpt(item.findtext("description") or ""),
            themes=[t["slug"] for t in themes if any(k in title for k in t["keywords"])],
        ))
    articles.sort(key=lambda a: a.published, reverse=True)
    return articles


# ---------- HTML ----------

def e(s: str) -> str:
    return html.escape(s, quote=True)


def page(*, title: str, description: str, prefix: str, path: str, site: dict, body: str) -> str:
    """prefix: そのページから site のルートへの相対パス（例 "" / "../../"）。"""
    full_title = title if title == site["title"] else f"{title}｜{site['title']}"
    note_url = f"https://note.com/{site['note_id']}"
    canonical = ""
    if site.get("base_url"):
        url = site["base_url"] + path
        canonical = f'<link rel="canonical" href="{e(url)}">\n<meta property="og:url" content="{e(url)}">\n'
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(full_title)}</title>
<meta name="description" content="{e(description)}">
<meta property="og:title" content="{e(full_title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:type" content="website">
{canonical}<link rel="stylesheet" href="{prefix}assets/style.css">
</head>
<body>
<header class="site-head">
  <div class="wrap site-head__inner">
    <a class="logo" href="{prefix}index.html">{e(site['title'])}</a>
    <a class="note-link" href="{e(note_url)}" target="_blank" rel="noopener">noteで読む →</a>
  </div>
</header>
<main>
{body}
</main>
<footer class="site-foot">
  <div class="wrap">
    <p>記事本文はすべて <a href="{e(note_url)}" target="_blank" rel="noopener">note「{e(site['title'])}」</a> に掲載しています。このサイトは記事への入り口です。</p>
    <p class="small">新着記事はnoteのRSSから自動で取得しています。</p>
  </div>
</footer>
</body>
</html>
"""


def article_card(a: Article, themes_by_slug: dict) -> str:
    tags = "".join(
        f'<span class="tag">{e(themes_by_slug[s]["name"])}</span>' for s in a.themes
    )
    thumb = (
        f'<img src="{e(a.thumbnail)}" alt="" loading="lazy" width="400" height="209">'
        if a.thumbnail else '<div class="thumb-empty"></div>'
    )
    return f"""<li class="card">
  <a href="{e(a.url)}" target="_blank" rel="noopener">
    <div class="card__thumb">{thumb}</div>
    <div class="card__body">
      <p class="card__meta"><time datetime="{e(a.published)}">{a.date_label}</time>{tags}</p>
      <h3 class="card__title">{e(a.title)}</h3>
      <p class="card__excerpt">{e(a.excerpt)}</p>
    </div>
  </a>
</li>"""


def card_list(articles: list[Article], themes_by_slug: dict) -> str:
    if not articles:
        return '<p class="empty">まだ記事がありません。</p>'
    return '<ul class="cards">\n' + "\n".join(article_card(a, themes_by_slug) for a in articles) + "\n</ul>"


def build_index(site: dict, themes: list[dict], pages: list[dict], articles: list[Article]) -> str:
    by_slug = {t["slug"]: t for t in themes}
    features = "\n".join(
        f"""<a class="feature grid-paper" href="{e(p['slug'])}/index.html">
  <span class="feature__head"><span>実験レポート 特集　{e(p['banner_kicker'])}</span><span>{e(site['title'])}</span></span>
  <span class="feature__title">{e(p['banner_title'])}</span>
  <span class="feature__sub"><mark>{e(p['banner_sub'])}</mark></span>
  <span class="feature__points">{"".join(f'<span>{e(x)}</span>' for x in p.get('banner_points', []))}</span>
  <span class="feature__go">検証結果を読む →</span>
  <span class="stamp feature__stamp" aria-hidden="true">{e(p['stamp'])}<small>REPORT</small></span>
</a>""" for p in pages if p.get("feature")
    )
    theme_cards = "\n".join(
        f"""<li class="theme">
  <a href="themes/{e(t['slug'])}/index.html">
    <p class="theme__no">REPORT No.{e(t['report_no'])}</p>
    <h3 class="theme__name">{e(t['name'])}</h3>
    <p class="theme__lead">{e(t['lead'])}</p>
    <p class="theme__count">{sum(t['slug'] in a.themes for a in articles)}本の記事 →</p>
    <span class="stamp stamp--sm" aria-hidden="true">{e(t['stamp'])}</span>
  </a>
</li>""" for t in themes
    )
    body = f"""<section class="hero grid-paper">
  <div class="wrap">
    <p class="report-head"><span>実験レポート 総まとめ</span><span>{e(site['title'])}</span></p>
    <h1 class="hero__title"><span class="nb">高専の</span><br><span class="nb">リアルを記録</span></h1>
    <p class="hero__sub"><mark>{e(site['tagline'])}</mark></p>
    <span class="stamp" aria-hidden="true">本音<small>REPORT</small></span>
  </div>
</section>

<section class="section">
  <div class="wrap">
{features}
    <h2 class="section__title"><span>テーマから読む</span></h2>
    <ul class="themes">
{theme_cards}
    </ul>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <h2 class="section__title"><span>新着記事</span></h2>
    {card_list(articles[:6], by_slug)}
  </div>
</section>"""
    return page(title=site["title"], description=site["tagline"], prefix="", path="", site=site, body=body)


def build_theme(site: dict, theme: dict, themes: list[dict], articles: list[Article]) -> str:
    by_slug = {t["slug"]: t for t in themes}
    hits = [a for a in articles if theme["slug"] in a.themes]
    body = f"""<nav class="wrap crumbs"><a href="../../index.html">トップ</a> / {e(theme['name'])}</nav>
<section class="hero hero--theme grid-paper">
  <div class="wrap">
    <p class="report-head"><span>実験レポート No.{e(theme['report_no'])}　テーマ</span><span>{e(site['title'])}</span></p>
    <h1 class="hero__title">{e(theme['name'])}</h1>
    <p class="hero__sub"><mark>{e(theme['lead'])}</mark></p>
    <span class="stamp" aria-hidden="true">{e(theme['stamp'])}<small>REPORT</small></span>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <h2 class="section__title"><span>このテーマの記事（{len(hits)}本）</span></h2>
    {card_list(hits, by_slug)}
    <p class="more"><a class="btn" href="https://note.com/{e(site['note_id'])}" target="_blank" rel="noopener">noteで全記事を見る</a></p>
  </div>
</section>"""
    return page(title=theme["name"], description=theme["lead"], prefix="../../", path=f"themes/{theme['slug']}/", site=site, body=body)


def build_static_page(site: dict, pg: dict, themes: list[dict], articles: list[Article]) -> str:
    """pages/<slug>.html の本文を枠に入れる。{{card:キーワード}} は該当する最新記事カードに置き換える。"""
    by_slug = {t["slug"]: t for t in themes}
    fragment = (PAGES / f"{pg['slug']}.html").read_text(encoding="utf-8")
    fragment = re.sub(r"<!--.*?-->", "", fragment, flags=re.S)

    def card(m: re.Match) -> str:
        kw = m.group(1).strip()
        hit = next((a for a in articles if kw in a.title), None)
        if hit is None:
            print(f"  注意: 「{kw}」を含む記事が見つからず、カードを省きました（{pg['slug']}）", file=sys.stderr)
            return ""
        return '<ul class="cards cards--one">' + article_card(hit, by_slug) + "</ul>"

    fragment = re.sub(r"\{\{card:([^}]+)\}\}", card, fragment)
    h1 = "<br>".join(f'<span class="nb">{e(line)}</span>' for line in pg["h1"])
    body = f"""<nav class="wrap crumbs"><a href="../index.html">トップ</a> / {e(pg['crumb'])}</nav>
<section class="hero hero--theme grid-paper">
  <div class="wrap">
    <p class="report-head"><span>実験レポート {e(pg['report'])}</span><span>{e(site['title'])}</span></p>
    <h1 class="hero__title">{h1}</h1>
    <p class="hero__sub"><mark>{e(pg['lead'])}</mark></p>
    <span class="stamp" aria-hidden="true">{e(pg['stamp'])}<small>REPORT</small></span>
  </div>
</section>
{fragment}"""
    return page(title=pg["title"], description=pg["description"], prefix="../", path=f"{pg['slug']}/", site=site, body=body)


def write_sitemap(site: dict, themes: list[dict], pages: list[dict], articles: list[Article]) -> None:
    """sitemap.xml と robots.txt。base_url が空なら作らない。"""
    base = site.get("base_url", "")
    if not base:
        return
    latest = articles[0].published[:10] if articles else datetime.now(JST).date().isoformat()
    paths = [""] + [f"themes/{t['slug']}/" for t in themes] + [f"{p['slug']}/" for p in pages]
    urls = "\n".join(
        f"  <url><loc>{e(base + p)}</loc><lastmod>{latest}</lastmod></url>" for p in paths
    )
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}\n</urlset>\n", encoding="utf-8")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}sitemap.xml\n", encoding="utf-8")


# ---------- main ----------

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="RSSを取りに行かず保存済みデータで作る")
    args = ap.parse_args()

    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    site, themes, pages = cfg["site"], cfg.get("themes", []), cfg.get("pages", [])
    articles = parse_feed(fetch_feed(site["note_id"], args.offline), themes)

    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(STATIC, OUT)
    (OUT / "index.html").write_text(build_index(site, themes, pages, articles), encoding="utf-8")
    for t in themes:
        d = OUT / "themes" / t["slug"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(build_theme(site, t, themes, articles), encoding="utf-8")
    for pg in pages:
        d = OUT / pg["slug"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(build_static_page(site, pg, themes, articles), encoding="utf-8")
    (OUT / "articles.json").write_text(
        json.dumps([asdict(a) for a in articles], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    write_sitemap(site, themes, pages, articles)

    print(f"記事 {len(articles)} 本 → {OUT}")
    for t in themes:
        print(f"  {t['name']}: {sum(t['slug'] in a.themes for a in articles)} 本")


if __name__ == "__main__":
    main()
