"""Which nets copper leaves open, on a board of two pads, a track and a via."""

from dataclasses import replace
from pathlib import Path

from easyeda_conv.board_reader import Pad, Segment, read_board
from easyeda_conv.connectivity import open_nets
from easyeda_conv.geom import Shape

FIXTURES = Path(__file__).parent / "fixtures"


def dot(x, owner="R1", via=False, net="A"):
    return Pad(owner, "1", net, None, Shape(((x, 0.0),), 0.5), (x, 0.0), 0.3, via=via)


def test_a_net_is_open_until_copper_joins_its_pads():
    board = replace(read_board(FIXTURES / "attiny85-arduino-clone-pcb.dipxml"), pads=[dot(0.0), dot(5.0, "R2")], segments=[], pours=[])
    layer = board.layers[0]
    assert open_nets(board) == {"A"}
    track = Segment("A", layer, 0.2, (0.0, 0.0), (5.0, 0.0), 0)
    assert open_nets(replace(board, segments=[track])) == set()
    assert open_nets(replace(board, segments=[replace(track, net="B")])) == {"A", "B"}  # copper of another net joins nothing
    assert open_nets(replace(board, segments=[track], pads=[*board.pads, dot(9.0, "via", True)])) == {"A"}  # a via off its net
    short = replace(track, a=(0.4, 0.0))  # it ends on the land, where there is one, and not at the hole
    assert open_nets(replace(board, segments=[short])) == set()
    assert open_nets(replace(board, segments=[short], pads=[replace(board.pads[0], lands={layer: None}), board.pads[1]])) == {"A"}
