/*
 * Ad-Hub リンク共有「専用ページ自動作成」用 Cloudflare Worker
 *
 * 役割: https://share.ad-hub.f5.si/ のフォームから POST された共有先URLを受け取り、
 * GitHub の workflow_dispatch を叩いて、share-ad リポジトリの GitHub Actions
 * （.github/workflows/share-page.yml）を起動する中継サーバー。
 * GitHub トークンはこの Worker の Secret にだけ置き、Webページ側には一切含めない。
 *
 * ===== デプロイ手順 =====
 * 1. GitHub でトークンを発行する（既存トークンを流用する場合は対象リポジトリを追加する）
 *    GitHub の Settings → Developer settings → Personal access tokens → Fine-grained tokens
 *    - Resource owner: block-surprise
 *    - Repository access: Only select repositories → 「share-ad」を選択
 *    - Permissions: Repository permissions の「Actions」を「Read and write」に設定
 *      （「Contents」の「Read and write」も付けると確実）
 *    発行されたトークン（github_pat_...）を控える。トークンはこの手順以外で使わない。
 * 2. Cloudflare ダッシュボード（https://dash.cloudflare.com/）で Worker を作る／更新する
 *    Workers & Pages → 対象の Worker →「Edit code」で
 *    このファイルの内容をすべて貼り替えて Deploy する。
 * 3. トークンを Secret として登録する
 *    Worker の Settings → Variables and Secrets →
 *    「GH_TOKEN」という名前で、Type を「Secret」にして 1 のトークンを登録する。
 *    （平文の変数ではなく Secret にすること。既存 Worker を更新する場合は登録済みでよい）
 * 4. 公開URLをサイト側に設定する
 *    Worker の公開URL（例: https://share.<あなたのサブドメイン>.workers.dev）を
 *    share-ad リポジトリの index.html にある定数 SHARE_WORKER_URL に設定すると、
 *    フォームからの自動作成が有効になる。
 *
 * ===== 受け付けるリクエスト =====
 * POST /  JSON: { "url": "https://example.com/...", "slug": "任意のslug（省略可）" }
 * 成功: 200 { "ok": true, "slug": "想定slug", "shareUrl": "https://share.ad-hub.f5.si/s/<slug>.html" }
 *   ※ slug は URL から生成した「想定」値。同名の生成済みページが既にある場合は
 *     ワークフロー側で上書き更新される（予約slug・手作りページは連番になる）。
 * 失敗: 4xx/5xx { "ok": false, "error": "理由" }
 */

const ALLOWED_ORIGINS = [
  "https://share.ad-hub.f5.si",
  // 移行期間中は旧作成画面（Ad-Hub の tools/link.html）からも受け付ける
  "https://ad-hub.f5.si",
];
const SITE_BASE = "https://share.ad-hub.f5.si";
const GITHUB_OWNER = "block-surprise";
const GITHUB_REPO = "share-ad";
const WORKFLOW_FILE = "share-page.yml";
// 生成先 s/ 配下でも使わない予約 slug（生成側 generate.py でも同じ扱い）
const RESERVED_SLUGS = new Set(["index", "404", "readme", "cname"]);

// ワークフロー側（Python）の make_slug と同じ規則で slug を予測する
function predictSlug(rawUrl) {
  try {
    const u = new URL(rawUrl);
    const path = u.pathname.replace(/\.(html?|php|aspx?|jsp)$/i, "");
    let s = (u.hostname + path)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "");
    if (s.length > 50) s = s.slice(0, 50).replace(/-+$/, "");
    return s || "page";
  } catch (e) {
    return "page";
  }
}

function sanitizeSlug(s) {
  if (typeof s !== "string") return "";
  return s
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, "-")
    .replace(/-{2,}/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60)
    .replace(/-+$/, "");
}

function isSafeUrl(u) {
  try {
    const url = new URL(u);
    return (url.protocol === "http:" || url.protocol === "https:") && !!url.hostname;
  } catch (e) {
    return false;
  }
}

function corsHeaders(origin) {
  const headers = {
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
  if (ALLOWED_ORIGINS.includes(origin)) {
    headers["Access-Control-Allow-Origin"] = origin;
  }
  return headers;
}

function jsonResponse(data, status, origin) {
  return new Response(JSON.stringify(data), {
    status: status,
    headers: Object.assign({ "Content-Type": "application/json; charset=utf-8" }, corsHeaders(origin)),
  });
}

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders(origin) });
    }
    if (request.method !== "POST") {
      return jsonResponse({ ok: false, error: "POSTで送信してください" }, 405, origin);
    }
    // ブラウザからの送信（Originあり）は許可したサイトからのものだけ受け付ける
    if (origin && !ALLOWED_ORIGINS.includes(origin)) {
      return jsonResponse({ ok: false, error: "許可されていない送信元です" }, 403, origin);
    }

    let body;
    try {
      body = await request.json();
    } catch (e) {
      return jsonResponse({ ok: false, error: "JSONの形式が正しくありません" }, 400, origin);
    }

    const targetUrl = typeof body.url === "string" ? body.url.trim() : "";
    if (!targetUrl || !isSafeUrl(targetUrl)) {
      return jsonResponse({ ok: false, error: "http:// または https:// で始まるURLを指定してください" }, 400, origin);
    }
    let slug = sanitizeSlug(body.slug) || predictSlug(targetUrl);
    if (RESERVED_SLUGS.has(slug)) {
      slug = slug + "-2";
    }

    if (!env.GH_TOKEN) {
      return jsonResponse({ ok: false, error: "サーバー設定（GH_TOKEN）が未完了です" }, 500, origin);
    }

    const inputs = { url: targetUrl };
    if (typeof body.slug === "string" && sanitizeSlug(body.slug)) {
      inputs.slug = sanitizeSlug(body.slug);
    }

    let res;
    try {
      res = await fetch(
        "https://api.github.com/repos/" +
          GITHUB_OWNER +
          "/" +
          GITHUB_REPO +
          "/actions/workflows/" +
          WORKFLOW_FILE +
          "/dispatches",
        {
          method: "POST",
          headers: {
            "Authorization": "Bearer " + env.GH_TOKEN,
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "share-ad-worker",
            "X-GitHub-Api-Version": "2022-11-28",
          },
          body: JSON.stringify({ ref: "main", inputs: inputs }),
        }
      );
    } catch (e) {
      return jsonResponse({ ok: false, error: "GitHubへの接続に失敗しました" }, 502, origin);
    }

    // workflow_dispatch は成功時に 204 No Content を返す
    if (res.status !== 204) {
      return jsonResponse(
        { ok: false, error: "GitHub Actionsの起動に失敗しました（HTTP " + res.status + "）" },
        502,
        origin
      );
    }

    return jsonResponse(
      { ok: true, slug: slug, shareUrl: SITE_BASE + "/s/" + slug + ".html" },
      200,
      origin
    );
  },
};
