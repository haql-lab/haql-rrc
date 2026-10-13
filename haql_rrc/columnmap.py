"""RRC column auto-detection.

Given a PR-shaped CSV header, guess which columns play which role on the form.
This is deliberately conservative: a role the tool cannot assign at reasonable
confidence is left *unmapped* and the embedding rule is skipped. Nothing is
guessed silently — the CLI prints what was mapped and what was not, so a human
can override it.

These are the only roles that matter for filing, so the name set is small and
specific:

* ``operator``   — P-5 operator number
* ``district``   — RRC district number
* ``oil_code``/``oil_volume``     — oil disposition code + volume
* ``gas_code``/``gas_volume``     — gas disposition code + volume
* ``remarks``    — free-text remarks column (needed for the flare rule)
* ``corrected``  — the printed "Corrected Report" checkbox
"""

from __future__ import annotations

from .rules import RRCColumns

# Word-splitting stops: anything outside these becomes a word boundary.
_STOP = set("_ -/()[]#.&,")

# Explicit labels, normalised, that identify a column's role outright.
_EXACT_CLAIMS = {
    "oil_code": {"oildispositioncode", "oilgasdispositioncode", "oilqtycode"},
    "gas_code": {"gasdispositioncode"},
}

# Per-role key tokens. Each entry is (key, whole_word_only): when True the key
# must be its own word (so "oil" matches "OIL VOLUME" but not "OIL_WELL"); when
# False it is a containment match on the normalised name.
_NORM_KEYS: dict[str, tuple[tuple[str, bool], ...]] = {
    "operator": (
        ("p5operator", False), ("operatorno", False), ("operator", False),
        ("p5no", False), ("opno", False),
    ),
    "district": (
        ("rrcdistrict", False), ("districtrrc", False), ("districtno", False),
        ("district", False), ("dist", False),
    ),
    "oil_code": (
        ("oilgasdispositioncode", False), ("oildispositioncode", False),
        ("oildispcode", False), ("oilcode", False),
    ),
    "gas_code": (
        ("gasdispositioncode", False), ("gasdispcode", False),
        ("gascode", False),
    ),
    "oil_volume": (
        ("oilbbl", False), ("oilbarrel", False), ("oilcond", False),
        ("oildispvol", False), ("oildispvolume", False),
        ("oildispositionvolume", False), ("oildisp", False),
        ("oildisposition", False), ("oilvolume", False), ("oilvol", False),
        ("oil", True),
    ),
    "gas_volume": (
        ("gasmcf", False), ("gasmmcf", False), ("gasdispvol", False),
        ("gasdispvolume", False), ("gasdispositionvolume", False),
        ("gasdisp", False), ("gasdisposition", False), ("gasvolume", False),
        ("gasvol", False), ("casingheadgas", False), ("gas", True),
    ),
    "remarks": (
        ("remarkscomment", False), ("remarks", False), ("remark", False),
        ("comments", False), ("notes", False),
    ),
    "corrected": (
        ("correctedreport", False), ("correctedflag", False),
        ("corrected", False), ("correctreport", False),
    ),
}

# Role evaluation order: gas before oil, more-specific before less, so a shared
# "Disposition Code" column is claimed by whichever fluid owns it.
_COLUMN_ROLES = (
    "gas_code", "gas_volume", "oil_code", "oil_volume",
    "operator", "district", "corrected", "remarks",
)

# Words that disqualify a fluid-volume candidate: on-hand stock, formation
# volume, per-period fields. These are volume columns too, but they are NOT the
# monthly disposition volume.
_BLOCKED_WORDS = {
    "on", "hand", "begin", "beginning", "start", "end", "ending", "stock",
    "opening", "closing", "formation", "formed", "month", "opening",
}


def _norm(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def _words(name: str) -> set[str]:
    for ch in _STOP:
        name = name.replace(ch, " ")
    return {w for w in name.lower().split() if w}


def _key_in(name: str, key: str) -> bool:
    return key in _norm(name)


def _blocked(name: str, key: str) -> bool:
    """Disqualify a fluid key when the column is really an on-hand/formation
    stock or period field rather than the disposition volume."""
    words = _words(name)
    return bool(words & _BLOCKED_WORDS)


def map_rrc_columns(columns: list[str]) -> RRCColumns:
    """Propose an ``RRCColumns`` mapping from a header list.

    Returns only confidently-guessed fields; everything else stays ``None`` and
    the embedding rules skip it. Gun-shy by design: a confidently wrong oil
    column turns every filing finding into a wrong finding.
    """
    normed = {c: _norm(c) for c in columns}
    picks: dict[str, str] = {}

    def claim(role: str, column: str) -> None:
        if role not in picks:
            picks[role] = column

    # 1. Exact labels first — the column name is the role outright.
    for c, n in normed.items():
        for role, exacts in _EXACT_CLAIMS.items():
            if n in exacts:
                claim(role, c)

    # 2. Token containment with longest-key precedence; a fluid volume key must
    #    be a whole word and not sit near on-hand/formation words.
    for role in _COLUMN_ROLES:
        rules = _NORM_KEYS[role]
        best_col: str | None = None
        best_len = -1
        for c in columns:
            if c in picks.values():
                continue
            n = normed[c]
            for key, whole_word in rules:
                if whole_word and key not in _words(c):
                    continue
                if not whole_word and key not in n:
                    continue
                if role.endswith("_volume") and _blocked(c, key):
                    continue
                if len(key) > best_len:
                    best_len = len(key)
                    best_col = c
                    break
        if best_col is not None:
            claim(role, best_col)

    # 3. Reconcile the unqualified "Disposition Code" column. On a single-fluid
    #    PR there is one code column and it is the oil code; when a gas
    #    disposition column exists the unambiguous "Disposition Code" is the
    #    oil one by process of elimination.
    plain = next(
        (c for c in columns if _norm(c) in ("dispositioncode", "dispcod", "dispcode")),
        None,
    )
    if plain is not None and plain not in picks.values():
        claim("oil_code", plain)

    return RRCColumns(
        operator=picks.get("operator"),
        district=picks.get("district"),
        oil_code=picks.get("oil_code"),
        oil_volume=picks.get("oil_volume"),
        gas_code=picks.get("gas_code"),
        gas_volume=picks.get("gas_volume"),
        remarks=picks.get("remarks"),
        corrected=picks.get("corrected"),
    )


def mapped_fields(rrc: RRCColumns) -> dict[str, str]:
    """Map ``role -> column`` for every field that got a column."""
    return {
        field: getattr(rrc, field)
        for field in (
            "operator", "district", "oil_code", "oil_volume", "gas_code",
            "gas_volume", "remarks", "corrected",
        )
        if getattr(rrc, field)
    }