"""assembly.py: contiguity as the connected pieces of the parcels' shared edges, and the holdouts: a parcel whose removal
splits the site, a HIGH-risk title, or one without a score (FR-9). No database: parcels and edges are plain numbers."""

from app.engines import assembly

ROW = [(1, 2), (2, 3)]  # three parcels in a row: 1 | 2 | 3
LOW = {1: "LOW", 2: "LOW", 3: "LOW", 4: "LOW", 5: "LOW"}


def test_parcels_joined_through_shared_edges_are_one_piece():
    assert assembly.pieces([1, 2, 3], ROW) == [[1, 2, 3]]
    assert assembly.pieces([3, 1, 2], [(3, 2), (2, 1)]) == [[1, 2, 3]]  # any order in, ID order out


def test_removing_the_middle_parcel_breaks_contiguity():  # FR-9's acceptance test, on the bare graph
    assert assembly.pieces([1, 3], ROW) == [[1], [3]]  # the edges to 2 no longer join anything


def test_pieces_come_largest_first():
    assert assembly.pieces([1, 2, 3, 4, 5], [(4, 5), (1, 2), (2, 3)]) == [[1, 2, 3], [4, 5]]
    assert assembly.pieces([5, 4], []) == [[4], [5]]


def test_a_parcel_whose_removal_splits_the_site_is_a_holdout():
    assert assembly.holdouts([1, 2, 3], ROW, LOW) == {1: [], 2: ["SPLITS_SITE"], 3: []}
    ring = [(1, 2), (2, 3), (3, 4), (4, 1)]  # around a courtyard: every parcel has two ways round
    assert assembly.holdouts([1, 2, 3, 4], ring, LOW) == {1: [], 2: [], 3: [], 4: []}


def test_in_a_broken_site_only_a_parcel_that_splits_its_piece_further_is_a_holdout():
    reasons = assembly.holdouts([1, 2, 3, 5], ROW, LOW)
    assert reasons == {1: [], 2: ["SPLITS_SITE"], 3: [], 5: []}  # removing the lone 5 joins nothing apart


def test_high_risk_and_unscored_titles_are_holdouts_whatever_their_place():
    tiers = {1: "HIGH", 2: "LOW", 3: "UNCLEAR", 4: None}
    reasons = assembly.holdouts([1, 2, 3, 4], [*ROW, (3, 4)], tiers)
    assert reasons == {1: ["HIGH_RISK"], 2: ["SPLITS_SITE"], 3: ["SPLITS_SITE", "UNSCORED"], 4: ["UNSCORED"]}
