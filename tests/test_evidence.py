from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from records import gap, street

from radluecken import evidence

FREE = "complementary--except-bicycles--g1"
SHARED = "regulatory--shared-path-pedestrians-and-bicycles--g1"


@pytest.fixture
def signs(tmp_path):
    rows = [
        (1, FREE, "2026-06-01", 13.32505, 52.50805),  # at the oneway street
        (2, SHARED, "2026-06-01", 13.32505, 52.50805),  # there too, but says nothing about the direction
        (3, SHARED, "2026-08-01", 13.33540, 52.54103),  # 7 m from the gap
        (4, SHARED, "2026-09-01", 13.33560, 52.54103),  # the same sign again, further away
        (5, "regulatory--maximum-speed-limit-30--g1", "2026-08-01", 13.3353, 52.54103),
        (6, FREE, "2021-01-01", 13.3353, 52.54103),  # not seen for years
        (7, FREE, "2026-01-01", 13.3400, 52.54103),  # 300 m away
    ]
    ids, values, seen, lon, lat = zip(*rows)
    pq.write_table(
        pa.table(
            {
                "id": pa.array(ids, pa.int64()),
                "value": values,
                "last_seen_at": seen,
                "geometry": pa.array(shapely.to_wkb(shapely.points(lon, lat)).tolist(), pa.binary()),
            }
        ),
        tmp_path / "mapillary_traffic-signs_DE-BE_latest.parquet",
    )
    return evidence.read_signs(tmp_path, date(2026, 12, 19))


def test_signs_near_a_finding(signs):
    records = [gap(), street()]
    assert evidence.add_signs(records, signs) == 2
    assert [(s["number"], s["id"]) for s in records[0]["signs"]] == [("240", "3")]
    assert [(s["number"], s["id"]) for s in records[1]["signs"]] == [("1022-10", "1")]


def test_missing_sign_files_are_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        evidence.read_signs(tmp_path, date(2026, 12, 19))


def image(number, captured, dx=0.0, dy=0.0, angle=0.0, pano=False):
    return {
        "id": number,
        "captured_at": captured,
        "compass_angle": angle,
        "is_pano": pano,
        "computed_geometry": {"type": "Point", "coordinates": [13.4 + dx, 52.5 + dy]},
    }


@pytest.mark.parametrize(
    ("images", "best"),
    [
        ([], None),
        ([image("old", 1), image("new", 2)], "new"),
        # 22 m south of the spot: looking north sees it, looking south does not.
        ([image("sees", 1, dy=-0.0002, angle=10), image("newer, looks away", 2, dy=-0.0002, angle=180)], "sees"),
        ([image("panorama", 3, dy=-0.0002, angle=180, pano=True), image("sees", 1, dy=-0.0002, angle=350)], "panorama"),
        ([image("looks away", 2, dy=-0.0002, angle=180)], None),
    ],
)
def test_the_newest_image_that_sees_the_spot(images, best):
    found = evidence.newest_looking_at(images, 13.4, 52.5)
    assert (found and found["id"]) == best


class Session:
    """Mapillary as documented: images of a detection by its id, images in a bounding box."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def get(self, url, params, timeout):
        self.calls.append((url, params))
        status, body = self.answers.pop(0)
        return type(
            "Response",
            (),
            {"status_code": status, "text": str(body), "json": lambda _: body, "raise_for_status": lambda _: None},
        )()


def test_an_image_with_the_sign_comes_first():
    record = gap(signs=[{"number": "240", "metres": 7, "last_seen": "2026-08-01", "id": "3"}])
    session = Session(
        [(200, {"id": "3", "images": {"data": [{"id": "a", "captured_at": 1000}, {"id": "b", "captured_at": 2000}]}})]
    )
    assert evidence._image(session, record) == {"id": "b", "date": "1970-01-01", "sign": "240"}


def test_without_a_sign_the_box_around_the_spot_is_searched(monkeypatch):
    monkeypatch.setattr(evidence.time, "sleep", lambda s: None)
    session = Session([(429, {}), (200, {"data": []})])
    assert evidence._image(session, gap()) is None
    url, params = session.calls[1]
    west, south, east, north = (float(v) for v in params["bbox"].split(","))
    assert url == "https://graph.mapillary.com/images"
    assert west < 13.3353 < east and south < 52.54103 < north
    assert (east - west) * (north - south) < 0.01  # the limit of the API


def test_a_token_for_something_else_is_never_sent():
    with pytest.raises(ValueError, match="no Mapillary token"):
        evidence.add_images([gap()], "mrt_test")
