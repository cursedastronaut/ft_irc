"""Check that the 42 README and its local reproduction references stay usable."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()


class Readme(unittest.TestCase):
    def test_project_identity_and_required_sections(self):
        self.assertEqual(README.splitlines()[0],
                         "*This project has been created as part of the 42 curriculum "
                         "by galmarti, vcucuiet, and nd-angel.*")
        for heading in ("## Description", "## Instructions", "## Resources", "### AI use"):
            self.assertIn(heading, README.splitlines())

    def test_local_references_and_test_commands_exist(self):
        links = re.findall(r"\[[^\]]+\]\(([^)#]+)\)", README)
        paths = [link for link in links if "://" not in link]
        paths.extend(re.findall(r"python3 (tests/[\w./-]+\.py)", README))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file(), path)


if __name__ == "__main__":
    unittest.main()
