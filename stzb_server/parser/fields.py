"""Field maps and small classifiers lifted verbatim from stzb_watcher's realtime_writer.

Kept in their own module because they are data, not logic: `BATTLE_FIELDS` is the contract between
a decoded game object and the `battles_v2` columns, and it is the thing most likely to need a
one-line change after a client update.

Provenance: stzb_watcher/realtime_writer.py, lines 96-209 and 941-1092 (2026-12). The mapping is
asserted against the original by tests/test_parser_parity.py, so an accidental edit here fails a
test instead of silently writing nulls into a column.
"""

RESULT_MAP = {
    0: '平局', 1: '攻方胜', 2: '守方胜', 3: '攻方溃', 4: '守方溃',
    5: '双溃', 6: '守方胜(NPC)', 7: '攻方胜', 8: '攻方溃',
    9: '守方溃', 10: '平局', 11: '攻方胜', 12: '守方胜', 13: '攻方溃',
    14: '守方溃', 15: '双溃',
}
FIGHT_TYPE_MAP = {0: '野战', 33: '大城', 80: '攻城', 27: '宝物', 1: '援军', 2: '援军'}

CITY_SIEGE_NORMAL_GUARD = 'normal_city_guard'
CITY_SIEGE_LAST_GUARD = 'last_city_guard'
CITY_SIEGE_OTHER = 'other'


def extract_team_id(idu):
    """从 attack_idu / defend_idu 取首个 team_id"""
    raw = str(idu or '').strip()
    if not raw:
        return 0
    first = raw.split(',', 1)[0].strip()
    return int(first) if first.isdigit() else 0


def as_int(value, default=0):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return default


def defender_hero_count(raw):
    count = 0
    for segment in str(raw or '').split(';'):
        hero_id = segment.split(',', 1)[0].strip()
        if hero_id.isdigit() and int(hero_id) > 0:
            count += 1
    return count


def classify_city_siege_defense(battle):
    """Classify a city NPC report as normal guard, final guard, or other."""
    city_type = as_int(battle.get('city_type'))
    is_npc = as_int(battle.get('is_npc', battle.get('npc', 0)))
    if city_type != 8 or is_npc != 1:
        return CITY_SIEGE_OTHER

    parts = [part.strip() for part in str(battle.get('world_npc_army', '') or '').split(',')]
    if len(parts) != 4:
        return CITY_SIEGE_OTHER

    recover_time = as_int(parts[2])
    remaining_hp = as_int(parts[3])
    defender_count = defender_hero_count(battle.get('defend_all_hero_info', ''))
    defender_hp = as_int(battle.get('def_hp', battle.get('defend_hp', 0)))
    if recover_time > 0 and remaining_hp > 0 and defender_count == 1 and defender_hp == remaining_hp:
        return CITY_SIEGE_LAST_GUARD
    if recover_time == 0 and remaining_hp == 0 and defender_count >= 2:
        return CITY_SIEGE_NORMAL_GUARD
    return CITY_SIEGE_OTHER


def attendance_role_for_city_siege_defense(battle):
    phase = classify_city_siege_defense(battle)
    if phase == CITY_SIEGE_NORMAL_GUARD:
        return 'main'
    if phase == CITY_SIEGE_LAST_GUARD:
        return 'tear'
    return 'other'


# (database column, parsed-record key). Both sides are listed for the payload keys that differ from
# the column name, so a rename in the game shows up as a mismatch rather than as a missing column.
BATTLE_FIELDS = [
    ('battle_id',                  'battle_id'),
    ('time',                       'time'),
    ('time_str',                   'time_str'),
    ('result',                     'result'),
    ('result_desc',                'result_desc'),
    ('source_file',                'source_file'),
    ('fight_type',                 'fight_type'),
    ('wid',                        'wid'),
    ('wid_code',                   'wid_code'),
    ('wid_name',                   'wid_name'),
    ('aiid',                       'aiid'),
    ('all_exp',                    'all_exp'),
    ('all_skill_info',             'all_skill_info'),
    ('ambush',                     'ambush'),
    ('atk_advance',                'atk_advance'),
    ('attack_advance',             'atk_advance'),
    ('attack_all_hero_info',       'attack_all_hero_info'),
    ('attack_all_surface',         'attack_all_surface'),
    ('attack_army_group',          'attack_army_group'),
    ('attack_base_heroid',         'attack_base_heroid'),
    ('attack_clan_name',           'attack_clan_name'),
    ('attack_clanid',              'attack_clanid'),
    ('attack_fight_event_count',   'attack_fight_event_count'),
    ('attack_fight_event_facade',  'attack_fight_event_facade'),
    ('attack_help_id',             'attack_help_id'),
    ('attack_hero_policy',         'attack_hero_policy'),
    ('atk_hero_type',              'atk_hero_type'),
    ('attack_hero_type',           'atk_hero_type'),
    ('attack_hero_type_advance',   'attack_hero_type_advance'),
    ('atk_hp',                     'atk_hp'),
    ('attack_hp',                  'atk_hp'),
    ('atk_idu',                    'atk_idu'),
    ('atk_name',                   'atk_name'),
    ('attack_name',                'atk_name'),
    ('attack_role_id',             'attack_role_id'),
    ('atk_uid',                    'atk_uid'),
    ('attack_ship_type',           'attack_ship_type'),
    ('atk_union',                  'atk_union'),
    ('attack_union_name',          'atk_union'),
    ('attack_union_official',      'attack_union_official'),
    ('atk_unionid',                'atk_unionid'),
    ('attack_unionid',             'atk_unionid'),
    ('attacker_army_effect',       'attacker_army_effect'),
    ('attacker_base_hero_detail',  'attacker_base_hero_detail'),
    ('atk_power',                  'atk_power'),
    ('attacker_force',             'atk_power'),
    ('atk_gear_info',              'atk_gear_info'),
    ('attacker_gear_info',         'atk_gear_info'),
    ('atk_gongxun',                'atk_gongxun'),
    ('attacker_gongxun',           'atk_gongxun'),
    ('attacker_life_end_time',     'attacker_life_end_time'),
    ('attacker_machine_stat_info', 'attacker_machine_stat_info'),
    ('attacker_surface',           'attacker_surface'),
    ('attacker_xwc',               'attacker_xwc'),
    ('bandit',                     'bandit'),
    ('battle_scenes',              'battle_scenes'),
    ('block_id',                   'block_id'),
    ('borrow_land',                'borrow_land'),
    ('city_type',                  'city_type'),
    ('def_advance',                'def_advance'),
    ('defend_advance',             'def_advance'),
    ('defend_all_hero_info',       'defend_all_hero_info'),
    ('defend_all_surface',         'defend_all_surface'),
    ('defend_army_group',          'defend_army_group'),
    ('defend_base_heroid',         'defend_base_heroid'),
    ('def_level',                  'def_level'),
    ('defend_base_level',          'def_level'),
    ('defend_clan_name',           'defend_clan_name'),
    ('defend_clanid',              'defend_clanid'),
    ('defend_fight_event_count',   'defend_fight_event_count'),
    ('defend_fight_event_facade',  'defend_fight_event_facade'),
    ('defend_help_id',             'defend_help_id'),
    ('defend_hero_policy',         'defend_hero_policy'),
    ('def_hero_type',              'def_hero_type'),
    ('defend_hero_type',           'def_hero_type'),
    ('defend_hero_type_advance',   'defend_hero_type_advance'),
    ('def_hp',                     'def_hp'),
    ('defend_hp',                  'def_hp'),
    ('def_idu',                    'def_idu'),
    ('def_name',                   'def_name'),
    ('defend_name',                'def_name'),
    ('defend_role_id',             'defend_role_id'),
    ('defend_ship_type',           'defend_ship_type'),
    ('def_union',                  'def_union'),
    ('defend_union_name',          'def_union'),
    ('defend_union_official',      'defend_union_official'),
    ('def_unionid',                'def_unionid'),
    ('defend_unionid',             'def_unionid'),
    ('defender_army_effect',       'defender_army_effect'),
    ('defender_base_hero_detail',  'defender_base_hero_detail'),
    ('def_gongxun',                'def_gongxun'),
    ('defender_gongxun',           'def_gongxun'),
    ('def_gear_info',              'def_gear_info'),
    ('defender_gear_info',         'def_gear_info'),
    ('defender_life_end_time',     'defender_life_end_time'),
    ('defender_machine_stat_info', 'defender_machine_stat_info'),
    ('defender_surface',           'defender_surface'),
    ('defender_xwc',               'defender_xwc'),
    ('extra_result',               'extra_result'),
    ('first_occupy_lvn_land',      'first_occupy_lvn_land'),
    ('garrison',                   'garrison'),
    ('huangjin_convert',           'huangjin_convert'),
    ('in_night',                   'in_night'),
    ('in_night_mode',              'in_night'),
    ('is_ai',                      'is_ai'),
    ('is_npc',                     'is_npc'),
    ('is_shared',                  'is_shared'),
    ('is_support',                 'is_support'),
    ('lose_tips',                  'lose_tips'),
    ('machine_effect',             'machine_effect'),
    ('military',                   'military'),
    ('military_effect',            'military_effect'),
    ('mvp_svp_pos',                'mvp_svp_pos'),
    ('nation_member_union_info',   'nation_member_union_info'),
    ('no_owner_res',               'no_owner_res'),
    ('press_attack',               'press_attack'),
    ('reference_count',            'reference_count'),
    ('res_type',                   'res_type'),
    ('rob',                        'rob'),
    ('sand_extra_info',            'sand_extra_info'),
    ('ship_effect',                'ship_effect'),
    ('tech_jian_jun_effect',       'tech_jian_jun_effect'),
    ('tech_quan_xiang_effect',     'tech_quan_xiang_effect'),
    ('weather',                    'weather'),
    ('world_npc_army',             'world_npc_army'),
    ('yi_ling_press_attack',       'yi_ling_press_attack'),
    ('attack_all_sub_hero_info',   'attack_all_sub_hero_info'),
    ('defend_all_sub_hero_info',   'defend_all_sub_hero_info'),
    ('attack_support_user_info',   'attack_support_user_info'),
    ('defend_support_user_info',   'defend_support_user_info'),
    ('atk_hero1_id',               'atk_hero1_id'),
    ('atk_hero2_id',               'atk_hero2_id'),
    ('atk_hero3_id',               'atk_hero3_id'),
    ('atk_hero1_level',            'atk_hero1_level'),
    ('atk_hero2_level',            'atk_hero2_level'),
    ('atk_hero3_level',            'atk_hero3_level'),
    ('atk_hero1_star',             'atk_hero1_star'),
    ('atk_hero2_star',             'atk_hero2_star'),
    ('atk_hero3_star',             'atk_hero3_star'),
    ('atk_total_star',             'atk_total_star'),
    ('def_hero1_id',               'def_hero1_id'),
    ('def_hero2_id',               'def_hero2_id'),
    ('def_hero3_id',               'def_hero3_id'),
    ('def_hero1_level',            'def_hero1_level'),
    ('def_hero2_level',            'def_hero2_level'),
    ('def_hero3_level',            'def_hero3_level'),
    ('def_hero1_star',             'def_hero1_star'),
    ('def_hero2_star',             'def_hero2_star'),
    ('def_hero3_star',             'def_hero3_star'),
    ('def_total_star',             'def_total_star'),
]
