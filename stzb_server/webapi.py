"""Read-only endpoints for the web UI, plus the page itself."""

from urllib.parse import quote

from flask import Response, request

from . import mainstream, snapshot, store


def register_routes(app, connect, json_response, config):
    @app.get("/v1/web/seasons")
    def seasons():
        conn = connect()
        try:
            rows = conn.execute(
                "SELECT COALESCE(NULLIF(season,''),'unlabelled') AS s, COUNT(*) AS c, MAX(time) AS t "
                "FROM battles_v2 GROUP BY 1 ORDER BY t DESC"
            ).fetchall()
        finally:
            conn.close()
        return json_response({
            "ok": True,
            "seasons": [
                {"season": row["s"], "battles": row["c"], "lastBattleAt": row["t"]}
                for row in rows
            ],
        })

    @app.get("/v1/web/battles")
    def battles():
        try:
            limit = min(200, max(1, int(request.args.get("limit") or 50)))
        except ValueError:
            limit = 50
        season = request.args.get("season") or None
        player = (request.args.get("player") or "").strip()
        result = request.args.get("result")
        conn = connect()
        try:
            rows = store.battle_rows(conn, season)
            heroes = store.hero_rows(conn, season)
        finally:
            conn.close()

        items = []
        for row in rows:
            if player and player not in (row["atk_name"] or "") and player not in (row["def_name"] or ""):
                continue
            if result not in (None, "", "all"):
                try:
                    if int(result) != int(row["result"]):
                        continue
                except (TypeError, ValueError):
                    pass
            sides = heroes.get(row["battle_id"]) or {}
            atk = sides.get("atk") or []
            dfn = sides.get("def") or []
            items.append({
                "battleId": row["battle_id"],
                "time": row["time"],
                "result": row["result"],
                "atkName": row["atk_name"] or "",
                "defName": row["def_name"] or "",
                "atkUnion": row["atk_union"] or "",
                "defUnion": row["def_union"] or "",
                "widName": row["wid_name"] or "",
                "fightType": row["fight_type"],
                "atkHeroes": [h["name"] for h in atk],
                "defHeroes": [h["name"] for h in dfn],
                "atkRed": sum(int(h.get("star") or 0) for h in atk),
                "defRed": sum(int(h.get("star") or 0) for h in dfn),
            })
            if len(items) >= limit:
                break
        return json_response({"ok": True, "count": len(items), "battles": items,
                              "newestAt": rows[0]["time"] if rows else 0})

    def _analysis():
        season = request.args.get("season") or None
        try:
            days = int(request.args.get("days") or 14)
        except ValueError:
            days = 14
        conn = connect()
        try:
            return mainstream.analyze(conn, season, days)
        finally:
            conn.close()

    @app.get("/v1/web/mainstream")
    def mainstream_lineups():
        return json_response(_analysis())

    @app.get("/v1/web/mainstream.xlsx")
    def mainstream_excel():
        report = _analysis()
        body = mainstream.to_xlsx(report)
        period = "all" if not report["days"] else "%dd" % report["days"]
        filename = "主流队伍分析_%s_%s.xlsx" % (report["season"] or "unlabelled", period)
        disposition = "attachment; filename=mainstream-lineups.xlsx; filename*=UTF-8''%s" % quote(filename)
        return Response(
            body,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": disposition, "Cache-Control": "no-store"},
        )

    @app.get("/web")
    def web_page():
        return Response(PAGE, mimetype="text/html")


PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>STZB 数据</title>
<style>
  :root {
    --brand: #0f1115; --text: #0f1115; --text-2: #61666b; --text-3: #81858c;
    --line: rgb(0 0 0 / 10%); --line-strong: rgb(0 0 0 / 16%);
    --bg: #fff; --bg-2: #f7f7f8; --bg-3: #f1f2f4;
    --danger: #b42318; --ok: #067647; --radius: 12px;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    color-scheme: light;
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg-2); color: var(--text);
    font: 14px/1.55 system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; }
  header { position: sticky; top: 0; z-index: 5; background: var(--bg); border-bottom: 1px solid var(--line);
    padding: 10px 20px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  h1 { font-size: 15px; font-weight: 600; margin: 0 12px 0 0; }
  nav { display: flex; gap: 4px; }
  nav button { border: 1px solid transparent; background: transparent; padding: 6px 12px; border-radius: 8px;
    color: var(--text-2); cursor: pointer; }
  nav button.active { background: var(--brand); color: #fff; }
  main { padding: 20px; max-width: 1180px; margin: 0 auto; display: grid; gap: 14px; }
  section { background: var(--bg); border: 1px solid var(--line); border-radius: var(--radius); padding: 16px; }
  h2 { font-size: 13px; font-weight: 600; color: var(--text-2); margin: 0 0 10px; }
  input, select, button { font: inherit; color: var(--text); background: var(--bg);
    border: 1px solid var(--line-strong); border-radius: 8px; padding: 6px 10px; }
  button.primary { background: var(--brand); border-color: var(--brand); color: #fff; cursor: pointer; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { text-align: left; font-weight: 500; color: var(--text-3); font-size: 12px; padding: 6px 8px;
    border-bottom: 1px solid var(--line); }
  td { padding: 9px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
  tr:last-child td { border-bottom: none; }
  .muted { color: var(--text-2); font-size: 12px; }
  .mono { font-family: var(--mono); font-size: 12px; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .pill { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 11px;
    border: 1px solid var(--line-strong); color: var(--text-2); }
  .pill.win { color: var(--ok); border-color: rgb(6 118 71 / 30%); background: rgb(6 118 71 / 6%); }
  .pill.lose { color: var(--danger); border-color: rgb(180 35 24 / 30%); background: rgb(180 35 24 / 6%); }
  .empty { color: var(--text-3); font-size: 13px; padding: 8px 2px; }
  pre { white-space: pre-wrap; word-break: break-all; font-family: var(--mono); font-size: 12px;
    background: var(--bg-3); border-radius: 8px; padding: 10px; }
</style>
</head>
<body>
<header>
  <h1>STZB 数据</h1>
  <nav>
    <button class="active" data-tab="battles">战报</button>
    <button data-tab="lineups">阵容</button>
    <button data-tab="mainstream">主流队伍</button>
    <button data-tab="counters">克制</button>
    <button data-tab="players">档案</button>
  </nav>
  <select id="season" onchange="onSeason()"></select>
  <input id="key" type="password" placeholder="管理密钥" style="min-width:200px" />
  <button class="primary" onclick="connect()">连接</button>
  <span id="status" class="muted"></span>
</header>
<main>
  <section id="panel-battles">
    <h2>战报</h2>
    <div class="row" style="margin-bottom:10px">
      <input id="playerFilter" placeholder="玩家名" />
      <button onclick="loadBattles()">筛选</button>
      <span id="battleCount" class="muted"></span>
    </div>
    <table><thead><tr><th>时间</th><th>攻方</th><th>守方</th><th>结果</th><th>地点</th></tr></thead>
      <tbody id="battles"></tbody></table>
  </section>

  <section id="panel-lineups" hidden>
    <h2>阵容榜（按玩家）</h2>
    <input id="lineupFilter" placeholder="搜索玩家或同盟" oninput="renderLineups()" style="margin-bottom:10px" />
    <table><thead><tr><th>玩家</th><th>同盟</th><th>阵容</th><th>战绩</th><th>胜率</th></tr></thead>
      <tbody id="lineups"></tbody></table>
  </section>

  <section id="panel-mainstream" hidden>
    <h2>主流队伍与克制建议</h2>
    <div class="row" style="margin-bottom:10px">
      <label class="muted">统计窗口
        <select id="mainstreamDays" onchange="loadMainstream()">
          <option value="7">最近 7 天</option>
          <option value="14" selected>最近 14 天</option>
          <option value="30">最近 30 天</option>
          <option value="0">全赛季</option>
        </select>
      </label>
      <button onclick="loadMainstream()">刷新</button>
      <button class="primary" onclick="downloadMainstream()">导出 Excel</button>
      <span id="mainstreamSummary" class="muted"></span>
    </div>
    <div style="overflow-x:auto">
      <table><thead><tr><th>排名</th><th>兵种</th><th>俗称</th><th>主流阵容（大营/中军/前锋）</th><th>评价</th><th>次数</th><th>玩家</th><th>胜率</th><th>推荐克制</th><th>对局</th><th>置信度</th></tr></thead>
        <tbody id="mainstream"></tbody></table>
    </div>
    <p class="muted" style="margin:10px 0 0">俗称暂留空；低于 5 场的克制建议均为低置信度，详细统计和前三个候选请查看 Excel。</p>
  </section>

  <section id="panel-counters" hidden>
    <h2>克制矩阵</h2>
    <div class="row" style="margin-bottom:10px">
      <label class="muted">最少场次 <input id="counterMin" value="5" style="width:70px" /></label>
      <button onclick="loadCounters()">刷新</button>
    </div>
    <table><thead><tr><th>阵容 A</th><th>阵容 B</th><th>对局</th><th>A 胜</th><th>B 胜</th></tr></thead>
      <tbody id="counters"></tbody></table>
  </section>

  <section id="panel-players" hidden>
    <h2>玩家档案</h2>
    <input id="playerSearch" placeholder="玩家名" oninput="renderPlayers()" style="margin-bottom:10px" />
    <table><thead><tr><th>玩家</th><th>同盟</th><th>常用阵容</th><th>场次</th><th>胜率</th></tr></thead>
      <tbody id="players"></tbody></table>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
const headers = () => ({ 'X-STZB-Admin': $('key').value.trim() });
let snapshotPlayers = {};
let mainstreamReport = null;
let seasonValue = '';

function esc(value) {
  return String(value == null ? '' : value).replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);
}
function fmt(ts) { return ts ? new Date(ts * 1000).toLocaleString() : '-'; }
function ageText(when) {
  const minutes = Math.round((Date.now() - when.getTime()) / 60000);
  if (minutes < 1) return '刚刚';
  if (minutes < 60) return minutes + ' 分钟前';
  const hours = Math.round(minutes / 60);
  if (hours < 48) return hours + ' 小时前';
  return Math.round(hours / 24) + ' 天前';
}
function winClass(result) { return [1,7,11].includes(result) ? 'win' : ([2,6,8,12].includes(result) ? 'lose' : ''); }
function winLabel(result) { return [1,7,11].includes(result) ? '攻方胜' : ([2,6,8,12].includes(result) ? '守方胜' : '平'); }

async function api(path) {
  const response = await fetch(path, { headers: headers() });
  if (response.status === 401 || response.status === 403) throw new Error('密钥无效或未连接');
  return response.json();
}

function connect() {
  localStorage.setItem('stzb_admin_key', $('key').value.trim());
  loadSeasons();
}

async function loadSeasons() {
  try {
    const data = await api('/v1/web/seasons');
    const list = data.seasons || [];
    if (!list.length) { $('status').textContent = '服务端还没有战报'; return; }
    $('season').innerHTML = list.map((item) =>
      `<option value="${item.season}">${item.season || '未标注'}（${item.battles} 场）</option>`).join('');
    seasonValue = list[0].season;
    $('status').textContent = '';
    loadBattles(); loadSnapshot(); loadMainstream(); loadCounters();
  } catch (error) { $('status').textContent = error.message; }
}

function onSeason() { seasonValue = $('season').value; loadBattles(); loadSnapshot(); loadMainstream(); loadCounters(); }

async function loadBattles() {
  const player = $('playerFilter').value.trim();
  const query = new URLSearchParams({ season: seasonValue, limit: '50' });
  if (player) query.set('player', player);
  try {
    const data = await api('/v1/web/battles?' + query.toString());
    const rows = data.battles || [];
    // "只有旧数据" was reported once: the list had no ORDER BY and showed the oldest rows first, and
    // there was also no way to tell fresh data from stale. Say when the newest battle happened.
    const newest = data.newestAt ? new Date(data.newestAt * 1000) : null;
    $('battleCount').textContent = rows.length + ' 条'
      + (newest ? ' · 最新 ' + newest.toLocaleString() + '（' + ageText(newest) + '）' : '');
    $('battles').innerHTML = rows.length ? rows.map((b) => `
      <tr>
        <td class="muted">${fmt(b.time)}</td>
        <td>${b.atkName}<br><span class="muted">${(b.atkHeroes||[]).join(' / ')}</span></td>
        <td>${b.defName}<br><span class="muted">${(b.defHeroes||[]).join(' / ')}</span></td>
        <td><span class="pill ${winClass(b.result)}">${winLabel(b.result)}</span></td>
        <td class="muted">${b.widName || '-'}</td>
      </tr>`).join('') : '<tr><td colspan="5" class="empty">暂无</td></tr>';
  } catch (error) { $('status').textContent = error.message; }
}

async function loadSnapshot() {
  try {
    const query = new URLSearchParams();
    if (seasonValue) query.set('season', seasonValue);
    const response = await fetch('/v1/mobile/snapshot?' + query.toString(), { headers: headers() });
    const data = await response.json();
    snapshotPlayers = data.players || {};
    renderLineups(); renderPlayers();
  } catch (error) { $('status').textContent = error.message; }
}

function eachPlayer(callback) {
  Object.keys(snapshotPlayers || {}).forEach((name) => callback(name, snapshotPlayers[name]));
}

function bestTeam(player) {
  const teams = player.teams || [];
  return teams.slice().sort((a, b) => ((b.winRate || 0) * 1000 + b.games) - ((a.winRate || 0) * 1000 + a.games))[0];
}

function renderLineups() {
  const needle = $('lineupFilter').value.trim();
  const rows = [];
  eachPlayer((name, player) => {
    if (needle && !name.includes(needle) && !(player.union || '').includes(needle)) return;
    const team = bestTeam(player);
    if (!team) return;
    rows.push({ name, union: player.union, team });
  });
  rows.sort((a, b) => (b.team.games || 0) - (a.team.games || 0));
  $('lineups').innerHTML = rows.length ? rows.slice(0, 100).map((row) => `
    <tr>
      <td>${row.name}</td>
      <td class="muted">${row.union || '-'}</td>
      <td>${(row.team.heroes || []).map((h) => h.name + ' ' + h.star + '红').join(' · ')}</td>
      <td class="muted">${row.team.win}-${row.team.draw}-${row.team.lose}</td>
      <td>${row.team.winRate == null ? '-' : row.team.winRate.toFixed(1) + '%'}</td>
    </tr>`).join('') : '<tr><td colspan="5" class="empty">暂无</td></tr>';
}

function renderPlayers() {
  const needle = $('playerSearch').value.trim();
  const rows = [];
  eachPlayer((name, player) => {
    if (needle && !name.includes(needle)) return;
    const team = bestTeam(player);
    rows.push({ name, union: player.union, team });
  });
  rows.sort((a, b) => (b.team?.games || 0) - (a.team?.games || 0));
  $('players').innerHTML = rows.length ? rows.slice(0, 100).map((row) => `
    <tr>
      <td>${row.name}</td>
      <td class="muted">${row.union || '-'}</td>
      <td>${(row.team?.heroes || []).map((h) => h.name + ' ' + h.star + '红').join(' · ') || '-'}</td>
      <td class="muted">${row.team?.games ?? '-'}</td>
      <td>${row.team?.winRate == null ? '-' : row.team.winRate.toFixed(1) + '%'}</td>
    </tr>`).join('') : '<tr><td colspan="5" class="empty">暂无</td></tr>';
}

async function loadMainstream() {
  const query = new URLSearchParams({ days: $('mainstreamDays').value || '14' });
  if (seasonValue) query.set('season', seasonValue);
  try {
    mainstreamReport = await api('/v1/web/mainstream?' + query.toString());
    const rows = mainstreamReport.lineups || [];
    $('mainstreamSummary').textContent = '平均 ' + mainstreamReport.meanObservations + ' 次 · 入选线 '
      + mainstreamReport.thresholdCount + ' 次 · ' + rows.length + ' 支主流队伍 · '
      + mainstreamReport.battleCount + ' 场战报';
    $('mainstream').innerHTML = rows.length ? rows.map((item) => {
      const counter = item.recommendedCounter;
      const lineup = (item.heroNames || []).join(' / ');
      const counterName = counter ? (counter.heroNames || []).join(' / ') : '暂无可靠推荐';
      return `<tr>
        <td>${item.rank}</td>
        <td>${esc(item.troopCategory)}</td>
        <td class="muted">待填写</td>
        <td>${esc(lineup)}<br><span class="muted">得分率 ${item.scoreRate}% · 平均 ${item.averageRed} 红</span></td>
        <td><span class="pill">${esc(item.rating)}</span></td>
        <td>${item.observations}</td>
        <td>${item.playerCount}</td>
        <td>${item.winRate}%</td>
        <td>${esc(counterName)}</td>
        <td>${counter ? esc(counter.relation) + '（' + counter.games + '场）' : '样本不足'}</td>
        <td>${counter ? esc(counter.confidence) : '-'}</td>
      </tr>`;
    }).join('') : '<tr><td colspan="11" class="empty">该时间窗口没有完整阵容数据</td></tr>';
  } catch (error) { $('status').textContent = error.message; }
}

async function downloadMainstream() {
  const query = new URLSearchParams({ days: $('mainstreamDays').value || '14' });
  if (seasonValue) query.set('season', seasonValue);
  try {
    const response = await fetch('/v1/web/mainstream.xlsx?' + query.toString(), { headers: headers() });
    if (!response.ok) throw new Error(response.status === 401 || response.status === 403 ? '密钥无效或未连接' : 'Excel 导出失败');
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') || '';
    const match = disposition.match(/filename\\*=UTF-8''([^;]+)/i);
    const filename = match ? decodeURIComponent(match[1]) : '主流队伍分析.xlsx';
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url; link.download = filename; document.body.appendChild(link); link.click(); link.remove();
    URL.revokeObjectURL(url);
  } catch (error) { $('status').textContent = error.message; }
}

async function loadCounters() {
  const query = new URLSearchParams({ min: $('counterMin').value || '5' });
  if (seasonValue) query.set('season', seasonValue);
  try {
    const data = await api('/v1/web/counters?' + query.toString());
    const pairs = data.pairs || [];
    $('counters').innerHTML = pairs.length ? pairs.slice(0, 100).map((pair) => `
      <tr>
        <td>${(pair.a?.heroes || []).join(' · ')}</td>
        <td>${(pair.b?.heroes || []).join(' · ')}</td>
        <td class="muted">${pair.games}</td>
        <td>${pair.aWins}</td>
        <td>${pair.bWins}</td>
      </tr>`).join('') : '<tr><td colspan="5" class="empty">场次不足（把最少场次调小试试）</td></tr>';
  } catch (error) { $('status').textContent = error.message; }
}

document.querySelectorAll('nav button').forEach((button) => {
  button.onclick = () => {
    document.querySelectorAll('nav button').forEach((other) => other.classList.remove('active'));
    button.classList.add('active');
    ['battles', 'lineups', 'mainstream', 'counters', 'players'].forEach((tab) => {
      $('panel-' + tab).hidden = tab !== button.dataset.tab;
    });
  };
});

$('key').value = localStorage.getItem('stzb_admin_key') || '';
if ($('key').value) loadSeasons();
</script>
</body>
</html>"""
