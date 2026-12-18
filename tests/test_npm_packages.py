# SPDX-License-Identifier: Apache-2.0
"""Keep the published @bendeda npm packages consistent with the repository."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {
    "model-vectors": ("bendeda-model-vectors", "tools/model_vectors.mjs"),
    "law-eval": ("bendeda-law-eval", "tools/law_eval.mjs"),
    "check-layout": ("bendeda-check-layout", "tools/check_layout.mjs"),
}


def pyproject_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version = "([^"]+)"', text, re.MULTILINE)
    if not match:
        raise AssertionError("pyproject.toml has no project version")
    return match.group(1)


class TestNpmPackages(unittest.TestCase):
    def test_each_package_declares_its_identity_and_public_access(self) -> None:
        for slug, (bin_name, _) in PACKAGES.items():
            with self.subTest(package=slug):
                meta = json.loads((ROOT / "npm" / slug / "package.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["name"], f"@bendeda/{slug}")
                self.assertEqual(meta["license"], "Apache-2.0")
                self.assertEqual(meta["publishConfig"]["access"], "public")
                self.assertEqual(meta["repository"]["directory"], f"npm/{slug}")
                self.assertEqual(meta["engines"]["node"], ">=22")
                self.assertNotIn("dependencies", meta)
                self.assertEqual(list(meta["bin"]), [bin_name])
                self.assertTrue((ROOT / "npm" / slug / "README.md").is_file())
                self.assertTrue((ROOT / "npm" / slug / "LICENSE").is_file())

    def test_package_versions_match_the_python_package(self) -> None:
        expected = pyproject_version()
        for slug in PACKAGES:
            with self.subTest(package=slug):
                meta = json.loads((ROOT / "npm" / slug / "package.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["version"], expected)

    def test_bin_entries_are_executable_sources_with_spdx_headers(self) -> None:
        for slug, (_, shim) in PACKAGES.items():
            with self.subTest(package=slug):
                meta = json.loads((ROOT / "npm" / slug / "package.json").read_text(encoding="utf-8"))
                # A leading ./ makes npm print an "invalid and removed" warning on publish.
                for bin_name, bin_target in meta["bin"].items():
                    self.assertFalse(bin_target.startswith("./"), f"{bin_name} starts with ./")
                target = meta["bin"][next(iter(meta["bin"]))]
                path = (ROOT / "npm" / slug / target).resolve()
                self.assertTrue(path.is_file(), f"{path} is missing")
                text = path.read_text(encoding="utf-8")
                self.assertTrue(text.startswith("#!/usr/bin/env node\n"))
                self.assertIn("SPDX-License-Identifier: Apache-2.0", text[:400])
                self.assertIn(target.removeprefix("./"), meta["files"])
                self.assertTrue((ROOT / "npm" / slug / "index.mjs").is_file())

    def test_repository_shims_point_at_the_published_packages(self) -> None:
        for slug, (_, shim) in PACKAGES.items():
            with self.subTest(package=slug):
                text = (ROOT / shim).read_text(encoding="utf-8")
                self.assertIn(f"../npm/{slug}/cli.mjs", text)
                self.assertIn("SPDX-License-Identifier: Apache-2.0", text[:400])

    def test_each_package_has_node_tests(self) -> None:
        for slug in PACKAGES:
            with self.subTest(package=slug):
                tests = sorted((ROOT / "npm" / slug / "test").glob("*.test.mjs"))
                self.assertTrue(tests, f"npm/{slug}/test has no .test.mjs file")
                for test_file in tests:
                    self.assertIn(
                        "SPDX-License-Identifier: Apache-2.0",
                        test_file.read_text(encoding="utf-8")[:400],
                    )


if __name__ == "__main__":
    unittest.main()
