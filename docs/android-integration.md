# 安卓端接入（M1 交付的第三块）

本文件是**待实施的集成规格 + 可直接粘贴的 Kotlin 代码**。

⚠️ 说明：当前开发环境没有 Android SDK/NDK，**这些代码未在此处编译或运行过**。落地时需要你在 Android Studio 里编译验证。

---

## 1. 目标

手机端只做三件事，全部围绕"交战判断"：

| 目标 | 做法 |
|---|---|
| 进入前验证身份 | 邀请码 → 设备令牌（存 Keystore），之后不再输入 |
| 拉"最新的队伍数据" | 定时（或手动）拉一次全量快照（约 190 KB），**本地只保留最新一份** |
| 查队伍/判断交战 | 用本地快照渲染悬浮窗/详情，不查库、不查网络 |

**不做**：战报历史、考勤、积分、阵容研究、模拟 —— 那些留给 Web 大屏。

---

## 2. 要改的四处

### ① 包名（发自己的版本必须改）

`astzb/app/build.gradle.kts`

```kotlin
// 原：
namespace = "com.example.myapplication"
applicationId = "com.local.stzb.random"
// 改成你自己的，例如：
namespace = "com.yourname.stzb"
applicationId = "com.yourname.stzb"
```

> 不改会和作者版本冲突，无法覆盖安装。同时 `AndroidManifest.xml` 里的 `package`/Activity 全名也要跟着改。

### ② 认证地址（替换作者服务器）

`astzb/app/src/main/java/com/local/stzb/StzbApplication.kt:99`

```kotlin
// 原：
private const val AUTH_BASE_URL = "http://152.136.236.184:9080"
// 改成你的服务器：
private const val AUTH_BASE_URL = "http://39.106.188.50:8790"
```

配套：作者那套 `/v1/register|login|session/verify|logout` 的账号体系**整个不用了**，改用下面的邀请码网关（两个接口）。

### ③ 新增快照客户端（新文件，不动现有代码）

新建 `astzb/app/src/main/java/com/local/stzb/sync/SnapshotClient.kt`（完整代码见第 4 节）。

### ④ 悬浮窗数据源

`BattlefieldOverlayService` 现在从 `BattlefieldRepository`（本机 SQLite）取数据。改为**优先用快照**：

```
本机抓到的队伍（自己视角，实时）  ← 保留
快照里的敌方队伍详情（三将/红度/战法/胜率） ← 新增，用于补全和判断
```

最小改法：在 `OverlayTeamStore` 收到事件时，用 `SnapshotCache.find(playerName)` 补全该队伍的 `heroes/advance/winRate`，命中就用快照的，不命中再用本机算的。

---

## 3. 接口契约（服务端已实现并验证）

| 接口 | 鉴权 | 说明 |
|---|---|---|
| `POST /v1/gate/enroll` | 邀请码 | `{code, deviceName}` → `{deviceId, token}` |
| `POST /v1/gate/verify` | 设备令牌 | `{token}` → `{deviceId, label}` |
| `GET /v1/mobile/snapshot?season=` | 设备令牌 | 全量快照，返回 `ETag`；带 `If-None-Match` 命中返回 **304** |

响应一律是**扁平 JSON**，且 `Cache-Control: no-store`。错误形如：

```json
{"ok": false, "error": {"code": "SESSION_INVALID", "message": "设备令牌无效或已停用"}}
```

快照结构（实测 379 玩家 / 190 KB）：

```json
{
  "ok": true, "generatedAt": 1796225800, "season": "", "playerCount": 379,
  "players": {
    "归壹丨吴优": {
      "union": "听剑丨小菜园", "lastSeen": 1793812969,
      "teams": [
        {"heroes": [{"id":100526,"name":"卫瓘","level":9,"star":0}, ...],
         "skills": [["匠心不竭","避其锋芒","无心恋战"], ["持节镇西","合纵连横"], ["舍身卫主","百战无怯"]],
         "red": 0, "avgLevel": 19.3, "games": 5, "win": 5, "draw": 0, "lose": 0, "winRate": 100.0}
      ]
    }
  }
}
```

---

## 4. 可直接粘贴的 Kotlin

### `sync/SnapshotModels.kt`

```kotlin
package com.local.stzb.sync

import org.json.JSONObject

data class SnapshotHero(val id: Int, val name: String, val level: Int, val star: Int)

data class SnapshotTeam(
    val heroes: List<SnapshotHero>,
    val skills: List<List<String>>,
    val red: Int,
    val avgLevel: Double,
    val games: Int,
    val win: Int,
    val draw: Int,
    val lose: Int,
    val winRate: Double?,
)

data class SnapshotPlayer(val name: String, val union: String, val lastSeen: Long, val teams: List<SnapshotTeam>)

object SnapshotParser {
    fun parse(text: String): Pair<Long, Map<String, SnapshotPlayer>> {
        val root = JSONObject(text)
        if (!root.optBoolean("ok")) throw IllegalStateException(root.optJSONObject("error")?.optString("message") ?: "快照无效")
        val generatedAt = root.optLong("generatedAt")
        val playersJson = root.optJSONObject("players") ?: JSONObject()
        val players = buildMap {
            for (name in playersJson.keys()) {
                val node = playersJson.optJSONObject(name) ?: continue
                val teamsJson = node.optJSONArray("teams") ?: continue
                val teams = buildList {
                    for (i in 0 until teamsJson.length()) {
                        val team = teamsJson.optJSONObject(i) ?: continue
                        val heroesJson = team.optJSONArray("heroes") ?: continue
                        val heroes = buildList {
                            for (h in 0 until heroesJson.length()) {
                                val hero = heroesJson.optJSONObject(h) ?: continue
                                add(SnapshotHero(
                                    hero.optInt("id"), hero.optString("name"),
                                    hero.optInt("level"), hero.optInt("star")))
                            }
                        }
                        val skillsJson = team.optJSONArray("skills") ?: continue
                        val skills = buildList {
                            for (s in 0 until skillsJson.length()) {
                                val slot = skillsJson.optJSONArray(s) ?: continue
                                add((0 until slot.length()).map { slot.optString(it) })
                            }
                        }
                        if (heroes.size < 3) continue
                        add(SnapshotTeam(
                            heroes, skills, team.optInt("red"), team.optDouble("avgLevel", 0.0),
                            team.optInt("games"), team.optInt("win"), team.optInt("draw"),
                            team.optInt("lose"), if (team.isNull("winRate")) null else team.optDouble("winRate")))
                    }
                }
                players[name] = SnapshotPlayer(name, node.optString("union"), node.optLong("lastSeen"), teams)
            }
        }
        return generatedAt to players
    }
}
```

### `sync/SnapshotClient.kt`

```kotlin
package com.local.stzb.sync

import android.content.Context
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

/**
 * Pulls the whole "latest team snapshot" and keeps exactly one copy on disk.
 *
 * Design notes:
 *  - the server document is ~190 KB for 379 players, so pulling it whole a few times a day is
 *    cheaper than maintaining an incremental sync;
 *  - ETag is kept and replayed as If-None-Match, so an unchanged snapshot costs a 304 with no body;
 *  - the device token lives in SharedPreferences for now; move it to the Android Keystore when
 *    the auth flow is finished (the app already has that dependency for its own login).
 */
class SnapshotClient(
    private val baseUrl: HttpUrl,
    private val token: String,
    private val cacheDir: java.io.File,
    private val httpClient: OkHttpClient = OkHttpClient(),
) {
    private val snapshotFile get() = java.io.File(cacheDir, "snapshot.json")
    private val etagFile get() = java.io.File(cacheDir, "snapshot.etag")

    data class Result(val updated: Boolean, val generatedAt: Long, val players: Map<String, SnapshotPlayer>)

    /** Current local copy, or null when nothing has been downloaded yet. */
    fun loadLocal(): Pair<Long, Map<String, SnapshotPlayer>>? =
        runCatching { SnapshotParser.parse(snapshotFile.readText()) }.getOrNull()

    fun refresh(season: String = ""): Result {
        cacheDir.mkdirs()
        val url = baseUrl.newBuilder().addPathSegments("v1/mobile/snapshot")
            .apply { if (season.isNotEmpty()) addQueryParameter("season", season) }.build()
        val builder = Request.Builder().url(url).header("Authorization", "Bearer $token")
        val etag = runCatching { etagFile.readText().trim() }.getOrNull()
        if (!etag.isNullOrEmpty()) builder.header("If-None-Match", etag)
        httpClient.newCall(builder.build()).execute().use { response ->
            if (response.code == 304) {
                val local = loadLocal() ?: throw IllegalStateException("304 但本地没有缓存")
                return Result(false, local.first, local.second)
            }
            if (!response.isSuccessful) {
                val body = response.body?.string().orEmpty()
                val message = runCatching { JSONObject(body).optJSONObject("error")?.optString("message") }
                    .getOrNull() ?: "HTTP ${response.code}"
                throw IllegalStateException(message)
            }
            val text = response.body?.string() ?: throw IllegalStateException("空响应")
            val parsed = SnapshotParser.parse(text)
            snapshotFile.writeText(text)
            response.header("ETag")?.let { etagFile.writeText(it) }
            return Result(true, parsed.first, parsed.second)
        }
    }

    companion object {
        private val JSON = "application/json; charset=utf-8".toMediaType()

        /** Trade an invite code for a device token. Call once per device. */
        fun enroll(baseUrl: HttpUrl, code: String, deviceName: String,
                   httpClient: OkHttpClient = OkHttpClient()): Pair<String, String> {
            val body = JSONObject().put("code", code).put("deviceName", deviceName).toString()
            val request = Request.Builder()
                .url(baseUrl.newBuilder().addPathSegments("v1/gate/enroll").build())
                .post(body.toRequestBody(JSON)).build()
            httpClient.newCall(request).execute().use { response ->
                val text = response.body?.string().orEmpty()
                val json = JSONObject(text)
                if (!json.optBoolean("ok")) {
                    throw IllegalStateException(
                        json.optJSONObject("error")?.optString("message") ?: "邀请码无效")
                }
                return json.getString("deviceId") to json.getString("token")
            }
        }
    }
}
```

---

## 5. 落地步骤（在 Android Studio 里）

1. 改包名（第 2 节 ①），先编译通过、能装上
2. 加 `sync/SnapshotModels.kt` + `sync/SnapshotClient.kt`（上面代码）
3. **先不接 UI**，在 `StzbApplication.onCreate` 里加一行手动触发，确认能拉开快照、文件落盘：

```kotlin
// 临时验证用
val url = "http://39.106.188.50:8790/".toHttpUrlOrNull()!!
val (deviceId, token) = SnapshotClient.enroll(url, "<invite-code>", android.os.Build.MODEL)
val client = SnapshotClient(url, token, File(filesDir, "sync"))
val result = client.refresh()
Log.i("Snapshot", "updated=${result.updated} players=${result.players.size}")
```

4. 确认无误后，再把 `SnapshotCache` 接进 `BattlefieldOverlayService` 的数据源（第 2 节 ④）
5. 加定时刷新：`WorkManager` 每 6 小时，或悬浮窗打开时若 `generatedAt` 超过 N 小时就拉一次

---

## 6. 验收标准

- [ ] 错误邀请码 enroll → 明确提示（403 `INVITE_INVALID`）
- [ ] 正确邀请码 → 拿到 `stg_…` 令牌，重装 App 后仍能用（令牌持久化）
- [ ] 第一次拉快照 `updated=true`，再次拉 `updated=false`（304）
- [ ] 断网时 `refresh()` 抛异常，但 `loadLocal()` 仍能读到上一份
- [ ] 悬浮窗显示敌方队伍时，`heroes/advance/winRate` 来自快照而不是"武将未匹配"
- [ ] 服务端吊销该设备后，下一次拉取返回 401 并提示"令牌已停用"

---

## 7. 已知缺口（会直接影响体验）

1. **快照里的战法只在"该队最近一场"里有值**；如果那场是残局，战法可能不全。
2. **`winRate` 为 null** 表示这队没有完整 3 将的对局样本，UI 要显示"暂无"而不是 0%。
3. **快照只含 3 支队伍/人**（`MOBILE_TEAMS_PER_PLAYER`），一个玩家可能有更多队。
4. 服务端目前没有按赛季过滤的真实数据（回放时 `season` 为空），上线后需要客户端上报带 `season`。
