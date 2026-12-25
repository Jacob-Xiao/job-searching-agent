import json
import unittest
from pathlib import Path


class MainlandChecks(unittest.TestCase):
    def test_scope(self) -> None:
        from mainland import local_city

        self.assertEqual(
            local_city({"country": "cn", "city": "Shanghai", "remote": False}), "SH"
        )
        self.assertEqual(
            local_city({"country": "cn", "city": "北京市", "remote": False}), "BJ"
        )
        self.assertFalse(
            local_city({"country": "us", "city": "Shanghai", "remote": False})
        )
        self.assertFalse(
            local_city({"country": "cn", "city": "Shanghai", "remote": True})
        )

    def test_archive_totals(self) -> None:
        root = Path(__file__).parent
        first = json.loads((root / "mainland.json").read_text(encoding="utf-8"))[
            "requests"
        ]
        second = json.loads(
            (root / "mainland_details.json").read_text(encoding="utf-8")
        )["boards"]
        self.assertEqual(sum(x["status"] == 200 for x in first), 21)
        self.assertEqual(sum(x["local"] for x in first), 184)
        self.assertEqual(sum(x["same_id_city"] for x in second.values()), 45)
        archive = json.loads((root / "yubhub.json").read_text(encoding="utf-8"))[
            "cities"
        ]
        checks = json.loads((root / "yubhub_entries.json").read_text(encoding="utf-8"))
        self.assertEqual(sum(x["returned"] for x in archive.values()), 416)
        self.assertEqual(sum(x["accepted"] for x in archive.values()), 396)
        self.assertEqual(
            sum(x["opportunities"] for x in archive.values()),
            checks["unique"]["opportunities"],
        )
        self.assertTrue(
            all(
                x["rights_ok"]
                and x["shape_ok"]
                and sum(x["modes"].values()) == x["accepted"]
                for x in archive.values()
            )
        )
        cases = [v for c in archive.values() for v in c.get("title_only", {}).values()]
        self.assertEqual(len(cases), 20)
        self.assertEqual(sum(v["all"] >= 3 for v in cases), 5)
        self.assertEqual(sum(v["confirmed_local"] >= 3 for v in cases), 1)
        self.assertEqual(len(checks["rows"]), 10)
        self.assertEqual(
            sum(x["verdict"].startswith("matched") for x in checks["rows"]), 5
        )
