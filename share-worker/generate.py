#!/usr/bin/env python3
# Ad-Hub リンク共有：共有先URLのOGPを取得し、専用ページ s/<slug>.html を生成する。
# 標準ライブラリのみ使用（urllib + re）。GitHub Actions の share-page ワークフローから
# `python3 share-worker/generate.py` として実行される。
# 環境変数: TARGET_URL（必須）, TARGET_SLUG（任意）
import html
import json
import os
import re
import sys
import urllib.request
import urllib.error
from urllib.parse import urlparse, urljoin

SITE_BASE = "https://share.ad-hub.f5.si"
OUT_DIR = "s"
DEFAULT_IMAGE = "https://ad-hub.f5.si/ad-hub.png"
GENERATED_MARKER = "<!-- share-ad generated share page -->"
RESERVED_SLUGS = {"index", "404", "readme", "cname"}


def fail(msg):
    print("::error::" + msg)
    sys.exit(1)


def validate_url(u):
    try:
        p = urlparse(u)
    except Exception:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc)


def fetch_page(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; AdHubShareBot/1.0)",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(req, timeout=20) as res:
        final_url = res.geturl()
        ctype = res.headers.get_content_charset()
        data = res.read(512000)
    if ctype:
        try:
            return data.decode(ctype, errors="replace"), final_url
        except LookupError:
            pass
    m = re.search(rb'<meta[^>]+charset=["\']?\s*([a-zA-Z0-9_\-]+)', data[:4096])
    if m:
        try:
            return data.decode(m.group(1).decode("ascii", "ignore"), errors="replace"), final_url
        except LookupError:
            pass
    return data.decode("utf-8", errors="replace"), final_url


def parse_attrs(tag):
    attrs = {}
    for m in re.finditer(r'([\w:\-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'>]+))', tag):
        val = m.group(2)
        if val is None:
            val = m.group(3)
        if val is None:
            val = m.group(4)
        attrs[m.group(1).lower()] = val if val is not None else ""
    return attrs


def extract_meta(text):
    meta = {}
    for m in re.finditer(r"<meta\b[^>]*>", text, re.I):
        attrs = parse_attrs(m.group(0))
        key = attrs.get("property") or attrs.get("name")
        if key and "content" in attrs:
            k = key.strip().lower()
            if k not in meta:
                meta[k] = html.unescape(attrs["content"]).strip()
    t = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    title_tag = ""
    if t:
        title_tag = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", t.group(1)))).strip()
    return meta, title_tag


def make_slug(url):
    p = urlparse(url)
    path = re.sub(r"\.(html?|php|aspx?|jsp)$", "", p.path or "", flags=re.I)
    base = (p.hostname or "") + path
    s = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")
    if len(s) > 50:
        s = s[:50].rstrip("-")
    return s or "page"


def sanitize_slug(s):
    s = re.sub(r"[^a-z0-9\-]+", "-", (s or "").lower())
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s[:60].rstrip("-")


def unique_slug(slug, dest_url):
    candidate = slug
    n = 2
    while True:
        if candidate in RESERVED_SLUGS:
            candidate = "%s-%d" % (slug, n)
            n += 1
            continue
        path = os.path.join(OUT_DIR, candidate + ".html")
        if not os.path.exists(path):
            return candidate
        try:
            with open(path, encoding="utf-8") as f:
                content = f.read()
        except OSError:
            content = ""
        # 既存ファイルを上書きしてよいのは、この仕組みで生成済みの共有ページだけ。
        # 行き先URLが変わっていても同じslugのまま更新する。
        # 予約slugと、s/ 配下の手作りページは決して上書きしない。
        if GENERATED_MARKER in content:
            return candidate
        candidate = "%s-%d" % (slug, n)
        n += 1


TEMPLATE = """<!DOCTYPE html>
<!-- share-ad generated share page -->
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="description" content="__DESC__">
<link rel="icon" type="image/png" sizes="180x180" href="data:image/png;base64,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">
<link rel="apple-touch-icon" sizes="180x180" href="data:image/png;base64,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">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<meta property="og:title" content="__TITLE__">
<meta property="og:description" content="__DESC__">
<meta property="og:type" content="website">
<meta property="og:image" content="__IMAGE__">
<meta property="og:url" content="__SELF_URL__">
<meta property="og:site_name" content="__SITE_NAME__">
<meta property="og:locale" content="ja_JP">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="__TITLE__">
<meta name="twitter:description" content="__DESC__">
<meta name="twitter:image" content="__IMAGE__">
<link rel="canonical" href="__SELF_URL__">
<meta name="robots" content="index,follow">
<style>
*{box-sizing:border-box}
body{margin:0;font-family:"Hiragino Sans","Hiragino Kaku Gothic ProN",sans-serif;background:linear-gradient(160deg,#eff6ff,#fdf2f8);color:#222;min-height:100vh}
.bar{background:#fff;border-bottom:2px solid #dbeafe;position:sticky;top:0;z-index:50}
.bar-in{max-width:720px;margin:0 auto;display:flex;align-items:center;gap:10px;padding:10px 16px}
.brand{font-weight:bold;font-size:17px;color:#111;text-decoration:none;margin-right:auto}
.bar a.back{color:#2563eb;text-decoration:none;font-size:14px;font-weight:bold;padding:8px 10px}
.wrap{max-width:720px;margin:0 auto;padding:24px 16px 48px}
.panel{background:#fff;border-radius:18px;padding:20px;box-shadow:0 4px 14px rgba(0,0,0,.06);margin-bottom:18px;text-align:center}
.dest-img{width:100%;max-width:480px;border-radius:14px;border:1px solid #e5e7eb;margin:6px auto 16px;display:block}
h1{font-size:21px;margin:4px 0 10px;line-height:1.5}
.desc{color:#555;font-size:14px;line-height:1.7;margin:0 0 8px;text-align:left}
.dest-url{font-size:13px;color:#2563eb;word-break:break-all;margin:10px 0 4px}
.warn{background:#fff7ed;border:1px solid #fed7aa;color:#9a3412;border-radius:12px;padding:12px 14px;font-size:13px;line-height:1.6;text-align:left;margin:16px 0}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;background:#2563eb;color:#fff;font-weight:bold;font-size:16px;border:none;border-radius:12px;padding:14px 22px;cursor:pointer;width:100%;margin-top:14px;min-height:52px;text-decoration:none}
.btn:active{opacity:.85}
.btn.sub{background:#fff;color:#2563eb;border:2px solid #2563eb}
.count{font-size:14px;color:#555;margin-top:14px}
.note{font-size:12px;color:#888;line-height:1.6;margin-top:16px}
</style>
</head>
<body>
<header class="bar"><div class="bar-in">
<a class="brand" href="/">Ad-Hub リンク共有</a>
<a class="back" href="https://ad-hub.f5.si/tools/">便利ツール</a>
</div></header>

<main class="wrap">
<section class="panel">
<img class="dest-img" src="__IMAGE__" alt="__TITLE__">
<h1>__TITLE__</h1>
__DESC_BLOCK__
<p class="dest-url">__DEST_URL__</p>
<p class="warn">このページは Ad-Hub の共有ページです。「開く」を押すと、上の外部サイトへ移動します。心当たりのないリンクの場合は、開かずにこのページを閉じてください。</p>
<a class="btn" id="openBtn" href="__DEST_URL__" rel="noopener">今すぐ開く</a>
<p class="count" id="countText"></p>
<button class="btn sub" id="cancelBtn">キャンセル（自動で移動しない）</button>
<p class="note"><a href="/" style="color:#2563eb;text-decoration:none">リンク共有トップへ戻る</a></p>
</section>
</main>

<script>
(function(){
"use strict";
var DEST=__DEST_JSON__;
function isSafe(u){
  try{
    var url=new URL(u);
    return url.protocol==="http:"||url.protocol==="https:";
  }catch(e){return false;}
}
var countText=document.getElementById("countText");
if(!isSafe(DEST)){
  countText.textContent="リンク先の形式に対応していないため、自動移動は行いません。";
  document.getElementById("cancelBtn").style.display="none";
  return;
}
var remain=3, timer=null;
function tick(){
  countText.textContent=remain+" 秒後に自動で移動します";
  if(remain<=0){ location.href=DEST; return; }
  remain--;
  timer=setTimeout(tick,1000);
}
tick();
document.getElementById("cancelBtn").addEventListener("click",function(){
  if(timer){clearTimeout(timer);timer=null;}
  countText.textContent="自動移動を止めました。「今すぐ開く」ボタンから移動できます。";
});
})();
</script>
</body>
</html>
"""


def esc(s):
    return html.escape(s, quote=True)


def main():
    target = (os.environ.get("TARGET_URL") or "").strip()
    slug_in = (os.environ.get("TARGET_SLUG") or "").strip()
    if not target:
        fail("URLが指定されていません")
    if not validate_url(target):
        fail("URLは http:// または https:// で始まる必要があります: " + target)
    try:
        text, final_url = fetch_page(target)
    except Exception as e:
        fail("共有先ページを取得できませんでした: %s" % e)
    meta, title_tag = extract_meta(text)
    title = meta.get("og:title") or title_tag
    if not title:
        fail("共有先ページからタイトルを取得できませんでした")
    desc = meta.get("og:description") or meta.get("description") or ""
    image = meta.get("og:image") or meta.get("twitter:image") or ""
    if image:
        image = urljoin(final_url, image)
        if not validate_url(image):
            image = ""
    if not image:
        image = DEFAULT_IMAGE
    site_name = meta.get("og:site_name") or (urlparse(target).hostname or "")
    slug = sanitize_slug(slug_in) if slug_in else ""
    if not slug:
        slug = make_slug(target)
    slug = unique_slug(slug, target)
    self_url = "%s/s/%s.html" % (SITE_BASE, slug)
    desc_block = '<p class="desc">%s</p>' % esc(desc) if desc else ""
    page = TEMPLATE
    page = page.replace("__TITLE__", esc(title))
    page = page.replace("__DESC__", esc(desc))
    page = page.replace("__IMAGE__", esc(image))
    page = page.replace("__SITE_NAME__", esc(site_name))
    page = page.replace("__SELF_URL__", esc(self_url))
    page = page.replace("__DEST_URL__", esc(target))
    page = page.replace("__DESC_BLOCK__", desc_block)
    page = page.replace("__DEST_JSON__", json.dumps(target))
    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, slug + ".html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    print("作成しました: %s （行き先: %s）" % (out_path, target))
    print("共有URL: " + self_url)
    env_file = os.environ.get("GITHUB_ENV")
    if env_file:
        with open(env_file, "a", encoding="utf-8") as f:
            f.write("PAGE_PATH=%s\n" % out_path)
            f.write("PAGE_SLUG=%s\n" % slug)
            f.write("PAGE_URL=%s\n" % self_url)


if __name__ == "__main__":
    main()