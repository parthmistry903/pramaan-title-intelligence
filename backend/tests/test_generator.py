"""The acceptance test of PLAN P2: on generated records, the engines flag exactly the defects that were injected and
nothing on clean parcels. Also: the generator is deterministic, thin evidence is caught, and the labels are complete."""

from typing import get_args

from sqlalchemy import func, select

from app.bundle import load_bundles
from app.config import AS_OF
from app.data.generator import GOLD_COUNT, generate
from app.db import SessionLocal
from app.engines import chain, gaps
from app.models import Label, Parcel
from app.schemas import FlagCode


def loaded_bundles(world) -> dict:
    """ULPIN → the bundle as the engines see it: read back from the database, with PostGIS's area and overlaps."""
    ulpins = [bundle.parcel.ulpin for bundle in world.bundles]
    with SessionLocal() as db:
        ids = dict(db.execute(select(Parcel.id, Parcel.ulpin).where(Parcel.ulpin.in_(ulpins))).all())
        return {ids[parcel_id]: bundle for parcel_id, bundle in load_bundles(db, list(ids)).items()}


def test_engines_flag_exactly_the_injected_defects(world):
    caught, wrong = 0, {}
    for ulpin, bundle in loaded_bundles(world).items():
        found = sorted({flag.code for flag in chain.build(bundle, AS_OF).flags + gaps.check(bundle, AS_OF).flags})
        if found != world.injected[ulpin]:
            wrong[ulpin] = {"injected": world.injected[ulpin], "found": found}
        caught += len(found)
    assert wrong == {}  # 100% of injected defects caught and no false flags, clean parcels included
    assert {code for codes in world.injected.values() for code in codes} == set(get_args(FlagCode))  # all 12 tested
    assert sum(not codes for codes in world.injected.values()) > len(world.bundles) / 2  # most parcels are clean
    assert caught > 100


def test_thin_evidence_and_only_thin_evidence_falls_below_the_abstain_line(world):
    for ulpin, bundle in loaded_bundles(world).items():
        completeness = gaps.check(bundle, AS_OF).completeness
        assert (completeness < 0.67) == (ulpin in world.thin), ulpin
    assert world.thin


def test_same_seed_same_world_other_seed_other_world():
    first, again, other = generate(3, 120), generate(3, 120), generate(4, 120)
    assert first == again
    assert first.bundles != other.bundles


def test_every_parcel_has_a_label_and_the_gold_set_is_held_out(world):
    with SessionLocal() as db:
        labels = db.scalar(select(func.count()).select_from(Label))
        gold = db.scalar(select(func.count()).select_from(Label).where(Label.is_gold))
    assert labels == len(world.bundles)
    assert gold == min(GOLD_COUNT, len(world.bundles))
