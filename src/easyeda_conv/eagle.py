"""The clearances of an Eagle board, of which KiCad's importer takes one number. Read from the board's own file."""

from __future__ import annotations

import re
from itertools import combinations_with_replacement
from pathlib import Path

from .altium import KINDS, Clearances
from .xml_load import parse_xml, read_bytes

SORTS = {"Track": "Wire", "Region": "Wire", "Poly": "Wire", "SMDPad": "Pad", "THPad": "Pad", "Via": "Via"}  # what Eagle calls them
RINGS = ("rlMinPadTop", "rlMinPadInner", "rlMinPadBottom", "rlMinViaOuter", "rlMinViaInner")  # copper around a plated hole
UNITS = {"": 1.0, "mm": 1.0, "mil": 0.0254, "inch": 25.4, "mic": 0.001}
USUAL = "8mil"  # of a new board
DOCTYPE = re.compile(rb"<!DOCTYPE eagle SYSTEM [\"']eagle\.dtd[\"']>")


def clearances(board: Path) -> Clearances | None:
    """None for a file that is no XML, as Eagle wrote it up to version 5. The larger of the design rules and of the net
    classes goes, and between two classes without a gap of their own the larger of theirs."""
    data = read_bytes(board)
    if b"<eagle" not in data[:1000]:
        return None
    tree = parse_xml(DOCTYPE.sub(b"", data, count=1))
    rules = {p.get("name"): p.get("value") for p in tree.iterfind("drawing/board/designrules/param")}

    def mm(name: str) -> float:
        value = re.fullmatch(r"([\d.]+)\s*([a-z]*)", rules.get(name) or USUAL)
        if not value or value[2] not in UNITS:
            raise ValueError(f"{board.name}: the design rule {name} is {rules.get(name)}")
        return float(value[1]) * UNITS[value[2]]

    order = sorted(KINDS, key=lambda kind: ("Wire", "Pad", "Via").index(SORTS[kind]))
    drawn = {(a, b): mm(f"md{SORTS[a]}{SORTS[b]}") for a, b in combinations_with_replacement(order, 2)}
    named, gaps = {}, {}
    for one in tree.iterfind("drawing/board/classes/class"):
        named[one.get("number")] = one.get("name")
        gaps.update({(one.get("number"), c.get("class")): float(c.get("value") or 0) for c in one.iterfind("clearance")})
    usual = gaps.get(("0", "0"), 0.0)
    tables = {"": {pair: max(gap, usual) for pair, gap in drawn.items()}}
    for number, name in named.items():
        if number != "0" and (own := gaps.get((number, number), 0.0)) > usual:
            tables[f"A.hasNetclass('{name}')"] = {pair: max(gap, own) for pair, gap in drawn.items()}
    odd = [f"{gap:g} mm between the net classes {named.get(a)} and {named.get(b)}" for (a, b), gap in gaps.items() if a != b and gap
           and gap > max(usual, gaps.get((a, a), 0.0), gaps.get((b, b), 0.0), min(drawn.values()))]
    edge = mm("mdCopperDimension")  # 0 switches the check off; the hole of a screw is drawn in the layer of the board's outline
    # EasyEDA has one gap for all holes, and to that of a via Eagle keeps no more than its ring and the gap around the ring
    if edge > (plated := min(map(mm, RINGS)) + min(drawn.values())):
        odd.append(f"{edge:g} mm between copper and a hole that is not plated")
    limits = {"min_copper_edge_clearance": edge, "min_hole_to_hole": mm("mdDrill")} | ({"min_hole_clearance": min(edge, plated)} if edge else {})
    return Clearances(tables, odd, limits)
