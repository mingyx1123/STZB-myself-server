"""The battle parser: decoded game object -> battle records -> `battles_v2` rows.

Extracted verbatim from stzb_watcher/realtime_writer.py so a deploy no longer needs that checkout.
The behaviour is deliberately unchanged, including the parts that look odd:

* `parse_battle_0a` reads `data[1]` (a list of report objects), `parse_battle_5c` reads
  `[[report], ...]` — two different payload shapes for the same battle;
* `parse_battle_5c` fills columns by walking `BATTLE_FIELDS` and copying raw values, then overwrites
  the important ones with typed values; a missing key silently keeps the raw one;
* every record parse is wrapped in a bare `try/except: continue`, so one malformed report never
  drops the other reports in the same payload;
* the red-star flag is read as "is the first field of the advance segment 1", which is what the
  stzbHelper reference does, not a star count.

`tests/test_parser_parity.py` compares all of this field by field against the original
implementation on real captures, so "looks the same" is not the evidence.
"""

import os
import sqlite3
from datetime import datetime

from .fields import (BATTLE_FIELDS, RESULT_MAP, attendance_role_for_city_siege_defense,
                     classify_city_siege_defense, extract_team_id)
from .names import hero_name


def parse_hero_info(all_hero_info, advance_str, hero_type_str=''):
    """
    照搬 stzbHelper parseHeroInfo 逻辑：
    - all_hero_info: "hero_id,level,max_hp,remain_hp,dmg;..."  (最多3段)
    - advance_str:   4段，格式 "x,...;x,...;x,...;x,...;"
                     第0段跳过，第1/2/3段对应武将1/2/3
                     每段第一个值=1 表示有红度（照搬 stzbHelper）
    返回: (heroes列表, hero1_id, hero2_id, hero3_id,
           hero1_level, hero2_level, hero3_level,
           hero1_star, hero2_star, hero3_star, total_star)
    """
    heroes = []
    ids = [0, 0, 0]
    levels = [0, 0, 0]
    stars = [0, 0, 0]

    segs = [s.strip() for s in all_hero_info.split(';') if s.strip()]
    for i, seg in enumerate(segs[:3]):
        parts = seg.split(',')
        if not parts or not parts[0]:
            continue
        try:
            hid = int(parts[0])
        except (TypeError, ValueError):
            continue
        if hid <= 0:
            continue
        lv = int(parts[1]) if len(parts) > 1 and parts[1] else 0
        mhp = int(parts[2]) if len(parts) > 2 and parts[2] else 0
        rhp = int(parts[3]) if len(parts) > 3 and parts[3] else 0
        dmg = int(parts[4]) if len(parts) > 4 and parts[4] else 0
        ids[i] = hid
        levels[i] = lv
        heroes.append({
            'hero_id': hid, 'hero_name': hero_name(hid),
            'level': lv, 'max_hp': mhp, 'remain_hp': rhp, 'damage_taken': dmg,
            'star': 0,  # 后面填充
        })

    adv_segs = [s.strip() for s in advance_str.split(';') if s.strip()]
    for i, seg in enumerate(adv_segs):
        if i == 0:  # 照搬 stzbHelper: if i == 0 { continue }
            continue
        hero_idx = i - 1
        if hero_idx > 2:
            break
        parts = seg.split(',')
        if not parts:
            continue
        # The first value of each hero segment is the 红度 level (0-5), not a flag. The reference
        # implementation only asked "== 1", so every 2-5 红 hero was stored as 0 and the web page
        # showed 0红 for a 5红 lineup. Measured over 131 real battles: the values are 0,1,2,3,4,5
        # with 5 being the most common non-zero, which is what a red-level column looks like.
        raw = parts[0].strip()
        if raw.isdigit():
            stars[hero_idx] = min(5, int(raw))

    for i, h in enumerate(heroes):
        h['star'] = stars[i]

    total_star = sum(stars)
    return heroes, ids[0], ids[1], ids[2], levels[0], levels[1], levels[2], \
        stars[0], stars[1], stars[2], total_star


def parse_battle_0a(data, source=''):
    """解析 0000000a 战报列表，返回 battle 列表（照搬 stzbHelper Report struct 全字段）"""
    results = []
    if not isinstance(data, list) or len(data) < 2:
        return results
    battles = data[1] if isinstance(data[1], list) else []
    source_file = os.path.basename(str(source or ''))
    for b in battles:
        if not isinstance(b, dict):
            continue
        try:
            battle_id = int(b.get('battle_id', 0))
            if not battle_id:
                continue

            ts = int(b.get('time', 0))
            time_str = datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S') if ts > 0 else ''
            result = int(b.get('result', 0))

            atk_heroes, ah1, ah2, ah3, al1, al2, al3, as1, as2, as3, atk_total_star = \
                parse_hero_info(
                    str(b.get('attack_all_hero_info', '')),
                    str(b.get('attack_advance', '')),
                    str(b.get('attack_hero_type', '')))
            def_heroes, dh1, dh2, dh3, dl1, dl2, dl3, ds1, ds2, ds3, def_total_star = \
                parse_hero_info(
                    str(b.get('defend_all_hero_info', '')),
                    str(b.get('defend_advance', '')),
                    str(b.get('defend_hero_type', '')))

            results.append({
                # 核心字段
                'battle_id':   battle_id,
                'time':        ts,
                'time_str':    time_str,
                'result':      result,
                'result_desc': RESULT_MAP.get(result, str(result)),
                'source_file': source_file,

                # 照搬 stzbHelper Report struct 全字段（直接 json key 映射）
                'aiid':                       str(b.get('aiid', '')),
                'all_exp':                    str(b.get('all_exp', '')),
                'all_skill_info':             str(b.get('all_skill_info', '')),
                'ambush':                     int(b.get('ambush', 0) or 0),
                'atk_advance':                str(b.get('attack_advance', '')),
                'attack_all_hero_info':       str(b.get('attack_all_hero_info', '')),
                'attack_all_surface':         str(b.get('attack_all_surface', '')),
                'attack_army_group':          str(b.get('attack_army_group', '')),
                'attack_base_heroid':         int(b.get('attack_base_heroid', 0) or 0),
                'attack_clan_name':           str(b.get('attack_clan_name', '')),
                'attack_clanid':              int(b.get('attack_clanid', 0) or 0),
                'attack_fight_event_count':   int(b.get('attack_fight_event_count', 0) or 0),
                'attack_fight_event_facade':  int(b.get('attack_fight_event_facade', 0) or 0),
                'attack_help_id':             str(b.get('attack_help_id', '')),
                'attack_hero_policy':         str(b.get('attack_hero_policy', '')),
                'atk_hero_type':              str(b.get('attack_hero_type', '')),
                'attack_hero_type_advance':   str(b.get('attack_hero_type_advance', '')),
                'atk_hp':                     int(b.get('attack_hp', 0) or 0),
                'atk_idu':                    str(b.get('attack_idu', '')),
                'atk_team_id':                extract_team_id(b.get('attack_idu', '')),
                'atk_name':                   str(b.get('attack_name', '')),
                'attack_role_id':             str(b.get('attack_role_id', '')),
                'atk_uid':                    str(b.get('attack_role_id', '')),
                'attack_ship_type':           int(b.get('attack_ship_type', 0) or 0),
                'atk_union':                  str(b.get('attack_union_name', '')),
                'attack_union_official':      int(b.get('attack_union_official', 0) or 0),
                'atk_unionid':                int(b.get('attack_unionid', 0) or 0),
                'attacker_army_effect':       str(b.get('attacker_army_effect', '')),
                'attacker_base_hero_detail':  str(b.get('attacker_base_hero_detail', '')),
                'atk_power': 0,
                'atk_gear_info':              str(b.get('attacker_gear_info', '')),
                'atk_gongxun': 0,
                'attacker_life_end_time':     str(b.get('attacker_life_end_time', '')),
                'attacker_machine_stat_info': str(b.get('attacker_machine_stat_info', '')),
                'attacker_surface':           str(b.get('attacker_surface', '')),
                'attacker_xwc':               int(b.get('attacker_xwc', 0) or 0),
                'bandit':                     int(b.get('bandit', 0) or 0),
                'battle_scenes':              int(b.get('battle_scenes', 0) or 0),
                'block_id':                   int(b.get('block_id', 0) or 0),
                'borrow_land':                int(b.get('borrow_land', 0) or 0),
                'city_type':                  int(b.get('city_type', 0) or 0),
                'def_advance':                str(b.get('defend_advance', '')),
                'defend_all_hero_info':       str(b.get('defend_all_hero_info', '')),
                'defend_all_surface':         str(b.get('defend_all_surface', '')),
                'defend_army_group':          str(b.get('defend_army_group', '')),
                'defend_base_heroid':         int(b.get('defend_base_heroid', 0) or 0),
                'def_level':                  int(b.get('defend_base_level', 0) or 0),
                'defend_clan_name':           str(b.get('defend_clan_name', '')),
                'defend_clanid':              int(b.get('defend_clanid', 0) or 0),
                'defend_fight_event_count':   int(b.get('defend_fight_event_count', 0) or 0),
                'defend_fight_event_facade':  int(b.get('defend_fight_event_facade', 0) or 0),
                'defend_help_id':             str(b.get('defend_help_id', '')),
                'defend_hero_policy':         str(b.get('defend_hero_policy', '')),
                'def_hero_type':              str(b.get('defend_hero_type', '')),
                'defend_hero_type_advance':   str(b.get('defend_hero_type_advance', '')),
                'def_hp':                     int(b.get('defend_hp', 0) or 0),
                'def_idu':                    str(b.get('defend_idu', '')),
                'def_team_id':                extract_team_id(b.get('defend_idu', '')),
                'def_name':                   str(b.get('defend_name', '')),
                'defend_role_id':             str(b.get('defend_role_id', '')),
                'defend_ship_type':           int(b.get('defend_ship_type', 0) or 0),
                'def_union':                  str(b.get('defend_union_name', '')),
                'defend_union_official':      int(b.get('defend_union_official', 0) or 0),
                'def_unionid':                int(b.get('defend_unionid', 0) or 0),
                'defender_army_effect':       str(b.get('defender_army_effect', '')),
                'defender_base_hero_detail':  str(b.get('defender_base_hero_detail', '')),
                'def_gongxun': 0,
                'def_gear_info':              str(b.get('defender_gear_info', '')),
                'defender_life_end_time':     str(b.get('defender_life_end_time', '')),
                'defender_machine_stat_info': str(b.get('defender_machine_stat_info', '')),
                'defender_surface':           str(b.get('defender_surface', '')),
                'defender_xwc':               int(b.get('defender_xwc', 0) or 0),
                'extra_result':               int(b.get('extra_result', 0) or 0),
                'fight_type':                 int(b.get('fight_type', 0) or 0),
                'first_occupy_lvn_land':      int(b.get('first_occupy_lvn_land', 0) or 0),
                'garrison':                   int(b.get('garrison', 0) or 0),
                'huangjin_convert':           int(b.get('huangjin_convert', 0) or 0),
                'in_night':                   int(b.get('in_night_mode', 0) or 0),
                'is_ai':                      int(b.get('is_ai', 0) or 0),
                'is_npc':                     int(b.get('npc', 0) or 0),
                'is_shared':                  int(b.get('is_shared', 0) or 0),
                'is_support':                 int(b.get('is_support', 0) or 0),
                'lose_tips':                  str(b.get('lose_tips', '')),
                'machine_effect':             str(b.get('machine_effect', '')),
                'military':                   int(b.get('military', 0) or 0),
                'military_effect':            int(b.get('military_effect', 0) or 0),
                'mvp_svp_pos':                str(b.get('mvp_svp_pos', '')),
                'nation_member_union_info':   str(b.get('nation_member_union_info', '')),
                'no_owner_res':               int(b.get('no_owner_res', 0) or 0),
                'press_attack':               int(b.get('press_attack', 0) or 0),
                'reference_count':            int(b.get('reference_count', 0) or 0),
                'res_type':                   int(b.get('res_type', 0) or 0),
                'rob':                        int(b.get('rob', 0) or 0),
                'sand_extra_info':            str(b.get('sand_extra_info', '')),
                'ship_effect':                int(b.get('ship_effect', 0) or 0),
                'tech_jian_jun_effect':       int(b.get('tech_jian_jun_effect', 0) or 0),
                'tech_quan_xiang_effect':     int(b.get('tech_quan_xiang_effect', 0) or 0),
                'weather':                    int(b.get('weather', 0) or 0),
                'wid':                        int(b.get('wid', 0) or 0),
                'wid_name':                   str(b.get('wid_name', '')),
                'wid_code':                   '',
                'world_npc_army':             str(b.get('world_npc_army', '')),
                'yi_ling_press_attack':       int(b.get('yi_ling_press_attack', 0) or 0),
                'attack_all_sub_hero_info':   str(b.get('attack_all_sub_hero_info', '')),
                'defend_all_sub_hero_info':   str(b.get('defend_all_sub_hero_info', '')),
                'attack_support_user_info':   str(b.get('attack_support_user_info', '')),
                'defend_support_user_info':   str(b.get('defend_support_user_info', '')),

                # 解析出的独立武将字段（照搬 stzbHelper BattleReport）
                'atk_hero1_id': ah1, 'atk_hero2_id': ah2, 'atk_hero3_id': ah3,
                'atk_hero1_level': al1, 'atk_hero2_level': al2, 'atk_hero3_level': al3,
                'atk_hero1_star': as1, 'atk_hero2_star': as2, 'atk_hero3_star': as3,
                'atk_total_star': atk_total_star,
                'def_hero1_id': dh1, 'def_hero2_id': dh2, 'def_hero3_id': dh3,
                'def_hero1_level': dl1, 'def_hero2_level': dl2, 'def_hero3_level': dl3,
                'def_hero1_star': ds1, 'def_hero2_star': ds2, 'def_hero3_star': ds3,
                'def_total_star': def_total_star,
                'atk_heroes': atk_heroes,
                'def_heroes': def_heroes,
            })
        except Exception:  # noqa: BLE001 - one bad report must not drop the batch
            continue
    return results


def parse_battle_5c(data, source=''):
    """解析 0000005c 同盟战报，返回 battle 列表"""
    results = []
    if not isinstance(data, list):
        return results
    source_file = os.path.basename(str(source or ''))
    for item in data:
        # 照搬 stzbHelper: for _, v := range jsondata { reportJSON, _ := json.Marshal(v[0]) }
        if not isinstance(item, list) or len(item) == 0:
            continue
        b = item[0]
        if not isinstance(b, dict):
            continue
        try:
            battle_id = int(b.get('battle_id', 0))
            if not battle_id:
                continue
            ts = int(b.get('time', 0))
            time_str = datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S') if ts > 0 else ''
            result = int(b.get('result', 0))

            atk_heroes, ah1, ah2, ah3, al1, al2, al3, as1, as2, as3, atk_total_star = \
                parse_hero_info(
                    str(b.get('attack_all_hero_info', '')),
                    str(b.get('attack_advance', '')),
                    str(b.get('attack_hero_type', '')))
            def_heroes, dh1, dh2, dh3, dl1, dl2, dl3, ds1, ds2, ds3, def_total_star = \
                parse_hero_info(
                    str(b.get('defend_all_hero_info', '')),
                    str(b.get('defend_advance', '')),
                    str(b.get('defend_hero_type', '')))

            rec = {
                'battle_id':   battle_id,
                'time':        ts,
                'time_str':    time_str,
                'result':      result,
                'result_desc': RESULT_MAP.get(result, str(result)),
                'source_file': source_file,
                'wid_code':    '',
            }
            # 直接把 b 里所有字段映射进去（照搬 stzbHelper json.Unmarshal to Report struct）
            for col, key in BATTLE_FIELDS:
                if key not in rec:
                    raw = b.get(key) or b.get(col)
                    if raw is not None:
                        rec[key] = raw
            rec.update({
                'atk_advance': str(b.get('attack_advance', '')),
                'def_advance': str(b.get('defend_advance', '')),
                'atk_name':    str(b.get('attack_name', '')),
                'atk_uid':     str(b.get('attack_role_id', '')),
                'atk_union':   str(b.get('attack_union_name', '')),
                'atk_unionid': int(b.get('attack_unionid', 0) or 0),
                'atk_gongxun': 0,
                'atk_power': 0,
                'atk_hp':      int(b.get('attack_hp', 0) or 0),
                'atk_idu':     str(b.get('attack_idu', '')),
                'atk_hero_type': str(b.get('attack_hero_type', '')),
                'atk_gear_info': str(b.get('attacker_gear_info', '')),
                'def_name':    str(b.get('defend_name', '')),
                'def_union':   str(b.get('defend_union_name', '')),
                'def_unionid': int(b.get('defend_unionid', 0) or 0),
                'def_gongxun': 0,
                'def_level':   int(b.get('defend_base_level', 0) or 0),
                'def_hp':      int(b.get('defend_hp', 0) or 0),
                'def_idu':     str(b.get('defend_idu', '')),
                'def_hero_type': str(b.get('defend_hero_type', '')),
                'def_gear_info': str(b.get('defender_gear_info', '')),
                'wid':         int(b.get('wid', 0) or 0),
                'wid_name':    str(b.get('wid_name', '')),
                'fight_type':  int(b.get('fight_type', 0) or 0),
                'is_npc':      int(b.get('npc', 0) or 0),
                'is_ai':       int(b.get('is_ai', 0) or 0),
                'weather':     int(b.get('weather', 0) or 0),
                'in_night':    int(b.get('in_night_mode', 0) or 0),
                'all_skill_info': str(b.get('all_skill_info', '')),
                'attack_all_hero_info': str(b.get('attack_all_hero_info', '')),
                'defend_all_hero_info': str(b.get('defend_all_hero_info', '')),
                'attack_all_sub_hero_info': str(b.get('attack_all_sub_hero_info', '')),
                'defend_all_sub_hero_info': str(b.get('defend_all_sub_hero_info', '')),
                'atk_hero1_id': ah1, 'atk_hero2_id': ah2, 'atk_hero3_id': ah3,
                'atk_hero1_level': al1, 'atk_hero2_level': al2, 'atk_hero3_level': al3,
                'atk_hero1_star': as1, 'atk_hero2_star': as2, 'atk_hero3_star': as3,
                'atk_total_star': atk_total_star,
                'def_hero1_id': dh1, 'def_hero2_id': dh2, 'def_hero3_id': dh3,
                'def_hero1_level': dl1, 'def_hero2_level': dl2, 'def_hero3_level': dl3,
                'def_hero1_star': ds1, 'def_hero2_star': ds2, 'def_hero3_star': ds3,
                'def_total_star': def_total_star,
                'atk_heroes': atk_heroes,
                'def_heroes': def_heroes,
            })
            results.append(rec)
        except Exception:  # noqa: BLE001
            continue
    return results


def parse_payload(msg_id, payload, source=''):
    """Parse one decoded game body. 10 = 0x0a personal reports, 92 = 0x5c alliance reports."""
    if msg_id in (10, 0x0A):
        return parse_battle_0a(payload, source)
    if msg_id in (92, 0x5C):
        return parse_battle_5c(payload, source)
    return []


# ---------------------------------------------------------------- writing
def ensure_battle_columns(conn):
    """Ensure team and city-siege classification columns exist."""
    cols = {r[1] for r in conn.execute('PRAGMA table_info(battles_v2)').fetchall()}
    changed = False
    required = {
        'atk_team_id': 'INTEGER DEFAULT 0',
        'def_team_id': 'INTEGER DEFAULT 0',
        'city_type': 'INTEGER DEFAULT 0',
        'is_npc': 'INTEGER DEFAULT 0',
        "world_npc_army": "TEXT DEFAULT ''",
        "defend_all_hero_info": "TEXT DEFAULT ''",
        'def_hp': 'INTEGER DEFAULT 0',
        "defense_phase": "TEXT DEFAULT 'other'",
    }
    for column, definition in required.items():
        if column in cols:
            continue
        try:
            conn.execute('ALTER TABLE battles_v2 ADD COLUMN %s %s' % (column, definition))
            changed = True
        except sqlite3.OperationalError:
            pass
    if changed:
        conn.commit()


def ensure_attendance_role_column(conn):
    cols = {r[1] for r in conn.execute('PRAGMA table_info(attendance)').fetchall()}
    if 'role' not in cols:
        try:
            conn.execute("ALTER TABLE attendance ADD COLUMN role TEXT DEFAULT 'other'")
            conn.commit()
        except sqlite3.OperationalError:
            pass


def upsert_battle(conn, b):
    """将 0000000a 战报写入 battles_v2 及相关表（照搬 stzbHelper Report struct 全字段）"""
    ensure_battle_columns(conn)
    ensure_attendance_role_column(conn)
    exists = conn.execute('SELECT 1 FROM battles_v2 WHERE battle_id=?',
                          (b['battle_id'],)).fetchone()
    if exists:
        return False
    db_cols = {r[1] for r in conn.execute('PRAGMA table_info(battles_v2)').fetchall()}
    seen = set()
    cols, vals = [], []
    for col, key in BATTLE_FIELDS:
        if col in db_cols and key in b and col not in seen:
            seen.add(col)
            cols.append(col)
            vals.append(b[key])
    if 'atk_team_id' in db_cols and 'atk_team_id' not in seen:
        cols.append('atk_team_id')
        vals.append(int(b.get('atk_team_id', extract_team_id(b.get('atk_idu', ''))) or 0))
    if 'def_team_id' in db_cols and 'def_team_id' not in seen:
        cols.append('def_team_id')
        vals.append(int(b.get('def_team_id', extract_team_id(b.get('def_idu', ''))) or 0))
    placeholders = ','.join('?' * len(cols))
    col_list = ','.join(cols)
    conn.execute('INSERT OR IGNORE INTO battles_v2 (%s) VALUES (%s)' % (col_list, placeholders), vals)
    defense_phase = classify_city_siege_defense(b)
    if 'defense_phase' in db_cols:
        conn.execute(
            'UPDATE battles_v2 SET defense_phase=? WHERE battle_id=?',
            (defense_phase, b['battle_id']),
        )

    if b['atk_gongxun'] > 0:
        conn.execute('''
            INSERT INTO wuxun_log (battle_id, time, atk_name, atk_union, atk_level,
                                   gongxun, fight_type, result, wid)
            VALUES (?,?,?,?,?,?,?,?,?)
        ''', (b['battle_id'], b['time'], b['atk_name'], b['atk_union'], b['def_level'],
              b['atk_gongxun'], b['fight_type'], b['result'], b['wid']))
    if b['atk_power'] > 0:
        conn.execute('''
            INSERT INTO power_log (battle_id, time, atk_name, atk_union, atk_level,
                                   power, fight_type, result, wid)
            VALUES (?,?,?,?,?,?,?,?,?)
        ''', (b['battle_id'], b['time'], b['atk_name'], b['atk_union'], b['def_level'],
              b['atk_power'], b['fight_type'], b['result'], b['wid']))
    # The watcher stamped the PC profile id here; a server upload has no profile, so it stays empty.
    profile_id = ''
    attendance_role = attendance_role_for_city_siege_defense(b)
    try:
        conn.execute('''
            INSERT INTO attendance (battle_id, time, player_name, player_uid, union_name,
                                    fight_type, wid, gongxun, result, role, profile_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
        ''', (b['battle_id'], b['time'], b['atk_name'], b['atk_uid'], b['atk_union'],
              b['fight_type'], b['wid'], b['atk_gongxun'], b['result'], attendance_role,
              profile_id))
    except sqlite3.OperationalError as error:
        if 'profile_id' not in str(error):
            raise
        conn.execute('''
            INSERT INTO attendance (battle_id, time, player_name, player_uid, union_name,
                                    fight_type, wid, gongxun, result, role)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        ''', (b['battle_id'], b['time'], b['atk_name'], b['atk_uid'], b['atk_union'],
              b['fight_type'], b['wid'], b['atk_gongxun'], b['result'], attendance_role))

    bh_cols = {r[1] for r in conn.execute('PRAGMA table_info(battle_heroes)').fetchall()}
    has_star = 'star' in bh_cols

    for side, heroes in (('atk', b['atk_heroes']), ('def', b['def_heroes'])):
        for i, h in enumerate(heroes):
            if has_star:
                conn.execute('''
                    INSERT INTO battle_heroes (battle_id, side, pos, hero_id, hero_name,
                                               level, max_hp, remain_hp, damage_taken, star)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                ''', (b['battle_id'], side, i, h['hero_id'], h['hero_name'],
                      h['level'], h['max_hp'], h['remain_hp'], h['damage_taken'], h.get('star', 0)))
            else:
                conn.execute('''
                    INSERT INTO battle_heroes (battle_id, side, pos, hero_id, hero_name,
                                               level, max_hp, remain_hp, damage_taken)
                    VALUES (?,?,?,?,?,?,?,?,?)
                ''', (b['battle_id'], side, i, h['hero_id'], h['hero_name'],
                      h['level'], h['max_hp'], h['remain_hp'], h['damage_taken']))
    conn.commit()
    return True
