import json
import unittest
from pathlib import Path


class Admission(unittest.TestCase):
    def test_observation_counts(self) -> None:
        archive = json.loads(
            Path(__file__).with_name("admission.json").read_text(encoding="utf-8")
        )
        before, after = archive["initial_check"], archive["recheck"]
        self.assertEqual(
            [x["ids_sha256"] for x in before["pages"]],
            [x["ids_sha256"] for x in after["pages"]],
        )
        self.assertEqual(sum(x["rows"] - x["overlap"] for x in after["pages"]), 40)
        self.assertEqual((before["safe_links"], after["safe_links"]), (0, 40))
        self.assertFalse(after["complete_snapshot"])
        self.assertEqual(len(after["details"]), 10)
        self.assertTrue(all(x["state"] == "verified" for x in after["details"]))

    def test_original_apply_url(self) -> None:
        from jobs.himalayas import valid_pair

        guid = "https://himalayas.app/companies/sample/jobs/test"
        self.assertTrue(valid_pair(guid, guid + "?utm_source=api"))
        for bad in (
            guid + "?utm_source=api&go=bad",
            guid + "2",
            guid + "#other",
            guid.replace("app/", "app.example/"),
        ):
            self.assertFalse(valid_pair(guid, bad))

    def test_utc8_alone_is_insufficient(self) -> None:
        from jobs import himalayas as admission

        self.assertFalse(
            admission.eligible(
                {"locationRestrictions": ["Philippines"], "timezoneRestrictions": [8]}
            )
        )
        self.assertFalse(
            admission.eligible(
                {"locationRestrictions": ["China"], "timezoneRestrictions": [-5]}
            )
        )
        self.assertTrue(
            admission.eligible(
                {"locationRestrictions": [], "timezoneRestrictions": [8]}
            )
        )
        self.assertFalse(admission.eligible({}))
