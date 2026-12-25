import hashlib
import json
import re
import unittest
from collections import Counter

import probe as p


class Checks(unittest.TestCase):
    def test_fixed(self):
        self.assertEqual(
            Counter(x["seed"] for x in p.COMPANIES), {"BJ": 10, "SH": 10, "US": 20}
        )
        self.assertEqual(len({x["name"] for x in p.COMPANIES}), 40)
        self.assertEqual(
            Counter(x["region"] for x in p.QUERIES), dict.fromkeys(p.REGIONS, 10)
        )
        for q in p.QUERIES:
            self.assertTrue(re.search(q["pattern"], q["positive"], re.IGNORECASE))
            self.assertFalse(re.search(q["pattern"], q["negative"], re.IGNORECASE))

    def test_scope(self):
        self.assertEqual(p.regions("Shanghai; Beijing"), {"BJ", "SH"})
        self.assertEqual(p.regions("New York, NY", True), {"RM"})
        self.assertEqual(p.regions("San Francisco, CA"), {"US"})
        self.assertEqual(p.regions("Toronto, Canada"), set())
        self.assertEqual(p.regions("Remote - United States"), {"RM"})

    def test_postings(self):
        self.assertFalse(p.listed("ash", {"isListed": False}))
        self.assertFalse(p.listed("gh", {"internal_job_id": None}))
        self.assertFalse(p.listed("hima", {"expiryDate": 1}))
        self.assertTrue(p.listed("ash", {"isListed": True}))
        self.assertFalse(p.is_url("javascript:alert(1)"))

    def test_bad_responses(self):
        self.assertRaises(
            ValueError, p.unpack, "gh", {"jobs": [], "meta": {"total": 9}}
        )
        self.assertRaises(ValueError, p.unpack, "ash", {"error": 1})
        self.assertFalse(p.complete("lever", [], False))
        self.assertFalse(p.complete("hima", [{}], True))

    def test_quality(self):
        x = p.normalize(
            "ash",
            {
                "title": "Developer",
                "isListed": True,
                "location": "Beijing",
                "descriptionPlain": "Python, 3+ years",
                "jobUrl": "https://jobs.ashbyhq.com/sample/one",
            },
        )
        self.assertTrue(x["skill"] and x["years"])
        self.assertFalse(x["pay"])
        self.assertEqual(x["area"], {"BJ"})


class Evidence(unittest.TestCase):
    """Check the archived observations without fetching any job pages."""

    @classmethod
    def setUpClass(cls):
        cls.runs = [
            json.loads((p.ROOT / f"round{i}.json").read_text(encoding="utf-8"))
            for i in (1, 2)
        ]
        cls.coverage = p.read("coverage.csv")

    def test_inputs_and_registry(self):
        registry = p.read("sources.csv")
        index = {x["source"]: x for x in registry}
        self.assertEqual(len(index), len(registry))
        for i, run in enumerate(self.runs, 1):
            for name in ("queries.csv", "companies.csv"):
                raw = (p.ROOT / name).read_bytes().replace(b"\r\n", b"\n")
                self.assertEqual(run["inputs"][name], hashlib.sha256(raw).hexdigest())
            total = 0
            for src in run["sources"]:
                row = index[src["name"]]
                self.assertEqual(row["url"], src["endpoint"])
                if "stats" not in src:
                    self.assertFalse(row[f"r{i}_n"])
                    continue
                n = src["stats"]["n"]
                total += n
                self.assertEqual(int(row[f"r{i}_n"]), n)
                self.assertEqual(
                    src["rows"],
                    n + src["filtered"] + src["missing_id"] + src["repeated"],
                )
                if i == 2:
                    for key in p.REGIONS:
                        self.assertEqual(int(row[key]), src["areas"][key])
                    for key in ("pay", "years", "skill"):
                        self.assertEqual(int(row[key]), src["stats"][key])
            self.assertEqual(total, sum(v["n"] for v in run["provider"].values()))
            self.assertEqual(total, {1: 8057, 2: 14397}[i])

    def test_comparable_payloads(self):
        first, second = [
            {s["name"]: s for s in run["sources"] if s.get("stats", {}).get("n")}
            for run in self.runs
        ]
        common = first.keys() & second.keys()
        self.assertEqual((len(first), len(second), len(common)), (33, 36, 33))
        self.assertEqual(
            sum(first[k]["full"] and second[k]["full"] for k in common), 28
        )
        for k in common:
            for field in ("endpoint", "digest", "ids"):
                self.assertEqual(first[k][field], second[k][field])

    def test_query_counts_and_review(self):
        self.assertCountEqual(
            [q["id"] for q in p.QUERIES], [c["id"] for c in self.coverage]
        )
        for c in self.coverage:
            key = c["id"]
            for i, run in enumerate(self.runs, 1):
                hits = run["queries"][key]
                self.assertEqual(int(c[f"r{i}_keyword"]), hits["literal"])
                self.assertEqual(int(c[f"r{i}_expanded"]), hits["expanded"])
            for name in self.runs[1]["provider"]:
                self.assertEqual(int(c["r2_" + name]), hits["channels"].get(name, 0))
            statuses = self.runs[1]["review"]["by_query"][key]
            n = min(3, hits["expanded"])
            self.assertEqual(sum(statuses.values()), n)
            self.assertEqual(int(c["sample_n"]), n)
            role, cta = c["role_flags"], c["cta_flags"]
            self.assertEqual((len(role), len(cta)), (n, n))
            self.assertEqual(role.count("Y"), int(c["role_area_ok"]))
            direct = statuses.get("title_and_cta", 0)
            self.assertEqual(int(c["title_cta_direct"]), direct)
            redirects = int(c["redirect_confirmed"])
            self.assertLessEqual(redirects, statuses.get("301", 0))
            self.assertEqual(cta.count("Y"), direct + redirects)
            self.assertEqual(
                sum(a == b == "Y" for a, b in zip(role, cta, strict=True)),
                int(c["role_area_and_cta"]),
            )

    def test_market_totals(self):
        for regions, expected in [
            (("BJ", "SH"), (5, 28, 17)),
            (("US", "RM"), (19, 57, 23)),
        ]:
            rows = [c for c in self.coverage if c["area"] in regions]
            self.assertEqual(len(rows), 20)
            self.assertEqual(
                (
                    sum(int(c["r2_expanded"]) >= 3 for c in rows),
                    sum(int(c["sample_n"]) for c in rows),
                    sum(int(c["role_area_and_cta"]) for c in rows),
                ),
                expected,
            )


if __name__ == "__main__":
    unittest.main()
