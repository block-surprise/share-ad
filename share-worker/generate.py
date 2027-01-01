#!/usr/bin/env python3
# Ad-Hub リンク共有：共有先URLのOGPを取得し、専用ページ s/<slug>.html を生成する。
# 標準ライブラリのみ使用（urllib + re）。GitHub Actions の share-page ワークフローから
# `python3 share-worker/generate.py` として実行される。
# 環境変数: TARGET_URL（必須）, TARGET_SLUG（任意）
import base64
import html
import json
import os
import re
import sys
import urllib.request
import urllib.error
import urllib.parse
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


def oembed_meta(url):
    # YouTube等、通常取得でタイトルが取れないサイト向けのフォールバック
    host = (urlparse(url).hostname or "").lower()
    endpoints = []
    if "youtube.com" in host or "youtu.be" in host:
        endpoints.append("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(url, safe=""))
    endpoints.append("https://noembed.com/embed?url=" + urllib.parse.quote(url, safe=""))
    for ep in endpoints:
        try:
            req = urllib.request.Request(ep, headers={"User-Agent": "Mozilla/5.0 (compatible; AdHubShareBot/1.0)"})
            with urllib.request.urlopen(req, timeout=15) as res:
                d = json.loads(res.read().decode("utf-8", "replace"))
            if d.get("title"):
                return {"og:title": d["title"], "og:image": d.get("thumbnail_url", ""),
                        "og:site_name": d.get("provider_name", "")}
        except Exception:
            continue
    return {}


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
<link rel="icon" type="image/jpeg" href="/favicon.jpg">
<link rel="apple-touch-icon" href="/favicon.jpg">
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


QUIZ_MARKER = "<!-- share-ad generated quiz page -->"
QUIZ_OUT_DIR = os.path.join("quiz", "q")

QUIZ_TEMPLATE = """<!DOCTYPE html>
<!-- share-ad generated quiz page -->
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__｜クイズ＆診断</title>
<meta name="description" content="__DESC__">
<link rel="icon" type="image/jpeg" href="/favicon.jpg">
<link rel="apple-touch-icon" href="/favicon.jpg">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<meta property="og:title" content="__TITLE__">
<meta property="og:description" content="__DESC__">
<meta property="og:type" content="website">
<meta property="og:image" content="__IMAGE__">
<meta property="og:url" content="__SELF_URL__">
<meta property="og:site_name" content="Ad-Hub クイズ＆診断">
<meta property="og:locale" content="ja_JP">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="__TITLE__">
<meta name="twitter:description" content="__DESC__">
<meta name="twitter:image" content="__IMAGE__">
<link rel="canonical" href="__SELF_URL__">
<meta name="robots" content="noindex,follow">
<style>
*{box-sizing:border-box}
body{margin:0;font-family:"Hiragino Sans","Hiragino Kaku Gothic ProN",sans-serif;background:linear-gradient(160deg,#eef6ff,#fdf2f8);color:#222;min-height:100vh}
.bar{background:#fff;border-bottom:2px solid #dbeafe;position:sticky;top:0;z-index:50}
.bar-in{max-width:720px;margin:0 auto;display:flex;align-items:center;gap:10px;padding:12px 16px}
.brand{font-weight:bold;font-size:17px;color:#111;text-decoration:none;margin-right:auto}
.bar a.back{color:#2563eb;text-decoration:none;font-size:15px;font-weight:bold;padding:8px 10px}
.wrap{max-width:720px;margin:0 auto;padding:26px 16px 52px}
.panel{background:#fff;border-radius:18px;padding:24px;box-shadow:0 4px 14px rgba(0,0,0,.07);margin-bottom:18px;text-align:center}
h1{font-size:29px;line-height:1.45;margin:6px 0 12px}
.lead{color:#444;font-size:16px;line-height:1.8;margin:0 0 20px;white-space:pre-wrap}
.cover,.qimg{max-width:100%;max-height:340px;border-radius:14px;margin:0 auto 18px;display:block;border:1px solid #e5e7eb}
.progress{color:#777;font-size:14px;font-weight:bold;margin:0 0 10px}
.qtext{font-size:22px;font-weight:bold;line-height:1.6;margin:0 0 20px;white-space:pre-wrap}
.name-input{width:100%;font-size:17px;padding:14px;border:2px solid #dbeafe;border-radius:12px;background:#f8fbff;font-family:inherit;margin-top:6px}
.btn{display:inline-flex;align-items:center;justify-content:center;background:#2563eb;color:#fff;font-weight:bold;font-size:17px;border:none;border-radius:12px;padding:15px 22px;cursor:pointer;font-family:inherit;text-decoration:none;min-height:56px}
.btn:active{opacity:.85}
.btn.sub{background:#fff;color:#2563eb;border:2px solid #2563eb}
.btn.wide{width:100%;margin-top:16px}
.choices{display:grid;gap:12px}
.choice{width:100%;text-align:left;background:#f8fbff;color:#222;border:2px solid #dbeafe;border-radius:14px;padding:17px;font-size:18px;font-weight:bold;cursor:pointer;font-family:inherit;min-height:62px;line-height:1.55}
.choice.correct{background:#dcfce7;border-color:#22c55e}
.choice.wrong{background:#fee2e2;border-color:#ef4444}
.choice.picked{background:#eff6ff;border-color:#2563eb}
.choice:disabled{cursor:default;opacity:1}
.feedback{display:none;border-radius:14px;padding:17px;margin-top:16px;font-size:16px;line-height:1.75;text-align:left;white-space:pre-wrap}
.feedback.ok{background:#f0fdf4;border:2px solid #bbf7d0;color:#166534}
.feedback.ng{background:#fef2f2;border:2px solid #fecaca;color:#991b1b}
.feedback.info{background:#eff6ff;border:2px solid #bfdbfe;color:#1e40af}
.big-score{font-size:46px;font-weight:bold;color:#2563eb;margin:12px 0;line-height:1.2}
.result-name{font-size:30px;font-weight:bold;color:#1d4ed8;margin:12px 0;line-height:1.45}
.envelope{font-size:78px;line-height:1.2;margin:16px 0;cursor:pointer;background:none;border:none;font-family:inherit}
.card-msg{display:none;font-size:20px;line-height:1.9;white-space:pre-wrap;background:#fdf2f8;border:2px solid #fbcfe8;border-radius:16px;padding:24px;margin-top:16px;text-align:left}
.action-row{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:18px}
.foot{text-align:center;color:#999;font-size:13px;line-height:1.8}
.foot a{color:#2563eb;text-decoration:none}
@media(max-width:560px){.wrap{padding:20px 13px 44px}.panel{padding:19px}.action-row{grid-template-columns:1fr}}
</style>
</head>
<body>
<header class="bar"><div class="bar-in">
<a class="brand" href="/">Ad-Hub リンク共有</a>
<a class="back" href="/quiz/">クイズ＆診断メーカー</a>
</div></header>
<main class="wrap">
<section class="panel" id="stage" aria-live="polite"></section>
<p class="foot"><a href="/quiz/">自分もクイズ＆診断を作る</a> ｜ <a href="/">リンク共有の作成画面</a> ｜ <a href="/links.html">リンク集</a></p>
</main>
<script type="application/json" id="quiz-data">__DATA_JSON__</script>
<script src="/quiz/play.js"></script>
</body>
</html>
"""


def quiz_unique_slug(slug):
    candidate = slug
    n = 2
    while True:
        path = os.path.join(QUIZ_OUT_DIR, candidate + ".html")
        if not os.path.exists(path):
            return candidate
        try:
            with open(path, encoding="utf-8") as f:
                content = f.read()
        except OSError:
            content = ""
        if QUIZ_MARKER in content:
            return candidate
        candidate = "%s-%d" % (slug, n)
        n += 1


def generate_quiz(payload, slug_in):
    code = payload[len("quiz:"):]
    code += "=" * (-len(code) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(code.encode("ascii")).decode("utf-8"))
    except Exception:
        fail("クイズデータを読み取れませんでした")
    if not isinstance(data, dict) or data.get("mode") not in ("quiz", "diag", "compat", "poll", "card"):
        fail("クイズデータの形式が正しくありません")
    title = str(data.get("title") or "").strip()[:120]
    if not title:
        fail("タイトルがありません")
    desc = str(data.get("desc") or "").strip()[:300]
    cover = str(data.get("cover") or "").strip()
    image = cover if validate_url(cover) else DEFAULT_IMAGE
    slug = sanitize_slug(slug_in) or sanitize_slug(str(data.get("slug") or "")) or "quiz"
    slug = quiz_unique_slug(slug)
    data["slug"] = slug
    self_url = "%s/quiz/q/%s.html" % (SITE_BASE, slug)
    data_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = QUIZ_TEMPLATE
    page = page.replace("__TITLE__", esc(title))
    page = page.replace("__DESC__", esc(desc))
    page = page.replace("__IMAGE__", esc(image))
    page = page.replace("__SELF_URL__", esc(self_url))
    page = page.replace("__DATA_JSON__", data_json)
    os.makedirs(QUIZ_OUT_DIR, exist_ok=True)
    out_path = os.path.join(QUIZ_OUT_DIR, slug + ".html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    print("作成しました: %s" % out_path)
    print("共有URL: " + self_url)
    env_file = os.environ.get("GITHUB_ENV")
    if env_file:
        with open(env_file, "a", encoding="utf-8") as f:
            f.write("PAGE_PATH=%s\n" % out_path)
            f.write("PAGE_SLUG=%s\n" % slug)
            f.write("PAGE_URL=%s\n" % self_url)


def esc(s):
    return html.escape(s, quote=True)


def main():
    target = (os.environ.get("TARGET_URL") or "").strip()
    slug_in = (os.environ.get("TARGET_SLUG") or "").strip()
    if not target:
        fail("URLが指定されていません")
    if target.startswith("quiz:"):
        generate_quiz(target, slug_in)
        return
    if not validate_url(target):
        fail("URLは http:// または https:// で始まる必要があります: " + target)
    try:
        text, final_url = fetch_page(target)
        meta, title_tag = extract_meta(text)
    except Exception:
        final_url, meta, title_tag = target, {}, ""
    title = meta.get("og:title") or title_tag
    if not title or title.strip().lower() in ("youtube", "- youtube"):
        om = oembed_meta(target)
        if om.get("og:title"):
            meta = {**om, **{k: v for k, v in meta.items() if v and k != "og:title"}}
            title = om["og:title"]
    if not title:
        title = urlparse(target).hostname or target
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