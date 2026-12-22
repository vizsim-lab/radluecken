import pytest
from world import World


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def street(world):
    """A street of 1,000 m with a hole from 480 to 520 m, and 1.7 km the long way round."""
    world.way([(0, 0), (240, 0), (480, 0)], highway="residential", name="Hauptstraße")
    world.way([(520, 0), (760, 0), (1000, 0)], highway="residential", name="Hauptstraße")
    world.way([(480, 0), (480, 800), (520, 800), (520, 0)], highway="residential", name="Umweg")
    world.ride([(0, 0), (480, 0), (520, 0), (1000, 0)], there=80, back=60)
    return world
