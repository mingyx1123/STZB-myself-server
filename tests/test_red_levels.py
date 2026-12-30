"""红度 must be a level (0-5), not a "has red" flag.

The parser was written as `if parts[0] == '1': star = 1`, straight from the stzbHelper reference.
Real captures say that first value is the level itself:

    0,0,0,0,0,0;3,0,1,0,1,0;4,0,0,0,0,0;5,0,1,0,0,0;

...which is a 3红 / 4红 / 5红 lineup. Under the old rule all three heroes were stored as 0, and the
web page showed "0红" for a 5红 hero. Over 131 real battles the values are 0-5, with 5 the most
common non-zero - a level, not a boolean.

This is a deliberate deviation from the reference parser, so the parity test excludes the three
star fields and this file pins the behaviour instead.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stzb_server import parser  # noqa: E402


class RedLevels(unittest.TestCase):
    def stars(self, advance):
        heroes, *_rest = parser.parse_hero_info("100442,40,9000,8000,10;100526,40,9000,7000,10;"
                                                "100619,40,9000,6000,10;", advance)
        return [hero["star"] for hero in heroes]

    def test_the_real_capture(self):
        # battle 1907817 from the parity corpus, exactly as captured.
        advance = "0,0,0,0,0,0;3,0,1,0,1,0;4,0,0,0,0,0;5,0,1,0,0,0;"
        self.assertEqual(self.stars(advance), [3, 4, 5])

    def test_zero_red_stays_zero(self):
        advance = "0,0,0,0,0,0;0,0,0,0,0,0;0,0,0,0,0,0;0,0,0,0,0,0;"
        self.assertEqual(self.stars(advance), [0, 0, 0])

    def test_one_red_is_one_not_a_flag(self):
        # The old rule got this single case right, which is why it looked plausible.
        advance = "0,0,0,0,0,0;1,0,0,0,0,0;2,0,0,0,0,0;5,0,0,0,0,0;"
        self.assertEqual(self.stars(advance), [1, 2, 5])

    def test_total_star_is_the_sum(self):
        advance = "0,0,0,0,0,0;3,0,0,0,0,0;4,0,0,0,0,0;5,0,0,0,0,0;"
        *_, total = parser.parse_hero_info(
            "100442,40,9000,8000,10;100526,40,9000,7000,10;100619,40,9000,6000,10;", advance)
        self.assertEqual(total, 12)

    def test_missing_or_short_advance_does_not_crash(self):
        self.assertEqual(self.stars(""), [0, 0, 0])
        self.assertEqual(self.stars("0,0;1,0"), [1, 0, 0])

    def test_a_battle_end_to_end(self):
        payload = [0, [{
            "battle_id": 990123, "time": 1793800000, "result": 1,
            "attack_name": "甲", "defend_name": "乙",
            "attack_all_hero_info": "100442,40,9000,8000,10;100526,40,9000,7000,10;",
            "defend_all_hero_info": "100619,40,9000,6000,10;",
            "attack_advance": "0,0,0,0,0,0;2,0,0,0,0,0;5,0,0,0,0,0;0,0,0,0,0,0;",
            "defend_advance": "0,0,0,0,0,0;4,0,0,0,0,0;0,0,0,0,0,0;0,0,0,0,0,0;",
            "all_skill_info": "1,200001,10,200002,10;" * 6,
        }]]
        record = parser.parse_payload(10, payload, "red.json")[0]
        self.assertEqual([h["star"] for h in record["atk_heroes"]], [2, 5])
        self.assertEqual([h["star"] for h in record["def_heroes"]], [4])
        self.assertEqual(record["atk_hero1_star"], 2)
        self.assertEqual(record["atk_hero2_star"], 5)
        self.assertEqual(record["atk_total_star"], 7)
        self.assertEqual(record["def_total_star"], 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
