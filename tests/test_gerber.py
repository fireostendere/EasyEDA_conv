"""Gerber and drill files as areas, each against what its figures measure on paper."""

import math

import pytest
import shapely

from easyeda_conv import gerber

HEAD = "%FSLAX46Y46*%\n%MOMM*%\n%LPD*%\n"


def mm(*spots: tuple[float, float]) -> list[str]:
    return [f"X{round(x * 1e6)}Y{round(y * 1e6)}" for x, y in spots]


def test_apertures_of_every_form():
    a, b = mm((0, 0), (10, 0))
    circle = gerber.picture(f"{HEAD}%ADD10C,2*%\nD10*\n{a}D03*\nM02*")
    assert circle.area == pytest.approx(math.pi, abs=3e-3) and circle.bounds == pytest.approx((-1, -1, 1, 1))
    line = gerber.picture(f"{HEAD}%ADD10C,2*%\nD10*\n{a}D02*\n{b}D01*\nM02*")
    assert line.area == pytest.approx(20 + math.pi, abs=3e-3)
    assert gerber.picture(f"{HEAD}%ADD11O,3X1*%\nD11*\n{a}D03*\nM02*").area == pytest.approx(2 + math.pi / 4, abs=2e-3)
    # a rectangle turned by 90 degrees beside a circle, sizes given as sums; an outline
    macro = "%AMMine*0 a remark*21,1,$1,$2,0,0,90*1,1,$1-$2,5,0*%"
    mine = gerber.picture(f"{HEAD}{macro}\n%ADD12Mine,3X1*%\nD12*\n{a}D03*\nM02*")
    assert mine.area == pytest.approx(3 + math.pi, abs=3e-3) and mine.bounds == pytest.approx((-0.5, -1.5, 6, 1.5))
    corner = gerber.picture(f"{HEAD}%AMTri*4,1,3,0,0,2,0,0,2,0,0,0*%\n%ADD13Tri*%\nD13*\n{b}D03*\nM02*")
    assert corner.area == pytest.approx(2) and corner.bounds == pytest.approx((10, 0, 12, 2))


def test_apertures_in_inches():
    """Altium writes a rounded land as a macro, with the sizes in it as the file counts."""
    form = "%AMRound*21,1,0.0217,0.0276,0,0,90.0*21,1,0.0178,0.0315,0,0,90.0*1,1,0.0039,0.0138,0.0089*1,1,0.0039,0.0138,-0.0089*1,1,0.0039,-0.0138,-0.0089*1,1,0.0039,-0.0138,0.0089*%"
    made = gerber.picture(f"%FSLAX24Y24*%\n%MOIN*%\n{form}\n%ADD10Round*%\n%ADD11P,0.1X4X45*%\nD10*\nX0Y0D03*\nD11*\nX10000Y0D03*\nM02*")
    land, square = sorted(shapely.get_parts(made), key=lambda part: part.bounds)
    assert land.bounds == pytest.approx((-0.4, -0.2756, 0.4, 0.2756), abs=1e-3) and land.area == pytest.approx(0.8 * 0.5512 - (4 - math.pi) * 0.05 ** 2, abs=2e-3)
    assert square.area == pytest.approx(2.54 ** 2 / 2)


def test_areas_with_arcs_and_what_is_taken_away():
    a, b, c, d = mm((0, 0), (4, 0), (4, 4), (0, 4))
    square = f"G36*\n{a}D02*\nG01*\n{b}D01*\n{c}D01*\n{d}D01*\n{a}D01*\nG37*\n"
    disc = f"%LPC*%\nG36*\n{mm((3, 2))[0]}D02*\nG75*\nG03*\n{mm((3, 2))[0]}I-1000000J0D01*\nG37*\n"
    assert gerber.picture(f"{HEAD}{square}{disc}M02*").area == pytest.approx(16 - math.pi, abs=3e-3)
    inches = "%FSLAX24Y24*%\n%MOIN*%\n%ADD10C,0.1*%\nD10*\nX10000Y0D03*\nM02*"
    assert gerber.picture(inches).bounds == pytest.approx((25.4 - 1.27, -1.27, 25.4 + 1.27, 1.27))
    with pytest.raises(ValueError, match="the order SRX2Y1"):
        gerber.picture(f"{HEAD}%SRX2Y1I5J0*%\nM02*")


def test_holes_slots_and_the_edge():
    text = "M48\nMETRIC\nT1C1.000\nT02C0.50000\n%\nG90\nT1\nX1.0Y1.0\nX5.0Y1.0G85X7.0Y1.0\nT02\nX9Y1\nM30\n"
    assert gerber.drilled(text).area == pytest.approx(math.pi / 2 + 2 + math.pi / 16, abs=3e-3)
    with pytest.raises(ValueError, match="M15"):
        gerber.drilled("METRIC\nT1C1\nT1\nM15\n")
    def ring(x0, y0, x1, y1):
        spots = mm((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))
        return "".join(f"{s}D0{1 if i else 2}*\n" for i, s in enumerate(spots))
    edge = f"{HEAD}%ADD10C,0.1*%\nD10*\n{ring(0, 0, 10, 10)}{ring(2, 2, 6, 6)}{ring(3, 3, 4, 4)}M02*"
    assert gerber.surface(edge).area == pytest.approx(100 - 16 + 1, abs=0.5)  # a board in the cut-out of another


def test_how_far_two_pictures_lie_apart():
    def at(x, size=1.0, hole=0.0):
        cut = f"%LPC*%\n%ADD11C,{hole}*%\nD11*\n{mm((x, 0))[0]}D03*\n" if hole else ""
        return gerber.picture(f"{HEAD}%ADD10C,{size}*%\nD10*\n{mm((x, 0))[0]}D03*\n{cut}M02*")
    here = at(0)
    assert gerber.compare(here, at(0), 0.02).within == 0.001
    near = gerber.compare(here, at(0.008), 0.02)
    assert near.same and near.within == 0.01
    far = gerber.compare(here, at(0.03), 0.02)
    assert not far.same and far.within == 0.05 and far.more.area > 0 and far.less.area > 0
    filled = gerber.compare(at(0, hole=0.5), here, 0.02)  # every corner of what is new lies on what was there, its middle does not
    assert not filled.same and filled.less.is_empty and filled.within is None
    assert gerber.compare(here, gerber.picture(""), 0.02).less.area == pytest.approx(math.pi / 4, abs=2e-3)
