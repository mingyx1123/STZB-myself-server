"""Recent mainstream-lineup and matchup analysis for the web and Excel export.

This is intentionally evidence-first. A lineup becomes mainstream when its number of complete
observations is at least the mean across all observed lineup families in the selected window.
Counter suggestions combine direct matchup results with a small prior from the candidate's overall
record; sparse suggestions remain visible but are labelled low confidence.
"""

import collections
import math
import time

from . import results, skills, snapshot, store
from .parser.names import canonical_hero_id, hero_identity


SLOT_NAMES = ("大营", "中军", "前锋")
TROOP_NAMES = {1: "弓", 2: "步", 3: "骑"}


def _family_key(heroes):
    return ",".join(str(canonical_hero_id(hero["id"])) for hero in heroes[:3])


def _hero_display(heroes):
    output = []
    for index, hero in enumerate(heroes[:3]):
        identity = hero_identity(hero["id"])
        output.append({
            "slot": SLOT_NAMES[index],
            "id": int(hero["id"] or 0),
            "canonicalId": int(identity.get("canonicalId") or hero["id"] or 0),
            "name": hero["name"] or "",
            "star": int(hero.get("star") or 0),
            "troopType": int(identity.get("troopType") or 0),
        })
    return output


def _troop_category(heroes):
    kinds = [int(hero.get("troopType") or 0) for hero in heroes]
    known = {kind for kind in kinds if kind in TROOP_NAMES}
    if len(known) != len(set(kinds)) or not known:
        return "未知"
    if known == {1}:
        return "弓兵"
    if known == {2}:
        return "步兵"
    if known == {3}:
        return "骑兵"
    if known == {1, 2}:
        return "步弓"
    if known == {2, 3}:
        return "骑步"
    if known == {1, 3}:
        return "骑弓"
    if known == {1, 2, 3}:
        return "步弓骑"
    return "未知"


def _skill_names(slots):
    result_slots = []
    for slot in (slots or [])[:3]:
        result_slots.append([str(item.get("name") or "") for item in slot if item.get("name")])
    while len(result_slots) < 3:
        result_slots.append([])
    return result_slots


def _new_lineup():
    return {
        "observations": 0,
        "players": set(),
        "win": 0,
        "draw": 0,
        "lose": 0,
        "redTotal": 0,
        "lastUse": 0,
        "heroes": [],
        "categories": collections.Counter(),
        "skillVersions": collections.Counter(),
        "skillDisplays": {},
    }


def _observe_lineup(groups, key, player, heroes, slots, outcome, when):
    entry = groups[key]
    display = _hero_display(heroes)
    skill_display = _skill_names(slots)
    skill_key = "|".join("/".join(slot) for slot in skill_display)
    entry["observations"] += 1
    if player:
        entry["players"].add(player)
    entry[outcome] += 1
    entry["redTotal"] += sum(int(hero.get("star") or 0) for hero in heroes[:3])
    entry["categories"][_troop_category(display)] += 1
    entry["skillVersions"][skill_key] += 1
    entry["skillDisplays"][skill_key] = skill_display
    if int(when or 0) >= entry["lastUse"]:
        entry["lastUse"] = int(when or 0)
        entry["heroes"] = display


def _match_record():
    return {"win": 0, "draw": 0, "lose": 0, "games": 0}


def _confidence(games):
    if games >= 10:
        return "高"
    if games >= 5:
        return "中"
    return "低"


def _relation(score_rate):
    if score_rate >= 0.65:
        return "大优"
    if score_rate >= 0.55:
        return "小优"
    if score_rate > 0.45:
        return "均势"
    if score_rate > 0.35:
        return "小劣"
    return "大劣"


def _rating(index, count):
    percentile = index / max(count, 1)
    if percentile < 0.15:
        return "S"
    if percentile < 0.45:
        return "A"
    if percentile < 0.80:
        return "B"
    return "C"


def _mechanism_note(candidate, target, matchup):
    skills_text = "、".join(candidate.get("commonSkillsFlat", [])[:6]) or "战法样本不足"
    return (
        "实战%d场，候选方%d胜%d平%d负；兵种构成为%s对%s；候选常见战法：%s。"
        "这是统计与配置特征的初判，具体克制链仍需更多战报或人工复核。"
        % (matchup["games"], matchup["win"], matchup["draw"], matchup["lose"],
           candidate["troopCategory"], target["troopCategory"], skills_text)
    )


def analyze(conn, season=None, days=14):
    """Return mainstream lineups and directional counter suggestions for a recent window.

    ``days=0`` means all reports in the selected season. The clock is anchored to the newest battle
    in that season, so archived databases still produce a useful recent window.
    """
    try:
        days = max(0, min(3650, int(days)))
    except (TypeError, ValueError):
        days = 14
    season = snapshot.resolve_season(conn, season)
    all_rows = store.battle_rows(conn, season)
    newest_at = int(all_rows[0]["time"] or 0) if all_rows else 0
    cutoff = newest_at - days * 86400 if newest_at and days else 0
    rows = [row for row in all_rows if int(row["time"] or 0) >= cutoff]
    heroes_by_battle = store.hero_rows(conn, season)

    groups = collections.defaultdict(_new_lineup)
    matchups = collections.defaultdict(_match_record)
    usable_battles = 0

    for battle in rows:
        sides = heroes_by_battle.get(battle["battle_id"]) or {}
        attacker = (sides.get("atk") or [])[:3]
        defender = (sides.get("def") or [])[:3]
        atk_slots, def_slots = skills.split_sides(battle["all_skill_info"])
        side_data = {}
        for side, player, heroes, slots in (
                ("atk", battle["atk_name"], attacker, atk_slots),
                ("def", battle["def_name"], defender, def_slots)):
            if len(heroes) < 3:
                continue
            key = _family_key(heroes)
            verdict = results.outcome(side, battle["result"])
            _observe_lineup(groups, key, player or "", heroes, slots, verdict, battle["time"])
            side_data[side] = (key, verdict)

        if "atk" not in side_data or "def" not in side_data:
            continue
        usable_battles += 1
        atk_key, atk_result = side_data["atk"]
        def_key, def_result = side_data["def"]
        if atk_key == def_key:
            continue
        for own_key, opponent_key, verdict in (
                (atk_key, def_key, atk_result), (def_key, atk_key, def_result)):
            record = matchups[(own_key, opponent_key)]
            record[verdict] += 1
            record["games"] += 1

    total_observations = sum(group["observations"] for group in groups.values())
    mean_observations = total_observations / len(groups) if groups else 0.0
    threshold_count = int(math.ceil(mean_observations)) if groups else 0
    mainstream_keys = {
        key for key, group in groups.items() if group["observations"] >= threshold_count
    }
    max_observations = max((groups[key]["observations"] for key in mainstream_keys), default=1)

    prepared = {}
    for key in mainstream_keys:
        group = groups[key]
        observations = group["observations"]
        latest_skill_key = max(
            group["skillVersions"], key=lambda item: group["skillVersions"][item], default=""
        )
        common_skills = group["skillDisplays"].get(latest_skill_key, [[], [], []])
        flat_skills = []
        for slot in common_skills:
            for name in slot:
                if name not in flat_skills:
                    flat_skills.append(name)
        raw_score_rate = (group["win"] + group["draw"] * 0.5) / observations if observations else 0.0
        # Ten neutral pseudo-games stop a 1-0 or 2-0 lineup from outranking a heavily observed team.
        evidence_score_rate = (group["win"] + group["draw"] * 0.5 + 5) / (observations + 10)
        win_rate = group["win"] / observations * 100 if observations else 0.0
        popularity = observations / max_observations
        strength_score = (evidence_score_rate * 0.6 + popularity * 0.4) * 100
        category = group["categories"].most_common(1)[0][0] if group["categories"] else "未知"
        prepared[key] = {
            "familyKey": key,
            "nickname": "",
            "heroes": group["heroes"],
            "heroNames": [hero["name"] for hero in group["heroes"]],
            "troopCategory": category,
            "observations": observations,
            "playerCount": len(group["players"]),
            "win": group["win"],
            "draw": group["draw"],
            "lose": group["lose"],
            "winRate": round(win_rate, 1),
            "scoreRate": round(raw_score_rate * 100, 1),
            "adjustedScoreRate": round(evidence_score_rate * 100, 1),
            "usageShare": round(observations / total_observations * 100, 1)
                if total_observations else 0.0,
            "averageRed": round(group["redTotal"] / observations, 1) if observations else 0.0,
            "lastUse": group["lastUse"],
            "commonSkills": common_skills,
            "commonSkillsFlat": flat_skills,
            "strengthScore": round(strength_score, 1),
            "counters": [],
        }

    ranked = sorted(
        prepared.values(),
        key=lambda item: (-item["strengthScore"], -item["observations"], item["familyKey"]),
    )
    for index, item in enumerate(ranked):
        item["rank"] = index + 1
        item["rating"] = _rating(index, len(ranked))

    for target in ranked:
        suggestions = []
        for candidate in ranked:
            if candidate["familyKey"] == target["familyKey"]:
                continue
            direct = matchups.get((candidate["familyKey"], target["familyKey"]))
            if not direct or not direct["games"]:
                continue
            direct_score = (direct["win"] + direct["draw"] * 0.5) / direct["games"]
            prior_score = candidate["adjustedScoreRate"] / 100
            adjusted = (direct_score * direct["games"] + prior_score * 3) / (direct["games"] + 3)
            suggestion = {
                "familyKey": candidate["familyKey"],
                "heroNames": candidate["heroNames"],
                "troopCategory": candidate["troopCategory"],
                "games": direct["games"],
                "win": direct["win"],
                "draw": direct["draw"],
                "lose": direct["lose"],
                "directScoreRate": round(direct_score * 100, 1),
                "adjustedScoreRate": round(adjusted * 100, 1),
                "relation": _relation(direct_score),
                "confidence": _confidence(direct["games"]),
                "isCounter": direct["games"] >= 3 and direct_score >= 0.55,
            }
            suggestion["basis"] = _mechanism_note(candidate, target, direct)
            suggestions.append(suggestion)
        suggestions.sort(
            key=lambda item: (-int(item["isCounter"]), -item["adjustedScoreRate"],
                              -item["games"], item["familyKey"])
        )
        target["counters"] = suggestions[:3]
        target["recommendedCounter"] = next(
            (item for item in suggestions if item["isCounter"]), None
        )

    return {
        "ok": True,
        "generatedAt": int(time.time()),
        "season": season or "",
        "days": days,
        "newestAt": newest_at,
        "cutoffAt": cutoff,
        "battleCount": len(rows),
        "usableBattleCount": usable_battles,
        "observedLineupCount": len(groups),
        "totalObservations": total_observations,
        "meanObservations": round(mean_observations, 2),
        "thresholdMethod": "mean",
        "thresholdCount": threshold_count,
        "mainstreamCount": len(ranked),
        "lineups": ranked,
    }


def _time_text(timestamp):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(int(timestamp))) if timestamp else ""


def _lineup_text(item):
    return " / ".join(item.get("heroNames") or [])


def _counter_text(counter):
    return " / ".join((counter or {}).get("heroNames") or [])


def to_xlsx(report):
    """Render one report as an XLSX workbook containing simple, detailed and matchup sheets."""
    from . import xlsx

    period = "全赛季" if not report["days"] else "最近%d天" % report["days"]
    notes = [
        ["项目", "内容"],
        ["统计赛季", report["season"]],
        ["统计窗口", period],
        ["最近战报时间", _time_text(report["newestAt"])],
        ["窗口起点", _time_text(report["cutoffAt"]) if report["cutoffAt"] else "赛季开始"],
        ["主流标准", "完整阵容出现次数不低于所有阵容的平均数"],
        ["平均次数", report["meanObservations"]],
        ["入选次数线", report["thresholdCount"]],
        ["评级口径", "综合分=60%校准实战得分率+40%相对热度；实战得分率先加入10场50%的中性先验，避免1~2场全胜虚高；S/A/B/C按入选阵容相对排名划分"],
        ["对局评价", "候选对目标得分率：≥65%大优，55%~65%小优，45%~55%均势，35%~45%小劣，其余大劣"],
        ["置信度", "直接交手≥10场为高，5~9场为中，少于5场为低"],
        ["重要提醒", "克制推荐要求直接交手至少3场且得分率≥55%；少于5场仍属低置信度，请结合人工经验复核"],
        ["阵容俗称", "第一版留空，便于人工填写"],
    ]

    simple = [[
        "排名", "兵种", "阵容俗称", "主流阵容（大营/中军/前锋）", "评价", "出现次数",
        "使用玩家", "胜率", "推荐克制阵容", "对局评价", "样本数", "置信度",
    ]]
    detailed = [[
        "排名", "兵种", "阵容俗称", "大营", "中军", "前锋", "评价", "综合分",
        "出现次数", "使用占比%", "使用玩家", "胜", "平", "负", "胜率%", "得分率%",
        "平均红度", "常见战法（大营）", "常见战法（中军）", "常见战法（前锋）",
        "最近出现", "阵容识别键", "推荐克制阵容", "克制评价", "克制置信度", "克制依据",
    ]]
    counter_rows = [[
        "目标兵种", "目标俗称", "目标阵容", "候选兵种", "候选俗称", "候选阵容",
        "直接交手", "候选胜", "平", "候选负", "直接得分率%", "校准得分率%",
        "对局评价", "置信度", "是否推荐", "统计与机制初判",
    ]]

    for item in report["lineups"]:
        counter = item.get("recommendedCounter")
        simple.append([
            item["rank"], item["troopCategory"], "", _lineup_text(item), item["rating"],
            item["observations"], item["playerCount"], item["winRate"],
            _counter_text(counter) if counter else "暂无可靠推荐",
            counter["relation"] if counter else "样本不足",
            counter["games"] if counter else 0,
            counter["confidence"] if counter else "-",
        ])
        hero_names = item["heroNames"] + ["", "", ""]
        skill_slots = item.get("commonSkills") or [[], [], []]
        skill_slots = skill_slots + [[], [], []]
        detailed.append([
            item["rank"], item["troopCategory"], "", hero_names[0], hero_names[1], hero_names[2],
            item["rating"], item["strengthScore"], item["observations"], item["usageShare"],
            item["playerCount"], item["win"], item["draw"], item["lose"], item["winRate"],
            item["scoreRate"], item["averageRed"], " / ".join(skill_slots[0]),
            " / ".join(skill_slots[1]), " / ".join(skill_slots[2]), _time_text(item["lastUse"]),
            item["familyKey"], _counter_text(counter) if counter else "暂无可靠推荐",
            counter["relation"] if counter else "样本不足",
            counter["confidence"] if counter else "-", counter["basis"] if counter else "",
        ])
        for candidate in item.get("counters") or []:
            counter_rows.append([
                item["troopCategory"], "", _lineup_text(item), candidate["troopCategory"], "",
                _counter_text(candidate), candidate["games"], candidate["win"], candidate["draw"],
                candidate["lose"], candidate["directScoreRate"], candidate["adjustedScoreRate"],
                candidate["relation"], candidate["confidence"], "是" if candidate["isCounter"] else "否",
                candidate["basis"],
            ])

    return xlsx.workbook([
        ("说明", notes, [18, 88]),
        ("简单版", simple, [8, 10, 16, 34, 8, 10, 10, 10, 34, 10, 9, 9]),
        ("详细版", detailed, [8, 10, 16, 16, 16, 16, 8, 10, 10, 12, 10, 8, 8, 8, 10, 10,
                            10, 28, 28, 28, 18, 34, 34, 10, 10, 76]),
        ("克制明细", counter_rows, [10, 16, 34, 10, 16, 34, 10, 9, 8, 9, 12, 12, 10, 10, 10, 76]),
    ])
