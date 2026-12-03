"""PTT / rating calculation, official Arcaea rules (per docs/arcaea_api_protocol.md).

Chart rating (per play, protocol §3.1):

    const <= 0                       -> -1 (unrank, not counted)
    score >= 10,000,000 (PM)         -> const + 2
    9,800,000 <= score < 10,000,000  -> const + 1 + (score-9,800,000)/200,000
    score <  9,800,000               -> const + (score-9,500,000)/300,000 (floor 0)

Clear bonus (7.0+ "New PTT"): clear_type != 0 (not Track Lost) adds +0.2 to the
chart rating of that play.

Total PTT (protocol §3.2, 7.0+ formula):

    PTT = (sum(best50 chart ratings) + sum(best10 chart ratings)) / 60

where best10 is the top 10 of the same best50 pool (counted twice), i.e. the
weights BEST50_WEIGHT = BEST10_WEIGHT = 1/60.  The legacy <=6.x formula
(best30 + recent10) / 40 is kept as :func:`compute_ptt_legacy`.

Protocol note: since 7.0 the `rating` field on the wire is the real value * 1000
(old clients expected * 100).
"""

TIER_FLOOR = 8_600_000

CLEAR_BONUS = 0.2            # per-play clear bonus, 7.0+
BEST50_WEIGHT = 1.0 / 60.0   # 7.0+ PTT weights
BEST10_WEIGHT = 1.0 / 60.0
BEST30_WEIGHT = 1.0 / 40.0   # legacy weights (<=6.x)
RECENT10_WEIGHT = 1.0 / 40.0


def chart_rating(score: int, constant: float, clear_type: int = 0) -> float:
    """Chart rating of a single play (protocol §3.1).

    ``constant`` is the chart constant (not the displayed rating).
    ``clear_type`` 0 = Track Lost; anything else earns the +0.2 clear bonus.
    Unrank (constant <= 0) returns -1 and must not count towards PTT.
    """
    if constant <= 0:
        return -1.0
    if score >= 10_000_000:
        r = constant + 2.0
    elif score >= 9_800_000:
        r = constant + 1.0 + (score - 9_800_000) / 200_000
    else:
        r = constant + (score - 9_500_000) / 300_000
        if r < 0:
            r = 0.0
    if clear_type != 0:
        r += CLEAR_BONUS
    return r


def compute_ptt(best_ratings: list[float], recent_ratings: list[float] | None = None) -> float:
    """Total PTT, 7.0+ formula (protocol §3.2).

    ``best_ratings``: every best-per-chart rating of the account (any order).
    ``recent_ratings``: unused in the 7.0+ formula; kept for signature
    compatibility with the old (best30 + recent10) / 40 implementation.
    """
    pool = [r for r in best_ratings if r >= 0]
    pool.sort(reverse=True)
    if not pool:
        return 0.0
    best50 = pool[:50]
    best10 = pool[:10]
    return (BEST50_WEIGHT * sum(best50) + BEST10_WEIGHT * sum(best10))


def compute_ptt_legacy(best_ratings: list[float], recent_ratings: list[float]) -> float:
    """Legacy <=6.x formula: (sum(best30) + sum(recent10)) / 40."""
    best = sorted((r for r in best_ratings if r >= 0), reverse=True)[:30]
    recent = list(recent_ratings)[:10]
    return (BEST30_WEIGHT * sum(best) + RECENT10_WEIGHT * sum(recent))


def wire_rating(ptt: float) -> int:
    """PTT as transmitted since 7.0: real value * 1000."""
    return int(round(ptt * 1000))
