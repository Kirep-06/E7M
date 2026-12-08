const ALLOWED_PLATFORMS = new Set(["windows", "android", "other"]);

function shanghaiDate(offsetDays = 0) {
  const ms = Date.now() + 8 * 3600 * 1000 + offsetDays * 86400 * 1000;
  return new Date(ms).toISOString().slice(0, 10);
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function renderHtml(summary, daily, versions) {
  const dailyRows = daily
    .map(
      (row) =>
        `<tr><td>${escapeHtml(row.date)}</td><td><strong>${row.dau}</strong></td><td>${row.win}</td><td>${row.android}</td><td>${row.other}</td></tr>`
    )
    .join("");
  const versionRows = versions
    .map(
      (row) =>
        `<tr><td>${escapeHtml(row.version)}</td><td>${row.users}</td></tr>`
    )
    .join("");

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>E7M 日活统计</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; max-width: 760px; margin: 24px auto; padding: 0 16px; color: #1f2937; background: #f9fafb; }
  h1 { font-size: 20px; margin-bottom: 16px; }
  h2 { font-size: 16px; margin-top: 24px; }
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; }
  .card { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 14px; }
  .card .label { font-size: 12px; color: #6b7280; }
  .card .val { font-size: 26px; font-weight: 700; margin-top: 4px; }
  table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; overflow: hidden; margin-top: 8px; }
  th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid #f3f4f6; font-size: 14px; }
  th { background: #f3f4f6; font-weight: 600; }
</style>
</head>
<body>
  <h1>E7M 匿名日活统计</h1>
  <div class="cards">
    <div class="card"><div class="label">今日日活 (${escapeHtml(summary.today)})</div><div class="val">${summary.today_dau}</div></div>
    <div class="card"><div class="label">昨日日活</div><div class="val">${summary.yesterday_dau}</div></div>
    <div class="card"><div class="label">近 7 日去重活跃</div><div class="val">${summary.wau}</div></div>
    <div class="card"><div class="label">近 30 日去重活跃</div><div class="val">${summary.mau}</div></div>
  </div>
  <h2>近 30 日趋势</h2>
  <table>
    <thead><tr><th>日期</th><th>总日活</th><th>Windows</th><th>Android</th><th>其他</th></tr></thead>
    <tbody>${dailyRows || '<tr><td colspan="5">暂无数据</td></tr>'}</tbody>
  </table>
  <h2>近 7 日版本分布</h2>
  <table>
    <thead><tr><th>版本</th><th>去重用户数</th></tr></thead>
    <tbody>${versionRows || '<tr><td colspan="2">暂无数据</td></tr>'}</tbody>
  </table>
</body>
</html>`;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      return new Response("ok", { status: 200 });
    }

    if (request.method === "POST" && url.pathname === "/ping") {
      try {
        const body = await request.json();
        const uid = String(body.uid || "").trim().slice(0, 64);
        const rawPlatform = String(body.platform || "other").trim().toLowerCase();
        const platform = ALLOWED_PLATFORMS.has(rawPlatform) ? rawPlatform : "other";
        const version = String(body.version || "unknown").trim().slice(0, 32) || "unknown";

        if (!uid) {
          return new Response("bad request", { status: 400 });
        }

        const date = shanghaiDate(0);
        await env.DB.prepare(
          "INSERT OR IGNORE INTO daily_active (date, uid, platform, version) VALUES (?, ?, ?, ?)"
        )
          .bind(date, uid, platform, version)
          .run();

        return new Response(null, { status: 204 });
      } catch {
        return new Response("bad request", { status: 400 });
      }
    }

    if (request.method === "GET" && url.pathname === "/stats") {
      if (!env.ADMIN_KEY || url.searchParams.get("key") !== env.ADMIN_KEY) {
        return new Response("unauthorized", { status: 401 });
      }

      const days = Math.min(Math.max(parseInt(url.searchParams.get("days") || "30", 10) || 30, 1), 90);
      const today = shanghaiDate(0);
      const yesterday = shanghaiDate(-1);
      const since7 = shanghaiDate(-6);
      const since30 = shanghaiDate(-29);

      const [dailyRes, wauRes, mauRes, versionsRes] = await Promise.all([
        env.DB.prepare(
          `SELECT date,
                  COUNT(*) AS dau,
                  SUM(CASE WHEN platform = 'windows' THEN 1 ELSE 0 END) AS win,
                  SUM(CASE WHEN platform = 'android' THEN 1 ELSE 0 END) AS android,
                  SUM(CASE WHEN platform NOT IN ('windows', 'android') THEN 1 ELSE 0 END) AS other
           FROM daily_active
           GROUP BY date
           ORDER BY date DESC
           LIMIT ?`
        )
          .bind(days)
          .all(),
        env.DB.prepare(
          "SELECT COUNT(DISTINCT uid) AS c FROM daily_active WHERE date >= ?"
        )
          .bind(since7)
          .first(),
        env.DB.prepare(
          "SELECT COUNT(DISTINCT uid) AS c FROM daily_active WHERE date >= ?"
        )
          .bind(since30)
          .first(),
        env.DB.prepare(
          `SELECT version, COUNT(DISTINCT uid) AS users
           FROM daily_active
           WHERE date >= ?
           GROUP BY version
           ORDER BY users DESC`
        )
          .bind(since7)
          .all(),
      ]);

      const daily = dailyRes.results || [];
      const todayRow = daily.find((r) => r.date === today);
      const yesterdayRow = daily.find((r) => r.date === yesterday);
      const summary = {
        today,
        today_dau: todayRow ? todayRow.dau : 0,
        yesterday_dau: yesterdayRow ? yesterdayRow.dau : 0,
        wau: wauRes ? wauRes.c : 0,
        mau: mauRes ? mauRes.c : 0,
      };
      const versions = versionsRes.results || [];

      if (url.searchParams.get("format") === "json") {
        return Response.json({ summary, daily, recent_7d_versions: versions });
      }

      return new Response(renderHtml(summary, daily, versions), {
        headers: { "content-type": "text/html; charset=utf-8" },
      });
    }

    return new Response("not found", { status: 404 });
  },
};
