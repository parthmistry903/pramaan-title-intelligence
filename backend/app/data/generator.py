"""Synthetic land records with known, injected defects; deterministic from SEED (FR-1–FR-4, ARCHITECTURE §10).

Parcels are jittered quads on a vertex lattice near real Maharashtra villages, so neighbours share edges. Each gets a
deed chain with mutations and charges. Defects are injected at the rates below, each one built to trigger exactly one
flag code with a wide margin, and logged per parcel: the tests check that the engines catch exactly what was injected.
A hidden outcome model then turns each parcel's defects into a dispute label.
"""

import itertools
import math
import random
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.bundle import polygon_ewkt
from app.config import AS_OF
from app.engines.chain import DAUGHTERS_FROM
from app.schemas import BundleIn

# Injection rate per parcel. Only the CAG figure is published; the others are assumptions for the demo.
RATES = {
    "MUTATION_LAG": 0.0777,  # CAG Report No. 4 of 2022 (TN STAR 2.0): 7.77% of transfers never reached the RoR
    "ACTIVE_CHARGE": 0.12,  # assumption: one parcel in eight carries a disclosed loan
    "SHORT_HISTORY": 0.08,  # assumption: the chain starts inside the 30-year search period
    "AREA_VARIANCE": 0.05,  # assumption: RoR area and survey map disagree
    "ROR_MISMATCH": 0.04,  # assumption: the latest sale is not yet in the RoR
    "EXCLUDED_HEIR": 0.03,  # assumption
    "LIEN_MISMATCH": 0.03,  # assumption: an equitable mortgage only CERSAI records (§2)
    "BROKEN_LINK": 0.02,  # assumption
    "UNRELEASED_CHARGE": 0.02,  # assumption
    "RAPID_FLIP": 0.02,  # assumption
    "CIRCULAR_FLIP": 0.01,  # assumption
}  # RESTRICTED_OVERLAP has no rate: it follows from where each village's restricted zone lies
THIN_EVIDENCE = 0.06  # PLAN P2: too little evidence (no CERSAI search, missing mutations), so the model must abstain

# Hidden outcome model (§10): log-odds of a dispute. Synthetic constants, documented here; the model never sees them.
BASE_LOGIT = -2.4
DEFECT_LOGIT = {
    "BROKEN_LINK": 2.6,
    "EXCLUDED_HEIR": 2.4,
    "RESTRICTED_OVERLAP": 2.2,
    "UNRELEASED_CHARGE": 1.8,
    "LIEN_MISMATCH": 1.5,
    "CIRCULAR_FLIP": 1.1,
    "ROR_MISMATCH": 1.0,
    "RAPID_FLIP": 0.9,
    "MUTATION_LAG": 0.8,
    "AREA_VARIANCE": 0.7,
    "SHORT_HISTORY": 0.6,
    "ACTIVE_CHARGE": 0.3,
}
INTERACTION_LOGIT = {  # pairs that are worse together than apart
    ("UNRELEASED_CHARGE", "RAPID_FLIP"): 2.0,  # sold while mortgaged, then flipped: a classic fraud pattern
    ("BROKEN_LINK", "ROR_MISMATCH"): 1.0,
    ("EXCLUDED_HEIR", "MUTATION_LAG"): 1.0,
    ("RESTRICTED_OVERLAP", "AREA_VARIANCE"): 1.0,
}
# People fight over valuable land: the defect weights above (interactions included) are multiplied by
# value / STAKES_INR, so a defect counts a quarter as much on ₹50 lakh land and four times as much on ₹8 crore land.
# P4 added this: without it the hidden model was additive in the flags, and logistic regression matched XGBoost
# (PLAN.md, P4's log entry).
STAKES_INR = 20_000_000  # ₹2 crore, about the median parcel value
THIN_LOGIT = 1.2  # missing records hide defects nobody can see
CO_OWNER_LOGIT = 0.2  # per current holder beyond two: more owners, more quarrels
NOISE_SD = 0.7  # causes nothing in the records explains
# District litigation priors: synthetic constants standing in for court data (FR-13 is out of scope, §15)
DISTRICT_PRIOR = {
    "Pune": 0.4,
    "Thane": 0.4,
    "Raigad": 0.3,
    "Nashik": 0.2,
    "Chhatrapati Sambhajinagar": 0.2,
    "Kolhapur": 0.1,
    "Ahilyanagar": 0.1,
    "Sangli": 0.0,
    "Satara": 0.0,
    "Solapur": -0.1,
    "Latur": -0.2,
    "Wardha": -0.2,
}
LABEL_NOISE = 0.08  # share of training labels flipped, like court records matched imperfectly to parcels
GOLD_COUNT = 400  # parcels with clean labels, kept for the final metrics only

# (district, taluka, village, SRO code, latitude, longitude, land rate ₹/m²). Approximate village centres; each grid
# starts about 1 km to the north-east, on the outskirts. Rates are synthetic.
VILLAGES = [
    ("Pune", "Mulshi", "Hinjawadi", "MLS", 18.591, 73.739, 9000),
    ("Pune", "Haveli", "Wagholi", "HVL", 18.581, 73.979, 7000),
    ("Pune", "Khed", "Chakan", "KHD", 18.761, 73.864, 4500),
    ("Pune", "Haveli", "Uruli Kanchan", "HVL", 18.484, 74.136, 2500),
    ("Pune", "Maval", "Kamshet", "MVL", 18.760, 73.550, 3000),
    ("Pune", "Purandar", "Jejuri", "PRD", 18.276, 74.160, 1800),
    ("Nashik", "Niphad", "Ozar", "NPD", 20.092, 73.928, 2200),
    ("Nashik", "Niphad", "Pimpalgaon Baswant", "NPD", 20.167, 73.983, 1500),
    ("Ahilyanagar", "Parner", "Ralegan Siddhi", "PNR", 18.917, 74.459, 600),
    ("Ahilyanagar", "Rahata", "Shirdi", "RHT", 19.766, 74.477, 2000),
    ("Chhatrapati Sambhajinagar", "Khuldabad", "Verul", "KLD", 20.026, 75.178, 1000),
    ("Chhatrapati Sambhajinagar", "Chhatrapati Sambhajinagar", "Daulatabad", "CSN", 19.943, 75.213, 1400),
    ("Satara", "Satara", "Kas", "STR", 17.720, 73.820, 700),
    ("Kolhapur", "Hatkanangale", "Shiroli", "HTK", 16.740, 74.285, 2500),
    ("Sangli", "Walwa", "Ashta", "WLW", 16.950, 74.410, 1200),
    ("Solapur", "Madha", "Tembhurni", "MDH", 18.020, 75.190, 700),
    ("Latur", "Ausa", "Killari", "AUS", 18.050, 76.583, 400),
    ("Wardha", "Wardha", "Sevagram", "WRD", 20.731, 78.663, 900),
    ("Thane", "Shahapur", "Asangaon", "SHP", 19.440, 73.310, 1500),
    ("Raigad", "Karjat", "Neral", "KJT", 19.027, 73.317, 3500),
]

MALE = [
    "Abhay", "Ajay", "Amol", "Anand", "Aniket", "Ashok", "Bhaskar", "Chandrakant", "Dattatray", "Deepak", "Dilip",
    "Ganesh", "Gopal", "Hemant", "Jayant", "Kailas", "Kiran", "Mahesh", "Manohar", "Milind", "Narayan", "Nilesh",
    "Pandurang", "Prakash", "Pramod", "Rahul", "Rajendra", "Ramesh", "Sachin", "Sanjay", "Santosh", "Shankar",
    "Shivaji", "Sudhakar", "Sunil", "Suresh", "Tukaram", "Uday", "Vasant", "Vijay", "Vikas", "Vinayak", "Yogesh",
]  # fmt: skip
FEMALE = [
    "Anjali", "Anuradha", "Archana", "Asha", "Bharati", "Chhaya", "Deepa", "Geeta", "Indu", "Jayashree", "Jyoti",
    "Kalpana", "Kavita", "Lata", "Madhuri", "Mangala", "Manisha", "Meena", "Nanda", "Pallavi", "Pooja", "Pradnya",
    "Rekha", "Rohini", "Rupali", "Sadhana", "Sangeeta", "Savita", "Shalini", "Sharada", "Shubhangi", "Smita",
    "Sonali", "Sujata", "Sunanda", "Supriya", "Surekha", "Swati", "Ujwala", "Vaishali", "Vandana", "Varsha", "Vidya",
]  # fmt: skip
SURNAMES = [
    "Adhav", "Bhosale", "Chavan", "Deshmukh", "Gaikwad", "Ghorpade", "Jadhav", "Jagtap", "Kadam", "Kale", "Kamble",
    "Kulkarni", "Mane", "More", "Naik", "Nikam", "Pawar", "Patil", "Salunkhe", "Sawant", "Shinde", "Shirke",
    "Sonawane", "Suryawanshi", "Thorat", "Wagh", "Waghmare", "Yadav", "Deshpande", "Joshi", "Gokhale", "Apte",
    "Dhumal", "Kshirsagar", "Londhe", "Mhaske", "Nalawade", "Pathare", "Raut", "Shelar", "Tambe", "Zende",
]  # fmt: skip
LENDERS = [  # synthetic lenders; any likeness to a real institution is a coincidence
    "Sahyadri Sahakari Bank", "Deccan Gramin Bank", "Godavari Urban Co-op Bank", "Krishna Valley Bank",
    "Bhima Agri Credit Society", "Konkan Coastal Bank", "Vidarbha Kisan Bank", "Western Ghats Housing Finance",
]  # fmt: skip
COMPANIES = [  # synthetic developers who buy land
    f"{place} {kind}"
    for place in ("Shivneri", "Indrayani", "Pavana", "Sinhagad", "Rajgad", "Torna")
    for kind in ("Realty LLP", "Infra Pvt Ltd", "Agro Estates LLP", "Landmark Builders")
]

YEAR = 365.25
CERSAI_FROM = date(2011, 3, 31)  # CERSAI began registering charges; older loans appear only in the EC
MIN_GAP = 440  # days between ordinary deeds: well clear of the 180-day rapid-flip rule
FIXED_GAPS = {("rapid_a", "rapid_b"): (30, 150), ("circ_a", "circ_b"): (440, 1460)}  # days: rapid flip, buy-back
JITTER = 0.2  # how far a lattice vertex may move, in cells; quads stay convex
M_PER_DEG_LAT, M_PER_DEG_LON_EQUATOR = 110_574, 111_320  # approximate; PostGIS measures areas for the engines


@dataclass
class World:
    """Everything the seed loads, plus the logs only the tests and the model training may read."""

    parties: list[dict] = field(default_factory=list)  # rows for `parties`
    zones: list[dict] = field(default_factory=list)  # rows for `restricted_zones`
    bundles: list[BundleIn] = field(default_factory=list)
    injected: dict[str, list[str]] = field(default_factory=dict)  # ULPIN → the flag codes its records must trigger
    thin: set[str] = field(default_factory=set)  # ULPINs with thin evidence
    labels: dict[str, tuple[bool, bool]] = field(default_factory=dict)  # ULPIN → (disputed, is_gold)


def generate(seed: int, count: int) -> World:
    """`count` parcels spread over the villages; the same seed always gives the same world."""
    generator = Generator(seed)
    for number, (village, n) in enumerate(zip(VILLAGES, split(count, len(VILLAGES))), start=1):
        if n:
            generator.village(number, village, n)
    generator.label_all()
    return generator.world


def split(total: int, parts: int) -> list[int]:
    return [total // parts + (i < total % parts) for i in range(parts)]


def area_sqm(ring: list[tuple[float, float]]) -> float:
    """Shoelace area in a local metric projection: close enough to plant defects with a wide margin."""
    k_lon = M_PER_DEG_LON_EQUATOR * math.cos(math.radians(ring[0][1]))
    points = [(lon * k_lon, lat * M_PER_DEG_LAT) for lon, lat in ring]
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in itertools.pairwise(points))) / 2


class Generator:
    """The random stream and running counters while one world is built."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.world = World()
        self.serial = itertools.count(1)  # registration and reference numbers, unique across the world
        self.lenders = [self.party(name, "BANK") for name in LENDERS]
        self.companies = [self.party(name, "COMPANY") for name in COMPANIES]
        self.outcomes: list[tuple[str, str, bool]] = []  # (ULPIN, district, true outcome)

    # ---- parties ----

    def party(self, name: str, kind: str, gender: str | None = None) -> int:
        self.world.parties.append({"id": len(self.world.parties) + 1, "name": name, "kind": kind, "gender": gender})
        return len(self.world.parties)

    def person(self, surname: str, gender: str | None = None) -> int:
        gender = gender or self.rng.choice("FM")
        return self.party(f"{self.rng.choice(FEMALE if gender == 'F' else MALE)} {surname}", "INDIVIDUAL", gender)

    def info(self, party_id: int) -> dict:
        return self.world.parties[party_id - 1]

    def surname(self, party_id: int) -> str:
        return self.info(party_id)["name"].split(" ", 1)[1]

    def buyers(self, one_person: bool, used: set[int]) -> list[int]:
        """New owners for a sale: one person, a couple, or a company that has not held this parcel yet."""
        roll = self.rng.random()
        if one_person or roll < 0.55:
            return [self.person(self.rng.choice(SURNAMES))]
        if roll < 0.85:
            surname = self.rng.choice(SURNAMES)
            return [self.person(surname, "M"), self.person(surname, "F")]
        return [self.rng.choice([company for company in self.companies if company not in used])]

    # ---- places ----

    def village(self, number: int, village: tuple, n: int) -> None:
        """A grid of `n` parcels with one restricted zone laid over it."""
        rng = self.rng
        district, taluka, name, sro, lat, lon, land_rate = village
        cols = max(1, round(math.sqrt(n)))
        rows = math.ceil(n / cols)
        cell = rng.uniform(70, 130)  # metres
        d_lat = cell / M_PER_DEG_LAT
        d_lon = cell / (M_PER_DEG_LON_EQUATOR * math.cos(math.radians(lat)))
        # Vertex grid v[row][col]; each vertex jitters once, so neighbouring parcels keep sharing their edges
        v = [
            [
                (
                    round(lon + 0.01 + (i + rng.uniform(-JITTER, JITTER)) * d_lon, 7),
                    round(lat + 0.01 + (j + rng.uniform(-JITTER, JITTER)) * d_lat, 7),
                )
                for i in range(cols + 1)
            ]
            for j in range(rows + 1)
        ]
        covered = self.zone(v, name, cols, rows)
        for index in range(n):
            r, c = divmod(index, cols)
            ring = [v[r][c], v[r][c + 1], v[r + 1][c + 1], v[r + 1][c], v[r][c]]
            ulpin = f"27{number:03d}{index:06d}{rng.randint(0, 999):03d}"  # 27 = Maharashtra
            survey = f"{index + 1}/{rng.randint(1, 4)}" if rng.random() < 0.4 else str(index + 1)
            self.parcel((district, taluka, name, sro, land_rate), ulpin, survey, ring, (r, c) in covered)

    def zone(self, v: list, village: str, cols: int, rows: int) -> set[tuple[int, int]]:
        """A restricted zone shaped as a parallelogram on lattice vertices: its slanted sides run along cell
        diagonals, so each parcel lies 0%, about half or wholly inside it, never near the 1% threshold.
        Returns the (row, col) cells it covers."""
        if cols < 2:
            return set()
        rng = self.rng
        kind = rng.choice(["FOREST", "WATER_BUFFER", "GOVT_LAND"])
        w, h = {"FOREST": (cols // 6, rows // 5), "WATER_BUFFER": (1, rows // 2), "GOVT_LAND": (1, rows // 6)}[kind]
        h = max(1, min(h, rows, cols - 1))
        w = max(1, min(w, cols - h))
        i0, j0 = rng.randint(0, cols - w - h), rng.randint(0, rows - h)
        ring = (
            [v[j0][i] for i in range(i0, i0 + w + 1)]  # bottom side, along a lattice row
            + [v[j0 + k][i0 + w + k] for k in range(1, h + 1)]  # right side, along cell diagonals
            + [v[j0 + h][i] for i in range(i0 + w + h - 1, i0 + h - 1, -1)]  # top side
            + [v[j0 + k][i0 + k] for k in range(h - 1, -1, -1)]  # left side, back to the start
        )
        label = {"FOREST": "Reserved Forest", "WATER_BUFFER": "Nala Buffer", "GOVT_LAND": "Gairan (Govt Land)"}[kind]
        self.world.zones.append(
            {"id": len(self.world.zones) + 1, "kind": kind, "name": f"{village} {label}", "geom": polygon_ewkt([ring])}
        )
        return {(r, c) for r in range(j0, j0 + h) for c in range(i0 + r - j0, i0 + w + r - j0 + 1)}

    # ---- one parcel ----

    def parcel(self, place: tuple, ulpin: str, survey: str, ring: list, in_zone: bool) -> None:
        rng = self.rng
        district, taluka, village, sro, land_rate = place
        thin = rng.random() < THIN_EVIDENCE
        codes = set() if thin else {code for code, rate in RATES.items() if rng.random() < rate}
        area = area_sqm(ring)
        value = round(area * land_rate * rng.uniform(0.8, 1.25), -3)
        deeds = self.deeds(sro, value, codes)
        mutations = self.mutations(deeds, codes, thin)
        charges = self.charges(sro, deeds, value, codes, cersai=not thin)
        if in_zone:
            codes.add("RESTRICTED_OVERLAP")
        off = rng.uniform(0.15, 0.45) if "AREA_VARIANCE" in codes else rng.uniform(0, 0.04)
        holders = deeds[-2 if "ROR_MISMATCH" in codes else -1]["claimant_ids"]  # a stale RoR shows the sellers
        parcel = {
            "ulpin": ulpin,
            "district": district,
            "taluka": taluka,
            "village": village,
            "survey_no": survey,
            "geometry": {"type": "Polygon", "coordinates": [ring]},
            "recorded_area_sqm": round(area * (1 + rng.choice((-1, 1)) * off), 1),
            "value_inr": int(value),
            "ror_holder_ids": holders,
            "cersai_checked": not thin,
        }
        bundle = {"parcel": parcel, "transfers": deeds, "mutations": mutations, "charges": charges}
        self.world.bundles.append(BundleIn.model_validate(bundle))
        self.world.injected[ulpin] = sorted(codes)
        if thin:
            self.world.thin.add(ulpin)
        self.outcomes.append((ulpin, district, self.outcome(district, codes, thin, len(holders), value)))

    def deeds(self, sro: str, value: float, codes: set[str]) -> list[dict]:
        """The deed chain, oldest first, shaped so each injected chain code fires once and nothing else does."""
        rng = self.rng
        short = "SHORT_HISTORY" in codes
        # 1. Slots: what each deed must be. Pairs stay together; an heir deed needs one person holding before it.
        slots = ["free"] * rng.randint(2, 3 if short else 4)
        for pair, code in ((("rapid_a", "rapid_b"), "RAPID_FLIP"), (("circ_a", "circ_b"), "CIRCULAR_FLIP")):
            if code in codes:
                at = rng.choice(
                    [i for i in range(len(slots) + 1) if i == 0 or slots[i - 1] not in ("rapid_a", "circ_a")]
                )
                slots[at:at] = pair
        if "EXCLUDED_HEIR" in codes:
            ok = [i for i in range(len(slots) + 1) if i == 0 or slots[i - 1] not in ("rapid_a", "circ_a", "circ_b")]
            slots.insert(rng.choice(ok), "heir")
        broken = -1
        if "BROKEN_LINK" in codes:
            broken = rng.choice([i for i, slot in enumerate(slots) if i > 0 and slot != "heir"])

        # 2. Dates: fixed gaps for the injected pairs, the rest spread over 30–40 years (14–26 for a short chain)
        first = AS_OF - timedelta(days=round(YEAR * (rng.uniform(14, 26) if short else rng.uniform(31, 40))))
        recent = (90, 300) if "ROR_MISMATCH" in codes else (300, 900 if short else 2900)
        last = AS_OF - timedelta(days=rng.randint(*recent))
        gaps = [rng.randint(*FIXED_GAPS[pair]) if pair in FIXED_GAPS else None for pair in itertools.pairwise(slots)]
        weights = [rng.uniform(0.2, 1) if gap is None else 0 for gap in gaps]
        slack = (last - first).days - sum(gap or MIN_GAP for gap in gaps)
        assert slack >= 0, "the chain's minimum gaps must fit between its first and last deed"
        dates = [first]
        for gap, weight in zip(gaps, weights):
            dates.append(dates[-1] + timedelta(days=gap or MIN_GAP + int(slack * weight / sum(weights))))

        # 3. Parties, deed by deed
        holders = [self.person(rng.choice(SURNAMES))]
        if slots[0] != "heir" and rng.random() < 0.3:
            holders.append(self.person(self.surname(holders[0])))  # two siblings or a couple
        used, before_circ, deeds = set(holders), [], []
        for i, (slot, day) in enumerate(zip(slots, dates)):
            one_person = i + 1 < len(slots) and slots[i + 1] == "heir"
            people = all(self.info(holder)["kind"] == "INDIVIDUAL" for holder in holders)
            deed = {
                "kind": "SALE",
                "deed_date": day,
                "executant_ids": holders,
                "heir_ids": [],
                "consideration_inr": None,
            }
            family = slot == "free" and len(holders) == 1 and people and not one_person and i != broken
            if slot == "heir" or (family and rng.random() < 0.3):
                deed |= self.heir_deed(holders[0], day, inject=slot == "heir")
            elif slot == "free" and people and rng.random() < 0.3:
                deed |= {"kind": "GIFT", "claimant_ids": [self.person(self.surname(holders[0]))]}
            elif slot == "circ_b":
                deed["claimant_ids"] = before_circ  # the owners from before circ_a buy the parcel back
            else:
                before_circ = holders if slot == "circ_a" else before_circ
                deed["claimant_ids"] = self.buyers(one_person, used)
            if deed["kind"] == "SALE":
                years_ago = (AS_OF - day).days / YEAR
                deed["consideration_inr"] = int(round(value / 1.08**years_ago * rng.uniform(0.85, 1.1), -3))
            if i == broken:  # a co-owner did not sign, or someone who never owned the parcel sold it
                many = len(holders) > 1 and rng.random() < 0.5
                deed["executant_ids"] = holders[1:] if many else [self.person(rng.choice(SURNAMES))]
            deed["registration_no"] = f"{sro}-{day.year}-{next(self.serial):05d}"
            deeds.append(deed)
            holders = deed["claimant_ids"]
            used |= set(holders)
        return deeds

    def heir_deed(self, holder: int, day: date, inject: bool) -> dict:
        """An INHERITANCE or PARTITION from one holder to the family; `inject` leaves out an heir the law requires."""
        rng, surname, gender = self.rng, self.surname(holder), self.info(holder)["gender"]
        children = [self.person(surname, "M"), self.person(surname, "M"), self.person(surname, "F")]
        children += [self.person(surname) for _ in range(rng.randint(0, 2))]
        if gender == "M" and rng.random() < 0.35:  # a father partitions the family land among his children
            kind, heirs = "PARTITION", children
            sons = [child for child in children if self.info(child)["gender"] == "M"]
            required = children if day >= DAUGHTERS_FROM else sons  # before 20 Dec 2004 daughters were not coparceners
        else:
            spouse = self.person(surname, "F" if gender == "M" else "M")
            kind, heirs = "INHERITANCE", [spouse, *children]
            required = heirs
        claimants = list(required)
        if inject:  # daughters are the heirs most often left out
            daughters = [heir for heir in required if self.info(heir)["gender"] == "F"]
            claimants.remove(rng.choice(daughters or required))
        return {"kind": kind, "claimant_ids": claimants, "heir_ids": heirs}

    def mutations(self, deeds: list[dict], codes: set[str], thin: bool) -> list[dict]:
        """A certified mutation 15–150 days after each deed, except where a defect or thin evidence says otherwise."""
        rng = self.rng
        late = {}
        if "MUTATION_LAG" in codes:
            lag = rng.randint(800, 1460) if rng.random() < 0.5 else rng.randint(400, 665)  # 26–48 or 13–22 months
            candidates = deeds[:-1] if "ROR_MISMATCH" in codes else deeds
            if fits := [deed for deed in candidates if deed["deed_date"] + timedelta(days=lag) < AS_OF]:
                late[rng.choice(fits)["registration_no"]] = lag
            else:
                codes.discard("MUTATION_LAG")
        missing = set()
        if thin:  # one or two older deeds have no mutation record at all
            missing = {
                deed["registration_no"] for deed in rng.sample(deeds[:-1], rng.randint(1, min(2, len(deeds) - 1)))
            }
        rows = []
        for deed in deeds:
            registration_no = deed["registration_no"]
            if registration_no in missing:
                continue
            if deed is deeds[-1] and "ROR_MISMATCH" in codes:  # the latest sale is still being processed
                rows.append({"registration_no": registration_no, "status": "PENDING", "entry_date": None})
                continue
            entered = deed["deed_date"] + timedelta(days=late.get(registration_no) or rng.randint(15, 150))
            rows.append({"registration_no": registration_no, "status": "CERTIFIED", "entry_date": entered})
        return rows

    def charges(self, sro: str, deeds: list[dict], value: float, codes: set[str], cersai: bool) -> list[dict]:
        """Loans: ordinary ones repaid inside a holding period, plus the injected ones."""
        rng = self.rng
        rows = []
        hidden_lender = rng.choice(self.lenders)  # the CERSAI-only loan's bank lends nothing else here
        lenders = [lender for lender in self.lenders if lender != hidden_lender]

        def loan(created: date, released: date | None, ec: bool = True, lender: int | None = None) -> None:
            """A registered mortgage appears in the EC, and in CERSAI too when CERSAI existed and was searched."""
            lender = lender or rng.choice(lenders)
            amount = int(round(value / 1.08 ** ((AS_OF - created).days / YEAR) * rng.uniform(0.2, 0.5), -3))
            row = {"lender_id": lender, "amount_inr": amount, "released_on": released}
            if ec:
                ref = f"{sro}-M-{created.year}-{next(self.serial):05d}"
                rows.append(row | {"reference_no": ref, "source": "EC", "created_on": created})
            if cersai and created >= CERSAI_FROM:
                filed = created + timedelta(days=rng.randint(0, 20) if ec else 0)
                ref = f"CERSAI-{400_000_000_000 + next(self.serial)}"
                rows.append(row | {"reference_no": ref, "source": "CERSAI", "created_on": filed})

        dates = [deed["deed_date"] for deed in deeds]
        periods = list(zip(dates, dates[1:] + [AS_OF]))  # who held it when: deed to deed, then latest deed to today
        for _ in range(rng.choice((0, 0, 1, 1, 2))):  # ordinary loans, repaid before the period ends
            start, end = rng.choice(periods)
            if (end - start).days > 400:
                created = start + timedelta(days=rng.randint(30, (end - start).days - 250))
                loan(created, created + timedelta(days=rng.randint(180, (end - created).days - 10)))
        if "UNRELEASED_CHARGE" in codes:  # taken before a sale or gift, repaid only after it
            options = [
                i
                for i in range(1, len(deeds))
                if deeds[i]["kind"] in ("SALE", "GIFT") and (dates[i] - dates[i - 1]).days >= 120
            ]
            if options:
                i = rng.choice(options)
                before, deed = dates[i - 1], dates[i]
                created = before + timedelta(days=rng.randint(30, (deed - before).days - 60))
                loan(created, deed + timedelta(days=rng.randint(1, min(400, (AS_OF - deed).days - 1))))
            else:
                codes.discard("UNRELEASED_CHARGE")
        if "LIEN_MISMATCH" in codes:  # an equitable mortgage: CERSAI records it, the EC never does
            windows = [
                (max(start, CERSAI_FROM) + timedelta(days=30), end - timedelta(days=30)) for start, end in periods
            ]
            if windows := [(a, b) for a, b in windows if (b - a).days >= 250]:
                a, b = rng.choice(windows)
                created = a + timedelta(days=rng.randint(0, (b - a).days - 200))
                loan(created, created + timedelta(days=rng.randint(120, (b - created).days)), False, hidden_lender)
            else:
                codes.discard("LIEN_MISMATCH")
        if "ACTIVE_CHARGE" in codes:  # taken after the latest deed and still running
            latest = deeds[-1]["deed_date"]
            loan(latest + timedelta(days=rng.randint(30, (AS_OF - latest).days - 30)), None)
        return rows

    # ---- outcomes and labels ----

    def outcome(self, district: str, codes: set[str], thin: bool, holders: int, value: float) -> bool:
        """Draw the true dispute outcome from the hidden model (§10)."""
        defects = sum(DEFECT_LOGIT[code] for code in codes)
        defects += sum(weight for (a, b), weight in INTERACTION_LOGIT.items() if a in codes and b in codes)
        logit = BASE_LOGIT + DISTRICT_PRIOR[district] + defects * value / STAKES_INR
        logit += THIN_LOGIT * thin + CO_OWNER_LOGIT * max(0, holders - 2) + self.rng.gauss(0, NOISE_SD)
        return self.rng.random() < 1 / (1 + math.exp(-logit))

    def label_all(self) -> None:
        """Gold parcels keep their true outcome; every other label flips with probability LABEL_NOISE."""
        rng = self.rng
        ranked = sorted(self.outcomes, key=lambda outcome: (outcome[1], rng.random()))  # by district, shuffled within
        k = min(GOLD_COUNT, len(ranked))
        gold = {ranked[i * len(ranked) // k][0] for i in range(k)}  # every n-th: each district gets its share
        for ulpin, _, disputed in self.outcomes:
            label = disputed if ulpin in gold else disputed != (rng.random() < LABEL_NOISE)
            self.world.labels[ulpin] = (label, ulpin in gold)
