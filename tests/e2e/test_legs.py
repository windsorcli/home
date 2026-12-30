"""Each Chainsaw test is in a CI leg of legs.yaml, and each leg facet has a test."""

import json
import subprocess
import unittest
from pathlib import Path

E2E = Path(__file__).resolve().parent
FACETS = E2E.parents[1] / "contexts" / "_template" / "facets"


def read(path):
    return json.loads(subprocess.check_output(["yq", "-o=json", ".", str(path)]))


class LegsTest(unittest.TestCase):
    def setUp(self):
        self.in_legs = [facet for leg in read(E2E / "legs.yaml").values() for facet in leg["facets"]]
        self.tests = sorted(E2E.glob("*/chainsaw-test.yaml"))

    def test_each_leg_facet_has_a_chainsaw_test(self):
        for facet in self.in_legs:
            with self.subTest(facet=facet):
                self.assertTrue(
                    (E2E / facet / "chainsaw-test.yaml").is_file(),
                    f"tests/e2e/legs.yaml names {facet}, but tests/e2e/{facet} has no chainsaw-test.yaml.",
                )

    def test_each_chainsaw_test_has_a_facet_label_in_a_leg(self):
        for test in self.tests:
            name = test.relative_to(E2E.parents[1])
            facet = read(test).get("metadata", {}).get("labels", {}).get("facet")
            with self.subTest(test=str(name)):
                self.assertTrue(
                    facet and (FACETS / f"{facet}.yaml").is_file(),
                    f"{name}: set the facet label to a facet in contexts/_template/facets, not '{facet}'.",
                )
                self.assertIn(
                    facet,
                    self.in_legs,
                    f"{name}: add '{facet}' to a leg in tests/e2e/legs.yaml, or no CI job runs the test.",
                )


if __name__ == "__main__":
    unittest.main()
