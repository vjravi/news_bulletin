"""Ranking without any LLM call. Until votes are used (phase 4), popularity decides."""

import random

NO_POPULARITY = {"tldr", "medium"}


def popularity_scores(articles: list[dict]) -> dict[str, float]:
    """-0.25 to 0.25: how popular an article is among those of the same source.
    Sources without popularity get 0, the middle."""
    by_source = {}
    for a in articles:
        by_source.setdefault(a["source"], []).append(a["popularity"])

    scores = {}
    for a in articles:
        values = by_source[a["source"]]
        below = sum(v < a["popularity"] for v in values)
        equal = sum(v == a["popularity"] for v in values)
        percentile = (below + equal / 2) / len(values)
        scores[a["id"]] = 0.0 if a["source"] in NO_POPULARITY else 0.5 * (percentile - 0.5)
    return scores


def rank(articles: list[dict]) -> list[dict]:
    """Best first. Off-topic articles go last, however popular."""
    scores = popularity_scores(articles)
    return sorted(
        articles,
        key=lambda a: (a["topics"] != ["off-topic"], scores[a["id"]], a["published_at"], a["id"]),
        reverse=True,
    )


def pick_shortlist(articles: list[dict], size: int, wildcards: int, rng=random) -> tuple[set, set]:
    """(chosen ids, those of them that are wildcards: random picks from the rejected headlines)"""
    ids = [a["id"] for a in rank(articles)]
    if len(ids) <= size:
        return set(ids), set()
    cut = size - wildcards
    wild = set(rng.sample(ids[cut:], wildcards))
    return set(ids[:cut]) | wild, wild
