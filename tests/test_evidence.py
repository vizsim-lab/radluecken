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
        (8, "regulatory--no-motor-vehicles--g1", "2022-01-01", 13.33540, 52.54103),
        (9, "regulatory--no-motor-vehicles--g1", "2026-01-01", 13.33560, 52.54103),
        (10, "regulatory--no-entry--g1", "2023-01-01", 13.3263, 52.5094),  # 40 m beyond the stretch
        (11, "regulatory--bicycles-only--g1", "2026-01-01", 13.3263, 52.5093),  # there, too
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


def test_signs_that_answer_the_question_either_way(signs):
    near, far = gap(), street(gates={"in": [[13.325, 52.508, 34]], "out": [[13.3262, 52.5093, 34]]})
    evidence.add_signs([near, far], signs)
    # "No motor vehicles" 7 m from the gap, not the one 20 m away; "no entry" where the street really ends.
    assert [(s["number"], s["id"]) for s in near["look_at"]] == [("260", "8")]
    assert [(s["number"], s["id"]) for s in far["look_at"]] == [("267", "10")]
    assert (far["look_at"][0]["lon"], far["look_at"][0]["lat"]) == (13.3263, 52.5094)
    assert far["cycleway_signs"] == ["237"]  # not the 240 where the street begins
    assert "cycleway_signs" not in near


def test_missing_sign_files_are_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        evidence.read_signs(tmp_path, date(2026, 12, 19))
