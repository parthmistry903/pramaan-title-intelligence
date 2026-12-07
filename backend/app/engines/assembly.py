"""Land assembly (FR-9): do the selected parcels form one contiguous site, and which of them can hold it up? Pure: the
parcels, the pairs that share an edge (PostGIS measures that) and their risk tiers in; the pieces and holdouts out.

The parcels are the nodes of a graph and shared edges its links. The site is contiguous when the graph is one piece. A
holdout is a parcel the site cannot do without: one whose removal splits a piece (an articulation point), one whose
title is HIGH risk, or one the model has not put a number on (UNCLEAR or not yet scored), which a person must judge.
"""

from collections.abc import Iterable

from app.schemas import HoldoutReason


def pieces(ids: Iterable[int], edges: Iterable[tuple[int, int]]) -> list[list[int]]:
    """The connected pieces: parcels joined through shared edges, each in ID order, the largest piece first. Edges to
    parcels outside `ids` are ignored."""
    neighbours: dict[int, set[int]] = {parcel: set() for parcel in ids}
    for a, b in edges:
        if a in neighbours and b in neighbours:
            neighbours[a].add(b)
            neighbours[b].add(a)
    seen: set[int] = set()
    found = []
    for start in sorted(neighbours):
        if start in seen:
            continue
        piece, stack = [], [start]
        seen.add(start)
        while stack:  # depth-first, from `start` to every parcel it can reach
            parcel = stack.pop()
            piece.append(parcel)
            for neighbour in neighbours[parcel] - seen:
                seen.add(neighbour)
                stack.append(neighbour)
        found.append(sorted(piece))
    return sorted(found, key=len, reverse=True)  # sorted() is stable: equal sizes stay in ID order


def holdouts(
    ids: list[int], edges: list[tuple[int, int]], tiers: dict[int, str | None]
) -> dict[int, list[HoldoutReason]]:
    """Why each parcel could hold the assembly up (an empty list: it cannot). A site has at most 20 parcels, so trying
    each removal is cheap and easier to follow than a linear-time articulation-point search."""
    count = len(pieces(ids, edges))
    reasons: dict[int, list[HoldoutReason]] = {}
    for parcel in ids:
        reasons[parcel] = []
        if len(pieces([other for other in ids if other != parcel], edges)) > count:
            reasons[parcel].append("SPLITS_SITE")
        if tiers[parcel] == "HIGH":
            reasons[parcel].append("HIGH_RISK")
        if tiers[parcel] in ("UNCLEAR", None):
            reasons[parcel].append("UNSCORED")
    return reasons
