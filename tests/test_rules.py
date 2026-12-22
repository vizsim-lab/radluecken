import pytest

from radluecken import rules
from radluecken.rules import (
    ACCESS,
    CONSTRUCTION,
    DISMOUNT,
    FOOTWAY,
    FORBIDDEN,
    MOTORWAY,
    ONEWAY,
    OPEN,
    STEPS,
    USE_SIDEPATH,
)


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"highway": "residential"}, (OPEN, OPEN)),
        ({"highway": "footway"}, (FOOTWAY, FOOTWAY)),
        ({"highway": "footway", "bicycle": "yes"}, (OPEN, OPEN)),
        ({"highway": "footway", "bicycle": "dismount"}, (DISMOUNT, DISMOUNT)),
        ({"highway": "path", "bicycle": "no"}, (FORBIDDEN, FORBIDDEN)),
        ({"highway": "steps"}, (STEPS, STEPS)),
        ({"highway": "steps", "ramp:bicycle": "yes"}, (OPEN, OPEN)),
        ({"highway": "motorway"}, (MOTORWAY, MOTORWAY)),
        ({"highway": "construction"}, (CONSTRUCTION, CONSTRUCTION)),
        ({"highway": "service", "access": "private"}, (ACCESS, ACCESS)),
        ({"highway": "service", "access": "no", "bicycle": "yes"}, (OPEN, OPEN)),
        ({"highway": "track", "motor_vehicle": "no"}, (OPEN, OPEN)),
        ({"highway": "secondary", "bicycle": "use_sidepath"}, (USE_SIDEPATH, USE_SIDEPATH)),
        # One direction on a lane of the road itself: the road stays open.
        ({"highway": "secondary", "bicycle": "use_sidepath", "cycleway:right": "track"}, (OPEN, OPEN)),
        ({"highway": "residential", "oneway": "yes"}, (OPEN, ONEWAY)),
        ({"highway": "residential", "oneway": "-1"}, (ONEWAY, OPEN)),
        ({"highway": "residential", "oneway": "yes", "oneway:bicycle": "no"}, (OPEN, OPEN)),
        ({"highway": "residential", "oneway": "yes", "cycleway": "opposite"}, (OPEN, OPEN)),
        ({"highway": "tertiary", "bicycle:backward": "use_sidepath"}, (OPEN, USE_SIDEPATH)),
    ],
)
def test_verdict(tags, expected):
    assert rules.verdict(tags) == expected


@pytest.mark.parametrize(
    ("tags", "stops"),
    [
        ({"barrier": "bollard"}, False),
        ({"barrier": "gate"}, False),
        ({"barrier": "gate", "access": "private"}, True),
        ({"barrier": "gate", "access": "private", "bicycle": "yes"}, False),
        ({"barrier": "fence"}, True),
        ({"barrier": "jersey_barrier", "bicycle": "yes"}, False),
        ({"barrier": "kissing_gate"}, True),
        ({"highway": "crossing"}, False),
    ],
)
def test_barriers(tags, stops):
    assert rules.barrier_blocks(tags) is stops
