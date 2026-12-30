"""Canonical battle result semantics.

Source of truth: stzb_watcher's RESULT_MAP (copied from the stzbHelper Report struct) and its
`_is_team_win` / `_is_team_draw` helpers. The older local tool used a different, narrower
mapping (0 = defender win, 2/6 = draw) and therefore produced different win rates; the server
uses this one consistently.

    0 draw      1 attacker   2 defender   3 attacker routed   4 defender routed   5 mutual
    6 defender (NPC)         7 attacker   8 attacker routed   9 defender routed  10 draw
    11 attacker            12 defender  13 attacker routed  14 defender routed  15 mutual
"""

RESULT_MAP = {
    0: "draw", 1: "attacker", 2: "defender", 3: "attacker_routed", 4: "defender_routed",
    5: "mutual", 6: "defender_npc", 7: "attacker", 8: "attacker_routed",
    9: "defender_routed", 10: "draw", 11: "attacker", 12: "defender",
    13: "attacker_routed", 14: "defender_routed", 15: "mutual",
}

ATTACKER_WIN = frozenset((1, 7, 11))
DEFENDER_WIN = frozenset((2, 6, 12))
DECIDED = ATTACKER_WIN | DEFENDER_WIN

WIN, DRAW, LOSE = "win", "draw", "lose"


def outcome(side, result):
    """`win` / `draw` / `lose` for one side of a battle. side is 'atk' or 'def'."""
    value = int(result or 0)
    won = (side == "atk" and value in ATTACKER_WIN) or (side == "def" and value in DEFENDER_WIN)
    if won:
        return WIN
    return LOSE if value in DECIDED else DRAW


def describe(result):
    return RESULT_MAP.get(int(result or 0), "unknown")
