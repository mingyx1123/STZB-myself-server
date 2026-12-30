"""Admin surface: season passes, devices, and the management page.

Auth: the admin key travels in the X-STZB-Admin header (query/body still accepted for tooling), so it
never appears in a browser URL or the request log.
"""

from flask import Response, request


def union_candidates(conn, season="", limit=30):
    """Alliances that appear in battle reports, busiest first; a season filter is optional."""
    where = "season=?" if season else "1=1"
    args = (season,) if season else ()
    sql = (
        "SELECT name, SUM(hits) AS hits FROM ("
        "  SELECT atk_union AS name, COUNT(*) AS hits FROM battles_v2 WHERE " + where +
        "    AND COALESCE(atk_union,'') <> '' GROUP BY atk_union"
        "  UNION ALL"
        "  SELECT def_union AS name, COUNT(*) AS hits FROM battles_v2 WHERE " + where +
        "    AND COALESCE(def_union,'') <> '' GROUP BY def_union"
        ") GROUP BY name ORDER BY hits DESC, name LIMIT ?"
    )
    return [{"name": row[0], "battles": row[1]}
            for row in conn.execute(sql, args + args + (int(limit),))]


def register_routes(app, connect, json_response, gate, clientlog, config):
    def body():
        return request.get_json(silent=True) or {}

    def admin_key(payload=None):
        header = request.headers.get("X-STZB-Admin") or ""
        if header:
            return header.strip()
        payload = payload if payload is not None else body()
        return str(payload.get("adminKey") or request.args.get("adminKey") or "")

    def allowed(key):
        conn = connect()
        try:
            return gate.check_admin_key(conn, key)
        finally:
            conn.close()

    def forbidden():
        return json_response({"ok": False, "error": {"code": "FORBIDDEN",
                                                     "message": "管理密钥无效"}}, 403)

    # ---------------------------------------------------------------- passes
    @app.get("/v1/admin/passes")
    def list_passes():
        key = admin_key()
        if not allowed(key):
            return forbidden()
        conn = connect()
        try:
            passes = gate.list_passes(conn)
        finally:
            conn.close()
        return json_response({"ok": True, "passes": passes})

    @app.post("/v1/admin/passes")
    def create_pass():
        payload = body()
        key = admin_key(payload)
        if not allowed(key):
            return forbidden()
        season = str(payload.get("season") or "").strip()
        if not season:
            return json_response({"ok": False, "error": {"code": "INVALID_INPUT",
                                                         "message": "season 不能为空"}}, 400)
        try:
            capacity = int(payload.get("capacity") or 30)
        except (TypeError, ValueError):
            capacity = 30
        conn = connect()
        try:
            created = gate.create_pass(conn, key, season, str(payload.get("label") or ""), capacity,
                                       str(payload.get("unionName") or ""))
        finally:
            conn.close()
        if created is None:
            return forbidden()
        return json_response({"ok": True, **created})

    @app.post("/v1/admin/passes/revoke")
    def revoke_pass():
        payload = body()
        conn = connect()
        try:
            ok = gate.revoke_pass(conn, admin_key(payload), str(payload.get("passId") or ""),
                                  bool(payload.get("kick")))
        finally:
            conn.close()
        if not ok:
            return forbidden()
        return json_response({"ok": True})

    @app.post("/v1/admin/passes/restore")
    def restore_pass():
        payload = body()
        conn = connect()
        try:
            ok = gate.restore_pass(conn, admin_key(payload), str(payload.get("passId") or ""))
        finally:
            conn.close()
        if not ok:
            return forbidden()
        return json_response({"ok": True})

    @app.post("/v1/admin/passes/union")
    def set_pass_union():
        payload = body()
        conn = connect()
        try:
            ok = gate.set_pass_union(conn, admin_key(payload), str(payload.get("passId") or ""),
                                     str(payload.get("unionName") or ""))
        finally:
            conn.close()
        if not ok:
            return forbidden()
        return json_response({"ok": True})

    @app.get("/v1/admin/unions")
    def list_unions():
        """Candidate alliance names for the 本同盟 box, busiest first, taken from real battle reports.

        Hand-typing "炸天丨满江红" is how an alliance ends up stored twice under two look-alike strings;
        the datalist avoids that without forcing the administrator to copy a name from elsewhere.
        """
        key = admin_key()
        if not allowed(key):
            return forbidden()
        season = str(request.args.get("season") or "").strip()
        try:
            limit = min(100, max(1, int(request.args.get("limit") or 30)))
        except ValueError:
            limit = 30
        conn = connect()
        try:
            unions = union_candidates(conn, season, limit)
        finally:
            conn.close()
        return json_response({"ok": True, "season": season, "unions": unions})

    # ---------------------------------------------------------------- devices
    @app.get("/v1/admin/devices")
    def list_devices():
        key = admin_key()
        if not allowed(key):
            return forbidden()
        conn = connect()
        try:
            devices = gate.devices(conn)
        finally:
            conn.close()
        return json_response({"ok": True, "devices": devices})

    @app.post("/v1/admin/devices/revoke")
    def revoke_device():
        payload = body()
        conn = connect()
        try:
            ok = gate.revoke_device(conn, admin_key(payload), str(payload.get("deviceId") or ""))
        finally:
            conn.close()
        if not ok:
            return forbidden()
        return json_response({"ok": True})

    @app.post("/v1/admin/devices/restore")
    def restore_device():
        payload = body()
        conn = connect()
        try:
            ok = gate.restore_device(conn, admin_key(payload), str(payload.get("deviceId") or ""))
        finally:
            conn.close()
        if not ok:
            return forbidden()
        return json_response({"ok": True})

    @app.post("/v1/admin/devices/purge")
    def purge_devices():
        """Delete revoked test devices. `dryRun` defaults to true: the first call only reports."""
        payload = body()
        key = admin_key(payload)
        conn = connect()
        try:
            result = gate.purge_devices(
                conn, key,
                device_ids=payload.get("deviceIds") or ([payload["deviceId"]]
                                                        if payload.get("deviceId") else []),
                labels=payload.get("labels") or ([payload["label"]] if payload.get("label") else []),
                test_only=bool(payload.get("testOnly")),
                dry_run=payload.get("dryRun", True) is not False,
            )
        finally:
            conn.close()
        if result is None:
            return forbidden()
        return json_response(dict(result, ok=True))

    @app.post("/v1/admin/devices/label")
    def set_device_label():
        payload = body()
        conn = connect()
        try:
            ok = gate.set_device_label(conn, admin_key(payload), str(payload.get("deviceId") or ""),
                                       str(payload.get("label") or ""))
        finally:
            conn.close()
        if not ok:
            return forbidden()
        return json_response({"ok": True})

    @app.post("/v1/admin/devices/role")
    def set_role():
        payload = body()
        conn = connect()
        try:
            ok = gate.set_role(conn, admin_key(payload), str(payload.get("deviceId") or ""),
                               str(payload.get("role") or "user"))
        finally:
            conn.close()
        if not ok:
            return forbidden()
        return json_response({"ok": True})

    # ---------------------------------------------------------------- diagnostics
    @app.get("/v1/admin/diagnostics")
    def diagnostics():
        key = admin_key()
        if not allowed(key):
            return forbidden()
        try:
            limit = min(50, max(1, int(request.args.get("limit") or 10)))
        except ValueError:
            limit = 10
        return json_response({"ok": True, "entries": clientlog.list_recent(config.DATA_DIR, limit)})

    # ---------------------------------------------------------------- the page itself
    @app.get("/admin")
    def admin_page():
        return Response(PAGE, mimetype="text/html")


PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>STZB 管理</title>
<style>
  :root {
    --brand: #0f1115;
    --text: #0f1115;
    --text-2: #61666b;
    --text-3: #81858c;
    --line: rgb(0 0 0 / 10%);
    --line-strong: rgb(0 0 0 / 16%);
    --bg: #ffffff;
    --bg-2: #f7f7f8;
    --bg-3: #f1f2f4;
    --danger: #b42318;
    --ok: #067647;
    --radius: 12px;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    color-scheme: light;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg-2); color: var(--text);
    font: 14px/1.55 system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  }
  header {
    position: sticky; top: 0; z-index: 5; background: var(--bg);
    border-bottom: 1px solid var(--line); padding: 12px 20px;
    display: flex; gap: 10px; align-items: center; flex-wrap: wrap;
  }
  h1 { font-size: 15px; font-weight: 600; margin: 0 8px 0 0; letter-spacing: .2px; }
  h2 { font-size: 13px; font-weight: 600; margin: 0 0 10px; color: var(--text-2); letter-spacing: .3px; }
  main { padding: 20px; display: grid; gap: 14px; max-width: 1180px; margin: 0 auto; }
  section { background: var(--bg); border: 1px solid var(--line); border-radius: var(--radius); padding: 16px; }
  input, button, select {
    font: inherit; color: var(--text); background: var(--bg);
    border: 1px solid var(--line-strong); border-radius: 8px; padding: 6px 10px; outline: none;
  }
  input:focus { border-color: var(--brand); box-shadow: 0 0 0 3px rgb(15 17 21 / 8%); }
  button { cursor: pointer; background: var(--bg); transition: background .12s ease, border-color .12s ease; }
  button:hover { background: var(--bg-3); }
  button.primary { background: var(--brand); border-color: var(--brand); color: #fff; }
  button.primary:hover { background: #23262c; }
  button.danger { color: var(--danger); border-color: rgb(180 35 24 / 35%); }
  button.ghost { border-color: transparent; background: transparent; color: var(--text-2); }
  button.ghost:hover { background: var(--bg-3); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th {
    text-align: left; font-weight: 500; color: var(--text-3); font-size: 12px;
    padding: 6px 8px; border-bottom: 1px solid var(--line);
  }
  td { padding: 9px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
  tr:last-child td { border-bottom: none; }
  .muted { color: var(--text-2); font-size: 12px; }
  .mono { font-family: var(--mono); font-size: 12px; }
  .deviceLabel { width: 132px; padding: 4px 8px; font-size: 13px; margin-bottom: 3px; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .pill {
    display: inline-block; padding: 1px 8px; border-radius: 999px;
    font-size: 11px; border: 1px solid var(--line-strong); color: var(--text-2);
  }
  .pill.ok { color: var(--ok); border-color: rgb(6 118 71 / 30%); background: rgb(6 118 71 / 6%); }
  .pill.bad { color: var(--danger); border-color: rgb(180 35 24 / 30%); background: rgb(180 35 24 / 6%); }
  .empty { color: var(--text-3); font-size: 13px; padding: 6px 2px; }
  pre {
    white-space: pre-wrap; word-break: break-all; font-family: var(--mono);
    font-size: 12px; background: var(--bg-3); border-radius: 8px; padding: 10px; margin: 6px 0;
  }
  .toolbar { display: flex; gap: 12px; align-items: center; justify-content: space-between; flex-wrap: wrap; }
  .switch { display: inline-flex; align-items: center; gap: 6px; color: var(--text-2); font-size: 12px; cursor: pointer; }
</style>
</head>
<body>
<header>
  <h1>STZB 管理</h1>
  <div class="row" style="flex:1">
    <input id="key" type="password" placeholder="管理密钥" autocomplete="off" style="min-width: 240px" />
    <button class="ghost" id="reveal" onclick="toggleReveal()">显示</button>
    <button class="primary" onclick="saveKey()">连接</button>
  </div>
  <span id="status" class="muted"></span>
</header>
<main>
  <section>
    <div class="toolbar">
      <h2 style="margin:0">新建通行证</h2>
      <label class="switch"><input type="checkbox" id="showRevoked" onchange="toggleRevoked()" /> 显示已停用</label>
    </div>
    <div class="row" style="margin-top:12px">
      <input id="season" placeholder="赛季，如 X6489" onchange="refreshUnionCandidates()" />
      <input id="label" placeholder="备注，如 朋友组A" />
      <input id="passUnion" placeholder="本同盟，如 炸天丨满江红" list="unionOptions-all"
             onfocus="syncUnionList()" />
      <input id="capacity" placeholder="容量" value="30" style="width: 90px" />
      <button class="primary" onclick="createPass()">生成通行证</button>
    </div>
    <div id="unionDatalists"></div>
    <p id="newpass" class="muted"></p>
  </section>

  <section>
    <h2>通行证</h2>
    <table><thead><tr><th>通行证</th><th>赛季</th><th>备注</th><th>本同盟</th><th>容量</th><th>状态</th><th>操作</th></tr></thead>
      <tbody id="passes"></tbody></table>
    <p class="muted">本同盟 = 这支盟（含分盟/二盟各建一张通行证）。手机上的 全/友/敌 先用手上抓到的同盟（本次启动有效），没抓到才用这里填的；候选按<b>本行通行证的赛季</b>从战报里统计，标注「其他赛季」的只是兜底。</p>
  </section>

  <section>
    <div class="toolbar">
      <h2 style="margin:0">设备</h2>
      <button class="ghost" onclick="purgeDevices()">清理已停用的测试设备</button>
    </div>
    <table><thead><tr><th>设备</th><th>赛季</th><th>近 7 天账号</th><th>最后活跃</th><th>状态</th><th>操作</th></tr></thead>
      <tbody id="devices"></tbody></table>
    <p class="muted">账号 = 这台手机登录的角色（自动识别：从它自己的 Tb_user_* 用户行取 ID，再到世界场景里查名字和同盟，两处对得上才认）。认出一次之后给设备改个昵称就够了，这列只是线索。</p>
    <p class="muted">只清理「校验/演练」类设备（verify-gate / restore-check / abuse-ok），在用和管理员设备不会被动到。</p>
  </section>

  <section>
    <h2>手机诊断</h2>
    <button onclick="loadDiagnostics()">刷新</button>
    <div id="diag"></div>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
let allPasses = [];
let allDevices = [];

const key = () => $('key').value.trim();
const headers = () => ({ 'Content-Type': 'application/json', 'X-STZB-Admin': key() });
const showRevoked = () => $('showRevoked').checked;

function toggleReveal() {
  const field = $('key');
  const hidden = field.type === 'password';
  field.type = hidden ? 'text' : 'password';
  $('reveal').textContent = hidden ? '隐藏' : '显示';
}

function saveKey() {
  localStorage.setItem('stzb_admin_key', key());
  loadAll();
}

function fmt(ts) { return ts ? new Date(ts * 1000).toLocaleString() : '-'; }

async function api(path, opts) {
  const options = Object.assign({ headers: headers() }, opts || {});
  const response = await fetch(path, options);
  const json = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(json?.error?.message || ('HTTP ' + response.status));
  return json;
}

async function loadAll() {
  if (!key()) { $('status').textContent = '请输入管理密钥'; return; }
  $('status').textContent = '加载中…';
  try {
    const [passes, devices] = await Promise.all([api('/v1/admin/passes'), api('/v1/admin/devices')]);
    allPasses = passes.passes || [];
    allDevices = devices.devices || [];
    // Before rendering: every row's input points at the datalist of *its own* season.
    await loadUnions();
    renderPasses(allPasses);
    renderDevices(allDevices);
    $('status').textContent = allDevices.filter((d) => !d.revoked).length + ' 台在用设备';
  } catch (error) {
    $('status').textContent = '失败：' + error.message;
  }
}

function toggleRevoked() {
  renderPasses(allPasses);
  renderDevices(allDevices);
}

function renderPasses(passes) {
  const visible = showRevoked() ? passes : passes.filter((item) => !item.revoked);
  if (!visible.length) { $('passes').innerHTML = '<tr><td colspan="7" class="empty">暂无</td></tr>'; return; }
  $('passes').innerHTML = visible.map((item) => `
    <tr>
      <td class="mono">${item.code || '（旧码，不可显示）'}</td>
      <td>${item.season || '-'}</td>
      <td>${item.label || ''}</td>
      <td><input list="${unionListId(item.season)}" value="${item.unionName || ''}" placeholder="未设置"
                 style="width: 150px" onchange="savePassUnion('${item.passId}', this.value)" /></td>
      <td>${item.used}/${item.capacity}</td>
      <td>${item.revoked ? '<span class="pill bad">已停用</span>' : '<span class="pill ok">可用</span>'}</td>
      <td class="row">
        ${item.revoked
          ? `<button onclick="restorePass('${item.passId}')">恢复</button>`
          : `<button class="danger" onclick="revokePass('${item.passId}', false)">停用</button>
             <button class="danger" onclick="revokePass('${item.passId}', true)">停用并踢设备</button>`}
      </td>
    </tr>`).join('');
}

function renderDevices(devices) {
  const visible = showRevoked() ? devices : devices.filter((item) => !item.revoked);
  if (!visible.length) { $('devices').innerHTML = '<tr><td colspan="6" class="empty">暂无</td></tr>'; return; }
  $('devices').innerHTML = visible.map((item) => {
    // Once a human recognises whose phone this is, the label is the useful name and the detected
    // account below is only a hint — that is why it is editable right here.
    const accounts = (item.accounts || [])
      .map((a) => `${a.name}${a.uid ? ` <span class="mono muted">${a.uid}</span>` : ''} <span class="muted">${a.sightings} 次</span>`).join('<br>')
      || '<span class="muted">暂无</span>';
    const role = item.role === 'admin' ? '<span class="pill">管理员</span>' : '';
    return `
    <tr>
      <td>
        <input class="deviceLabel" value="${item.nickname || ''}"
               placeholder="${item.defaultLabel || '昵称'}"
               onchange="saveDeviceLabel('${item.deviceId}', this.value)" />
        <div class="mono muted">${item.deviceId}${item.nickname && item.defaultLabel ? ' · ' + item.defaultLabel : ''} ${role}</div>
      </td>
      <td>${(item.seasons || []).join('<br>') || '-'}</td>
      <td>${accounts}</td>
      <td class="muted">${fmt(item.lastSeenAt)}</td>
      <td>${item.revoked ? '<span class="pill bad">已撤销</span>' : '<span class="pill ok">在用</span>'}</td>
      <td class="row">
        ${item.revoked
          ? `<button onclick="restoreDevice('${item.deviceId}')">恢复</button>`
          : `<button class="danger" onclick="revokeDevice('${item.deviceId}')">撤销</button>`}
        <button onclick="setRole('${item.deviceId}', '${item.role === 'admin' ? 'user' : 'admin'}')">
          ${item.role === 'admin' ? '降为普通' : '设为管理员'}
        </button>
      </td>
    </tr>`;
  }).join('');
}

async function createPass() {
  try {
    const json = await api('/v1/admin/passes', {
      method: 'POST',
      body: JSON.stringify({
        season: $('season').value.trim(), label: $('label').value.trim(),
        unionName: $('passUnion').value.trim(),
        capacity: Number($('capacity').value || 30),
      }),
    });
    $('newpass').textContent = '已创建：' + json.code + '（下方列表可随时查看）';
    loadAll();
  } catch (error) { $('newpass').textContent = '失败：' + error.message; }
}

// Candidate alliances come from the battle reports we already store, so the name is picked instead
// of typed: "炸天丨满江红" uses a full-width bar that is very easy to mistype.
//
// Candidates are counted **inside one season**. An alliance name means nothing across seasons, and an
// unfiltered list is drowned by whichever season had the most battles (2776 against X6271's 570), which
// is what the first version of this box got wrong.
const unionCache = {};   // season ('' = 所有赛季) -> [{name, battles}]

function unionListId(season) {
  return 'unionOptions-' + ((season || 'all').replace(/[^A-Za-z0-9_-]/g, '_'));
}

async function fetchUnions(season) {
  try {
    const json = await api('/v1/admin/unions?limit=20' + (season ? '&season=' + encodeURIComponent(season) : ''));
    return json.unions || [];
  } catch (error) { return []; }   // a convenience list must never break the page
}

async function loadUnions() {
  const seasons = Array.from(new Set(allPasses.map((p) => p.season || '')));
  const typed = $('season').value.trim();
  if (typed && !seasons.includes(typed)) seasons.push(typed);
  if (!seasons.includes('')) seasons.push('');
  const answers = await Promise.all(seasons.map(async (season) => [season, await fetchUnions(season)]));
  const all = (answers.find(([season]) => season === '') || ['', []])[1];
  unionCache.all = all;
  const lists = [];
  for (const [season, unions] of answers) {
    if (!season) continue;
    unionCache[season] = unions;
    // This season's names first; when it has too few battles yet, fall back to the all-season list so
    // the dropdown is never empty — the extras are labelled so nobody mistakes them for this season's.
    const extra = all.filter((u) => !unions.some((own) => own.name === u.name))
      .map((u) => ({ name: u.name, battles: u.battles, other: true }));
    lists.push(`<datalist id="${unionListId(season)}">` + [...unions, ...extra]
      .map((u) => `<option value="${u.name}">${u.battles} 场${u.other ? ' · 其他赛季' : ''}</option>`)
      .join('') + '</datalist>');
  }
  lists.push(`<datalist id="${unionListId('')}">` + all
    .map((u) => `<option value="${u.name}">${u.battles} 场</option>`).join('') + '</datalist>');
  $('unionDatalists').innerHTML = lists.join('');
}

// The new-pass form has no season until it is typed, so its list follows the season box.
function syncUnionList() {
  $('passUnion').setAttribute('list', unionListId($('season').value.trim()));
}

function refreshUnionCandidates() {
  loadUnions().then(syncUnionList);
}

async function savePassUnion(passId, unionName) {
  try {
    await api('/v1/admin/passes/union', {
      method: 'POST', body: JSON.stringify({ passId, unionName: unionName.trim() }),
    });
    loadAll();
  } catch (error) { alert('失败：' + error.message); }
}

async function revokePass(passId, kick) {
  try {
    await api('/v1/admin/passes/revoke', { method: 'POST', body: JSON.stringify({ passId, kick }) });
    loadAll();
  } catch (error) { alert('失败：' + error.message); }
}

async function restorePass(passId) {
  try {
    await api('/v1/admin/passes/restore', { method: 'POST', body: JSON.stringify({ passId }) });
    loadAll();
  } catch (error) { alert('失败：' + error.message); }
}

async function revokeDevice(deviceId) {
  try {
    await api('/v1/admin/devices/revoke', { method: 'POST', body: JSON.stringify({ deviceId }) });
    loadAll();
  } catch (error) { alert('失败：' + error.message); }
}

async function restoreDevice(deviceId) {
  try {
    await api('/v1/admin/devices/restore', { method: 'POST', body: JSON.stringify({ deviceId }) });
    loadAll();
  } catch (error) { alert('失败：' + error.message); }
}

async function saveDeviceLabel(deviceId, label) {
  try {
    await api('/v1/admin/devices/label', {
      method: 'POST', body: JSON.stringify({ deviceId, label: label.trim() }),
    });
    loadAll();
  } catch (error) { alert('失败：' + error.message); }
}

async function setRole(deviceId, role) {
  try {
    await api('/v1/admin/devices/role', { method: 'POST', body: JSON.stringify({ deviceId, role }) });
    loadAll();
  } catch (error) { alert('失败：' + error.message); }
}

// Two steps on purpose: the first call only reports what it would delete, the second one deletes
// after a human reads that list. Deleting a revoked row also forgets that its fingerprint is barred,
// so this is not a button to press blind.
async function purgeDevices() {
  try {
    const preview = await api('/v1/admin/devices/purge', {
      method: 'POST', body: JSON.stringify({ testOnly: true, dryRun: true }),
    });
    const rows = preview.deleted || [];
    const skipped = preview.skipped || [];
    if (!rows.length && !skipped.length) { alert('没有可清理的测试设备'); return; }
    const lines = rows.map((d) => `${d.label || '(无备注)'}  ${d.deviceId}  赛季${d.seasons}/账号${d.accounts}`);
    const skip = skipped.map((d) => `${d.label || '(无备注)'}  ${d.deviceId}  —— ${d.reason}`);
    // Escape the backslashes: this page is a Python string, so a bare \\n here would become a real
    // newline inside a JS single-quoted string and break the whole script block.
    const question = `将删除 ${rows.length} 台已停用的测试设备（不可撤销）：\\n\\n`
      + lines.join('\\n')
      + (skip.length ? `\\n\\n跳过 ${skip.length} 台：\\n` + skip.join('\\n') : '')
      + '\\n\\n删除后这些设备的指纹可以重新激活，确定继续？';
    if (!rows.length) { alert(skip.length ? '没有可删除的，跳过原因：\\n' + skip.join('\\n') : '没有可清理的'); return; }
    if (!confirm(question)) return;
    const done = await api('/v1/admin/devices/purge', {
      method: 'POST', body: JSON.stringify({ testOnly: true, dryRun: false }),
    });
    alert(`已删除 ${(done.deleted || []).length} 台`);
    loadAll();
  } catch (error) { alert('失败：' + error.message); }
}

async function loadDiagnostics() {
  try {
    const json = await api('/v1/admin/diagnostics?limit=5');
    $('diag').innerHTML = (json.entries || []).map((entry) => `
      <p class="muted" style="margin:10px 0 0"><strong>${entry.name}</strong> · ${entry.size} B</p>
      <pre>${(entry.text || '').slice(0, 1500)}</pre>`).join('') || '<p class="empty">暂无</p>';
  } catch (error) { $('diag').textContent = '失败：' + error.message; }
}

$('key').value = localStorage.getItem('stzb_admin_key') || '';
if ($('key').value) loadAll();
</script>
</body>
</html>"""
