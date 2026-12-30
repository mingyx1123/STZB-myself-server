-- Generated from a fully migrated stzb_watcher database (schema only, no rows).
-- Column set matches what upsert_battle_0a writes, including atk_name/def_name.

CREATE TABLE attendance (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT,
    battle_id   INTEGER,
    time        INTEGER,
    player_name TEXT,
    player_uid  TEXT,
    union_name  TEXT,
    fight_type  INTEGER DEFAULT 0,
    wid         INTEGER DEFAULT 0,
    gongxun     INTEGER DEFAULT 0,
    role        TEXT DEFAULT 'main', -- main=主力 tear=拆迁 other=其他
    result      INTEGER DEFAULT 0
);

CREATE TABLE battle_field (
                                wid INTEGER PRIMARY KEY,
                                attacker_uid INTEGER,
                                nearby_uids TEXT,
                                nearby_count INTEGER DEFAULT 0,
                                cap_time INTEGER,
                                captured_at TEXT
                            );

CREATE TABLE battle_heroes (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        battle_id   INTEGER,
        side        TEXT,  -- atk / def
        pos         INTEGER,
        hero_id     INTEGER,
        hero_name   TEXT,
        level       INTEGER DEFAULT 0,
        max_hp      INTEGER DEFAULT 0,
        remain_hp   INTEGER DEFAULT 0,
        damage_taken INTEGER DEFAULT 0,
        FOREIGN KEY (battle_id) REFERENCES battles(battle_id)
    );

CREATE TABLE battle_queue (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            uid          INTEGER,
            name         TEXT,
            level        INTEGER,
            queue_slot   INTEGER,
            hero_list    TEXT,
            hero_count   INTEGER,
            cur_hero_id  INTEGER,
            power        INTEGER,
            flag         INTEGER,
            hero_config_id INTEGER,
            skin_id      INTEGER,
            city_id      INTEGER,
            cap_time     INTEGER,
            captured_at  TEXT
        );

CREATE TABLE battle_skills (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        battle_id   INTEGER,
        side        TEXT,
        pos         INTEGER,
        skill_id    INTEGER,
        skill_name  TEXT,
        skill_level INTEGER DEFAULT 0,
        FOREIGN KEY (battle_id) REFERENCES battles(battle_id)
    );

CREATE TABLE battles (
        battle_id   INTEGER PRIMARY KEY,
        time        INTEGER,
        time_str    TEXT,
        result      INTEGER,
        result_desc TEXT,
        fight_type  INTEGER,
        city_type   INTEGER,
        wid_name    TEXT,
        is_ai       INTEGER DEFAULT 0,
        is_npc      INTEGER DEFAULT 0,
        weather     INTEGER DEFAULT 0,
        in_night    INTEGER DEFAULT 0,
        battle_scenes INTEGER DEFAULT 0,
        atk_name    TEXT,
        atk_union   TEXT,
        atk_unionid INTEGER DEFAULT 0,
        atk_level   INTEGER DEFAULT 0,
        atk_hp      INTEGER DEFAULT 0,
        atk_hero_count INTEGER DEFAULT 0,
        atk_total_dmg  INTEGER DEFAULT 0,
        atk_gongxun    INTEGER DEFAULT 0,
        def_name    TEXT,
        def_union   TEXT,
        def_unionid INTEGER DEFAULT 0,
        def_level   INTEGER DEFAULT 0,
        def_hp      INTEGER DEFAULT 0,
        def_hero_count INTEGER DEFAULT 0,
        def_total_dmg  INTEGER DEFAULT 0,
        def_gongxun    INTEGER DEFAULT 0,
        source_file TEXT
    );

CREATE TABLE battles_v2 (
    battle_id       INTEGER PRIMARY KEY,
    time            INTEGER,
    time_str        TEXT,
    result          INTEGER,
    result_desc     TEXT,
    fight_type      INTEGER DEFAULT 0,  -- 0=野战 80=攻城 33=大城
    wid             INTEGER DEFAULT 0,  -- 格子坐标ID
    atk_name        TEXT,
    atk_uid         TEXT,               -- #后面的UID
    atk_union       TEXT,
    atk_level       INTEGER DEFAULT 0,  -- 州
    atk_gongxun     INTEGER DEFAULT 0,  -- 武勋
    atk_power       INTEGER DEFAULT 0,  -- 势力值
    def_name        TEXT,
    def_union       TEXT,
    def_level       INTEGER DEFAULT 0,
    def_gongxun     INTEGER DEFAULT 0,
    wid_code        TEXT,               -- 地图格子编码 如 430103
    source_file     TEXT
, wid_name TEXT DEFAULT "", is_npc INTEGER DEFAULT 0, city_type INTEGER DEFAULT 0, world_npc_army TEXT DEFAULT '', is_ai INTEGER DEFAULT 0, weather INTEGER DEFAULT 0, in_night INTEGER DEFAULT 0, in_night_mode INTEGER DEFAULT 0, garrison INTEGER DEFAULT 0, atk_unionid INTEGER DEFAULT 0, def_unionid INTEGER DEFAULT 0, atk_hp INTEGER DEFAULT 0, def_hp INTEGER DEFAULT 0, attack_hp INTEGER DEFAULT 0, defend_hp INTEGER DEFAULT 0, all_skill_info TEXT DEFAULT "", atk_advance TEXT DEFAULT "", def_advance TEXT DEFAULT "", attack_advance TEXT DEFAULT "", defend_advance TEXT DEFAULT "", atk_gear_info TEXT DEFAULT "", def_gear_info TEXT DEFAULT "", attacker_gear_info TEXT DEFAULT "", defender_gear_info TEXT DEFAULT "", attack_all_hero_info TEXT DEFAULT "", defend_all_hero_info TEXT DEFAULT "", attack_all_sub_hero_info TEXT DEFAULT "", defend_all_sub_hero_info TEXT DEFAULT "", atk_hero_type TEXT DEFAULT "", def_hero_type TEXT DEFAULT "", attack_hero_type TEXT DEFAULT "", defend_hero_type TEXT DEFAULT "", attack_clan_name TEXT DEFAULT "", defend_clan_name TEXT DEFAULT "", atk_clan_name TEXT DEFAULT "", def_clan_name TEXT DEFAULT "", atk_team_id INTEGER DEFAULT 0, def_team_id INTEGER DEFAULT 0, atk_hero1_id INTEGER DEFAULT 0, atk_hero2_id INTEGER DEFAULT 0, atk_hero3_id INTEGER DEFAULT 0, def_hero1_id INTEGER DEFAULT 0, def_hero2_id INTEGER DEFAULT 0, def_hero3_id INTEGER DEFAULT 0, atk_hero1_level INTEGER DEFAULT 0, atk_hero2_level INTEGER DEFAULT 0, atk_hero3_level INTEGER DEFAULT 0, def_hero1_level INTEGER DEFAULT 0, def_hero2_level INTEGER DEFAULT 0, def_hero3_level INTEGER DEFAULT 0, atk_hero1_star INTEGER DEFAULT 0, atk_hero2_star INTEGER DEFAULT 0, atk_hero3_star INTEGER DEFAULT 0, def_hero1_star INTEGER DEFAULT 0, def_hero2_star INTEGER DEFAULT 0, def_hero3_star INTEGER DEFAULT 0, defense_phase TEXT DEFAULT 'other');

CREATE TABLE chat_messages (
                id INTEGER PRIMARY KEY,
                sender TEXT, uid TEXT, union_name TEXT,
                text TEXT, time INTEGER, time_str TEXT, source_file TEXT
            );

CREATE TABLE city_schedule (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT,               -- 场次ID，如 20260311_01
    slot_index  INTEGER DEFAULT 0,  -- 第几个格子
    wid         INTEGER DEFAULT 0,
    wid_code    TEXT,
    scheduled_at TEXT,
    assigned_group TEXT,            -- 分配的队伍/团
    notes       TEXT,
    created_at  TEXT
);

CREATE TABLE custom_scores (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    season_id       TEXT DEFAULT 'current',
    player_name     TEXT,
    player_uid      TEXT,
    union_name      TEXT,
    battles         INTEGER DEFAULT 0,
    wins            INTEGER DEFAULT 0,
    gongxun_total   INTEGER DEFAULT 0,
    power_total     INTEGER DEFAULT 0,
    main_city_cnt   INTEGER DEFAULT 0,  -- 主力打城次数
    tear_cnt        INTEGER DEFAULT 0,  -- 拆迁次数
    score           REAL DEFAULT 0,
    updated_at      TEXT
, rule_version_id INTEGER, draws INTEGER DEFAULT 0, attendance_cnt INTEGER DEFAULT 0, battle_score REAL DEFAULT 0, siege_score REAL DEFAULT 0, adjustment_score REAL DEFAULT 0, breakdown_json TEXT DEFAULT '{}', calculated_at TEXT);

CREATE TABLE hero_unlock_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            hero_id     INTEGER,
            hero_name   TEXT,
            unlock_time INTEGER,
            time_str    TEXT,
            captured_at TEXT,
            UNIQUE(hero_id, unlock_time)
        );

CREATE TABLE player_power_rank (
            user_id INTEGER PRIMARY KEY,
            role_id TEXT,
            name TEXT,
            power INTEGER DEFAULT 0,
            force INTEGER DEFAULT 0,
            area INTEGER DEFAULT 0,
            region INTEGER DEFAULT 0,
            land_count INTEGER DEFAULT 0,
            fort_count INTEGER DEFAULT 0,
            branch_city_count INTEGER DEFAULT 0,
            shu_cheng_count INTEGER DEFAULT 0,
            refresh_time INTEGER DEFAULT 0,
            rank INTEGER DEFAULT 0,
            updated_at TEXT
        );

CREATE TABLE player_self (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id TEXT,
                uid TEXT, name TEXT, union_name TEXT,
                level INTEGER DEFAULT 0,
                power INTEGER DEFAULT 0,
                wuxun INTEGER DEFAULT 0,
                updated_at TEXT
            );

CREATE TABLE player_teams (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        player_name TEXT,
        side        TEXT,
        hero1       TEXT,
        hero2       TEXT,
        hero3       TEXT,
        heroes_str  TEXT,
        used_count  INTEGER DEFAULT 0,
        win_count   INTEGER DEFAULT 0,
        win_rate    REAL DEFAULT 0
    );

CREATE TABLE power_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    battle_id   INTEGER,
    time        INTEGER,
    atk_name    TEXT,
    atk_union   TEXT,
    atk_level   INTEGER DEFAULT 0,
    power       INTEGER DEFAULT 0,
    fight_type  INTEGER DEFAULT 0,
    result      INTEGER DEFAULT 0,
    wid         INTEGER DEFAULT 0
);

CREATE TABLE ranking_cache (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    period      TEXT,    -- 24h / week / season
    scope       TEXT,    -- player / union / group / region
    metric      TEXT,    -- wuxun / power / battles / wins
    rank_data   TEXT,    -- JSON数组
    updated_at  TEXT
);

CREATE TABLE regions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    region_id   INTEGER UNIQUE,
    region_name TEXT,
    server_ip   TEXT,
    is_active   INTEGER DEFAULT 1,
    last_sync   TEXT
);

CREATE TABLE score_adjustments(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                season_id TEXT NOT NULL,
                player_name TEXT NOT NULL,
                player_uid TEXT,
                points REAL NOT NULL,
                reason TEXT NOT NULL,
                created_by TEXT,
                created_at TEXT NOT NULL
            );

CREATE TABLE score_rule_versions(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                season_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                name TEXT NOT NULL,
                preset_key TEXT NOT NULL,
                config_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft',
                created_at TEXT NOT NULL,
                activated_at TEXT,
                UNIQUE(season_id, version)
            );

CREATE TABLE scores (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        player_name     TEXT,
        union_name      TEXT,
        period          TEXT DEFAULT 'all',
        battle_count    INTEGER DEFAULT 0,
        atk_count       INTEGER DEFAULT 0,
        def_count       INTEGER DEFAULT 0,
        win_count       INTEGER DEFAULT 0,
        wuxun_total     INTEGER DEFAULT 0,
        hero_diversity  INTEGER DEFAULT 0,
        custom_score    REAL DEFAULT 0
    );

CREATE TABLE task_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            battle_id INTEGER,
            atk_name TEXT,
            def_name TEXT,
            wid TEXT,
            garrison INTEGER DEFAULT 0,
            atk_base_heroid INTEGER DEFAULT 0,
            time INTEGER,
            raw TEXT,
            UNIQUE(battle_id)
        );

CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            status INTEGER DEFAULT 0,
            name TEXT NOT NULL,
            time INTEGER NOT NULL,
            pos TEXT NOT NULL,
            target_groups TEXT DEFAULT "[]",
            target_user_num INTEGER DEFAULT 0,
            complete_user_num INTEGER DEFAULT 0,
            user_list TEXT DEFAULT "{}",
            profile_id TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

CREATE TABLE team_users (
                uid INTEGER NOT NULL,
                profile_id TEXT NOT NULL DEFAULT '',
                name TEXT,
                contribute_total INTEGER DEFAULT 0,
                contribute_week INTEGER DEFAULT 0,
                pos INTEGER DEFAULT 0,
                power INTEGER DEFAULT 0,
                wuxun INTEGER DEFAULT 0,
                group_name TEXT DEFAULT '',
                join_time INTEGER DEFAULT 0,
                wid INTEGER DEFAULT 0,
                hero_config_id INTEGER DEFAULT 0,
                hero_skills TEXT DEFAULT '',
                head_id INTEGER DEFAULT 0,
                head_frame TEXT DEFAULT '',
                week_wuxun INTEGER DEFAULT 0,
                total_wuxun INTEGER DEFAULT 0,
                account_id TEXT DEFAULT '',
                updated_at TEXT, team_id INTEGER DEFAULT 0,
                PRIMARY KEY (uid, profile_id)
            );

CREATE TABLE union_list (
            union_id INTEGER PRIMARY KEY,
            name TEXT,
            level INTEGER DEFAULT 0,
            power INTEGER DEFAULT 0,
            force INTEGER DEFAULT 0,
            total_member INTEGER DEFAULT 0,
            occupy_city_value INTEGER DEFAULT 0,
            total_npc_city INTEGER DEFAULT 0,
            region INTEGER DEFAULT 0,
            area INTEGER DEFAULT 0,
            rank INTEGER DEFAULT 0,
            refresh_time INTEGER DEFAULT 0,
            updated_at TEXT
        );

CREATE TABLE unions (
        union_id    INTEGER PRIMARY KEY,
        name        TEXT NOT NULL,
        level       INTEGER DEFAULT 0,
        power       INTEGER DEFAULT 0,
        total_member INTEGER DEFAULT 0,
        region      INTEGER DEFAULT 0,
        last_updated TEXT
    );

CREATE TABLE world_armies (
                army_id INTEGER PRIMARY KEY,
                state INTEGER,
                user_id INTEGER,
                wid_from INTEGER,
                wid_to INTEGER,
                begin_time INTEGER,
                end_time INTEGER,
                target_type INTEGER,
                reside_wid INTEGER,
                stay_wid INTEGER,
                army_hero_type TEXT,
                morale INTEGER,
                real_march_id INTEGER,
                buff_ids TEXT,
                obstacle_wid INTEGER,
                battle_show TEXT,
                state_id INTEGER,
                raw_json TEXT,
                source_seq INTEGER NOT NULL,
                deleted_at_seq INTEGER
            );

CREATE TABLE world_army_blocks(
                block_id INTEGER NOT NULL,
                army_id INTEGER NOT NULL,
                source_seq INTEGER NOT NULL,
                PRIMARY KEY(block_id, army_id)
            );

CREATE TABLE world_assist_army_blocks(
                block_id INTEGER NOT NULL,
                assist_army_id INTEGER NOT NULL,
                source_seq INTEGER NOT NULL,
                PRIMARY KEY(block_id, assist_army_id)
            );

CREATE TABLE world_map_users (
                user_id INTEGER PRIMARY KEY,
                name TEXT,
                role_id INTEGER,
                union_id INTEGER,
                union_name TEXT,
                raw_json TEXT,
                source_seq INTEGER NOT NULL
            );

CREATE TABLE world_observed_areas(
                state_version INTEGER PRIMARY KEY,
                row_up INTEGER NOT NULL,
                row_down INTEGER NOT NULL,
                col_left INTEGER NOT NULL,
                col_right INTEGER NOT NULL
            );

CREATE TABLE world_real_marches (
                real_march_id INTEGER PRIMARY KEY,
                last_wid INTEGER,
                current_wid INTEGER,
                next_wid INTEGER,
                start_time INTEGER,
                next_time INTEGER,
                end_time INTEGER,
                path_id INTEGER,
                unit_time_cost INTEGER,
                march_type INTEGER,
                belong_id INTEGER,
                raw_json TEXT,
                source_seq INTEGER NOT NULL
            );

CREATE TABLE world_scene_entities (
                category TEXT NOT NULL,
                entity_id INTEGER NOT NULL,
                raw_json TEXT NOT NULL,
                source_seq INTEGER NOT NULL,
                deleted_at_seq INTEGER,
                PRIMARY KEY(category, entity_id)
            );

CREATE TABLE world_scene_packets (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                cmd_id INTEGER NOT NULL,
                source TEXT NOT NULL,
                observed_at_ms INTEGER NOT NULL,
                server_order_id INTEGER NOT NULL,
                payload_len INTEGER NOT NULL,
                raw_payload TEXT NOT NULL
            );

CREATE TABLE world_ship_blocks(
                block_id INTEGER NOT NULL,
                ship_id INTEGER NOT NULL,
                source_seq INTEGER NOT NULL,
                PRIMARY KEY(block_id, ship_id)
            );

CREATE TABLE world_state_events(
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                state_version INTEGER NOT NULL,
                packet_seq INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                entity_type TEXT,
                entity_id TEXT,
                observed_at_ms INTEGER NOT NULL,
                evidence_json TEXT NOT NULL,
                diff_json TEXT NOT NULL
            );

CREATE TABLE world_state_versions(
                version INTEGER PRIMARY KEY AUTOINCREMENT,
                packet_seq INTEGER NOT NULL,
                source_cmd INTEGER NOT NULL,
                server_order_id INTEGER NOT NULL DEFAULT 0,
                latest_baseline_order_id INTEGER NOT NULL,
                observed_at_ms INTEGER NOT NULL,
                completeness TEXT NOT NULL,
                coverage_json TEXT,
                change_summary_json TEXT NOT NULL
            );

CREATE TABLE world_tile_chunks(
                wid INTEGER NOT NULL,
                chunk_type TEXT NOT NULL,
                raw_json TEXT NOT NULL,
                source_seq INTEGER NOT NULL,
                observed_at_ms INTEGER NOT NULL,
                PRIMARY KEY(wid, chunk_type)
            );

CREATE TABLE world_tiles (
                wid INTEGER PRIMARY KEY,
                row INTEGER NOT NULL,
                col INTEGER NOT NULL,
                city_type INTEGER,
                city_param INTEGER,
                user_id INTEGER,
                union_id INTEGER,
                protect_end_time INTEGER,
                name TEXT,
                belong_city INTEGER,
                world_city_state INTEGER,
                guard_end_time INTEGER,
                force INTEGER,
                state_id INTEGER,
                view_range_add INTEGER,
                raw_world_city TEXT,
                source_seq INTEGER NOT NULL
            );

CREATE TABLE world_unions (
                union_id INTEGER PRIMARY KEY,
                force INTEGER,
                name TEXT,
                source_seq INTEGER NOT NULL
            );

CREATE TABLE world_visual_fields (
                source_seq INTEGER PRIMARY KEY,
                cmd_id INTEGER NOT NULL,
                server_order_id INTEGER NOT NULL,
                raw_json TEXT NOT NULL
            );

CREATE TABLE wuxun (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        battle_id   INTEGER,
        time        INTEGER,
        player_name TEXT,
        union_name  TEXT,
        side        TEXT,
        gongxun     INTEGER DEFAULT 0,
        fight_type  INTEGER DEFAULT 0,
        city_type   INTEGER DEFAULT 0,
        result      INTEGER DEFAULT 0
    );

CREATE TABLE wuxun_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    battle_id   INTEGER,
    time        INTEGER,
    atk_name    TEXT,
    atk_union   TEXT,
    atk_level   INTEGER DEFAULT 0,
    gongxun     INTEGER DEFAULT 0,
    fight_type  INTEGER DEFAULT 0,
    result      INTEGER DEFAULT 0,
    wid         INTEGER DEFAULT 0
);

CREATE TABLE wuxun_weekly_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id TEXT NOT NULL DEFAULT '',
                week_start TEXT NOT NULL,
                uid TEXT NOT NULL DEFAULT '',
                player_name TEXT NOT NULL,
                union_name TEXT NOT NULL DEFAULT '',
                group_name TEXT NOT NULL DEFAULT '',
                wuxun INTEGER NOT NULL DEFAULT 0,
                captured_at TEXT NOT NULL,
                UNIQUE(profile_id, week_start, uid, player_name)
            );

CREATE TABLE zone_players (
            uid INTEGER PRIMARY KEY,
            role_id TEXT,
            name TEXT,
            power INTEGER DEFAULT 0,
            wid INTEGER DEFAULT 0,
            pos_type INTEGER DEFAULT 0,
            last_active INTEGER DEFAULT 0,
            join_time INTEGER DEFAULT 0,
            union_id INTEGER DEFAULT 0,
            updated_at TEXT
        );

CREATE INDEX idx_att_player  ON attendance(player_name);

CREATE INDEX idx_att_session ON attendance(session_id);

CREATE INDEX idx_att_time    ON attendance(time);

CREATE INDEX idx_att_union   ON attendance(union_name);

CREATE INDEX idx_battles_atk_name ON battles(atk_name);

CREATE INDEX idx_battles_atk_unionid ON battles(atk_unionid);

CREATE INDEX idx_battles_def_name ON battles(def_name);

CREATE INDEX idx_battles_def_unionid ON battles(def_unionid);

CREATE INDEX idx_battles_time ON battles(time);

CREATE INDEX idx_bh_battle ON battle_heroes(battle_id);

CREATE INDEX idx_bh_hero ON battle_heroes(hero_id);

CREATE INDEX idx_bh_name ON battle_heroes(hero_name);

CREATE INDEX idx_bs_battle ON battle_skills(battle_id);

CREATE INDEX idx_bv2_atk_name ON battles_v2(atk_name);

CREATE INDEX idx_bv2_def_union ON battles_v2(def_union);

CREATE INDEX idx_bv2_fight_type ON battles_v2(fight_type);

CREATE INDEX idx_bv2_time     ON battles_v2(time);

CREATE UNIQUE INDEX idx_cs_player ON custom_scores(season_id, player_name);

CREATE INDEX idx_pt_player ON player_teams(player_name);

CREATE INDEX idx_pw_name  ON power_log(atk_name);

CREATE INDEX idx_pw_time  ON power_log(time);

CREATE INDEX idx_pw_union ON power_log(atk_union);

CREATE UNIQUE INDEX idx_rc_key ON ranking_cache(period, scope, metric);

CREATE INDEX idx_score_adjustments_season_player
            ON score_adjustments(season_id, player_name);

CREATE INDEX idx_score_rules_season_status
            ON score_rule_versions(season_id, status);

CREATE UNIQUE INDEX idx_scores_player_period ON scores(player_name, period);

CREATE INDEX idx_world_armies_user ON world_armies(user_id);

CREATE INDEX idx_world_scene_entities_category ON world_scene_entities(category);

CREATE INDEX idx_world_tiles_row_col ON world_tiles(row, col);

CREATE INDEX idx_wuxun_weekly_player ON wuxun_weekly_snapshots(week_start, player_name);

CREATE INDEX idx_wx_log_name  ON wuxun_log(atk_name);

CREATE INDEX idx_wx_log_time  ON wuxun_log(time);

CREATE INDEX idx_wx_log_union ON wuxun_log(atk_union);

CREATE INDEX idx_wx_player ON wuxun(player_name);

CREATE INDEX idx_wx_union  ON wuxun(union_name);
