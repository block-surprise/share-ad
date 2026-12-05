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
 *
 * クイズ＆診断メーカー（/quiz/）:
 * POST { "type":"quiz", "slug":"...", "payload":"quiz:<base64url JSON>" }
 *   → workflow_dispatch（url入力に payload）で quiz/q/<slug>.html を生成
 * POST { "type":"quiz-result", "slug":"...", "result":{name,answers,summary,at} }
 *   → quiz/results/<slug>.json に回答を追記（Contents API。GH_TOKENにContents読み書き必須）
 * POST { "type":"quiz-results", "slug":"...", "key":"作成者キー" }
 *   → 生成ページ内の keyHash と照合して回答一覧を返す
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


const QUIZ_SLUG_RE = /^[a-z0-9][a-z0-9-]{0,59}$/;

function ghHeaders(env) {
  return {
    "Authorization": "Bearer " + env.GH_TOKEN,
    "Accept": "application/vnd.github+json",
    "Content-Type": "application/json",
    "User-Agent": "share-ad-worker",
    "X-GitHub-Api-Version": "2022-11-28",
  };
}

async function dispatchWorkflow(env, inputs) {
  const res = await fetch(
    "https://api.github.com/repos/" + GITHUB_OWNER + "/" + GITHUB_REPO +
      "/actions/workflows/" + WORKFLOW_FILE + "/dispatches",
    { method: "POST", headers: ghHeaders(env), body: JSON.stringify({ ref: "main", inputs: inputs }) }
  );
  return res.status;
}

async function ghGetFile(env, path) {
  const res = await fetch(
    "https://api.github.com/repos/" + GITHUB_OWNER + "/" + GITHUB_REPO + "/contents/" + path,
    { headers: ghHeaders(env) }
  );
  if (res.status === 404) return null;
  if (!res.ok) throw new Error("GitHub取得失敗 HTTP " + res.status);
  const j = await res.json();
  const bin = atob(String(j.content || "").replace(/\n/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return { text: new TextDecoder().decode(bytes), sha: j.sha };
}

async function ghPutFile(env, path, text, message, sha) {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  bytes.forEach((b) => { bin += String.fromCharCode(b); });
  const body = { message: message, content: btoa(bin), branch: "main" };
  if (sha) body.sha = sha;
  const res = await fetch(
    "https://api.github.com/repos/" + GITHUB_OWNER + "/" + GITHUB_REPO + "/contents/" + path,
    { method: "PUT", headers: ghHeaders(env), body: JSON.stringify(body) }
  );
  return res.status;
}

async function sha256Hex(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf)).map((b) => ("0" + b.toString(16)).slice(-2)).join("");
}

async function quizKeyHash(env, slug) {
  const page = await ghGetFile(env, "quiz/q/" + slug + ".html");
  if (!page) return null;
  const m = page.text.match(/"keyHash"\s*:\s*"([0-9a-f]{64})"/);
  return m ? m[1] : null;
}

async function handleQuiz(body, env, origin) {
  const slug = sanitizeSlug(body.slug);
  const payload = typeof body.payload === "string" ? body.payload : "";
  if (!QUIZ_SLUG_RE.test(slug)) return jsonResponse({ ok: false, error: "ページ名が正しくありません" }, 400, origin);
  if (!payload.startsWith("quiz:") || payload.length > 60000 || !/^[A-Za-z0-9:_-]+$/.test(payload)) {
    return jsonResponse({ ok: false, error: "クイズデータが正しくありません" }, 400, origin);
  }
  let status;
  try { status = await dispatchWorkflow(env, { url: payload, slug: slug }); }
  catch (e) { return jsonResponse({ ok: false, error: "GitHubへの接続に失敗しました" }, 502, origin); }
  if (status !== 204) return jsonResponse({ ok: false, error: "GitHub Actionsの起動に失敗しました（HTTP " + status + "）" }, 502, origin);
  return jsonResponse({ ok: true, slug: slug, quizUrl: SITE_BASE + "/quiz/q/" + slug + ".html" }, 200, origin);
}

async function handleQuizResult(body, env, origin) {
  const slug = sanitizeSlug(body.slug);
  const r = body.result;
  if (!QUIZ_SLUG_RE.test(slug) || !r || typeof r !== "object") {
    return jsonResponse({ ok: false, error: "回答データが正しくありません" }, 400, origin);
  }
  const item = {
    name: String(r.name || "").slice(0, 40),
    summary: String(r.summary || "").slice(0, 120),
    at: String(r.at || new Date().toISOString()).slice(0, 40),
    answers: Array.isArray(r.answers) ? r.answers.slice(0, 50).map((a) => ({
      q: String((a && a.q) || "").slice(0, 300),
      choice: String((a && a.choice) || "").slice(0, 200),
      correct: a && typeof a.correct === "boolean" ? a.correct : null,
    })) : [],
  };
  try {
    const keyHash = await quizKeyHash(env, slug);
    if (!keyHash) return jsonResponse({ ok: false, error: "クイズページが見つかりません" }, 404, origin);
    const path = "quiz/results/" + slug + ".json";
    for (let attempt = 0; attempt < 2; attempt++) {
      const existing = await ghGetFile(env, path);
      let data = { keyHash: keyHash, items: [] };
      if (existing) {
        try { data = JSON.parse(existing.text); } catch (e) { data = { keyHash: keyHash, items: [] }; }
        if (!Array.isArray(data.items)) data.items = [];
        data.keyHash = keyHash;
      }
      if (data.items.length >= 500) return jsonResponse({ ok: false, error: "回答の上限に達しています" }, 400, origin);
      data.items.push(item);
      const status = await ghPutFile(env, path, JSON.stringify(data, null, 1),
        "クイズ回答を保存: " + slug, existing ? existing.sha : null);
      if (status === 200 || status === 201) return jsonResponse({ ok: true }, 200, origin);
      if (status !== 409 && status !== 422) {
        return jsonResponse({ ok: false, error: "回答の保存に失敗しました（HTTP " + status + "）" }, 502, origin);
      }
    }
    return jsonResponse({ ok: false, error: "回答の保存に失敗しました" }, 502, origin);
  } catch (e) {
    return jsonResponse({ ok: false, error: "回答の保存に失敗しました" }, 502, origin);
  }
}

async function handleQuizResults(body, env, origin) {
  const slug = sanitizeSlug(body.slug);
  const key = typeof body.key === "string" ? body.key : "";
  if (!QUIZ_SLUG_RE.test(slug) || !key) return jsonResponse({ ok: false, error: "ページ名と作成者キーが必要です" }, 400, origin);
  try {
    const keyHash = await quizKeyHash(env, slug);
    if (!keyHash) return jsonResponse({ ok: false, error: "クイズページが見つかりません（公開まで数分かかることがあります）" }, 404, origin);
    if ((await sha256Hex(key)) !== keyHash) return jsonResponse({ ok: false, error: "作成者キーが違います" }, 403, origin);
    const existing = await ghGetFile(env, "quiz/results/" + slug + ".json");
    if (!existing) return jsonResponse({ ok: true, items: [] }, 200, origin);
    let data = {};
    try { data = JSON.parse(existing.text); } catch (e) { data = {}; }
    return jsonResponse({ ok: true, items: Array.isArray(data.items) ? data.items : [] }, 200, origin);
  } catch (e) {
    return jsonResponse({ ok: false, error: "結果の取得に失敗しました" }, 502, origin);
  }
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

    if (body.type === "quiz" || body.type === "quiz-result" || body.type === "quiz-results") {
      if (!env.GH_TOKEN) return jsonResponse({ ok: false, error: "サーバー設定（GH_TOKEN）が未完了です" }, 500, origin);
      if (body.type === "quiz") return handleQuiz(body, env, origin);
      if (body.type === "quiz-result") return handleQuizResult(body, env, origin);
      return handleQuizResults(body, env, origin);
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
