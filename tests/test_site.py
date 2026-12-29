"""The website repeats facts from this repository. Fail when they drift apart."""

import csv
import json
import re
import sys
import unittest
from collections import Counter
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from cross_examine import cross_examine  # noqa: E402

PAGE = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
TEXT = re.sub(r"<[^>]+>", "", PAGE)
CORE = json.loads((ROOT / "core" / "core.json").read_text(encoding="utf-8"))
DIRTY = ROOT / "tests" / "fixtures" / "cross_examine" / "dirty"


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.hrefs = [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if "href" in attrs:
            self.hrefs.append(attrs["href"])


class SiteTest(unittest.TestCase):
    def setUp(self):
        self.links = Links()
        self.links.feed(PAGE)

    def test_version(self):
        version = CORE["version"]
        self.assertIn(f'<span id="version">{version}</span>', PAGE)
        self.assertIn(f"(core {version})", PAGE)
        self.assertIn(f"# v{version}", PAGE)
        self.assertIn(f"<b>{version}</b>", PAGE)

    def test_core_entities_and_relations(self):
        cards = dict(re.findall(r'data-entity="(\w+)">(.*?)</div>', PAGE))
        self.assertEqual(set(cards), set(CORE["entities"]))
        self.assertIn(f"{len(cards)} 个核心实体", TEXT)
        for name, card in cards.items():
            shown = set(re.findall(r"<code>([a-z_]+)</code>", card))
            self.assertEqual(shown, set(CORE["entities"][name].get("relations", {})), name)

    def test_links(self):
        self.assertEqual(len(self.links.ids), len(set(self.links.ids)))
        for href in self.links.hrefs:
            if href.startswith("#"):
                self.assertIn(href[1:], self.links.ids)
            elif not href.startswith("https://"):
                self.assertTrue((ROOT / "site" / href).is_file(), href)
            match = re.search(r"ontology-core/(?:blob|tree)/main/(.+)", href)
            if match:
                self.assertTrue((ROOT / match.group(1)).exists(), href)

    def test_commands_name_existing_files(self):
        paths = re.findall(r"(?<![\w/-])(?:tools|examples|tests)/[\w./-]*\w", TEXT)
        self.assertTrue(paths)
        for path in paths:
            self.assertTrue((ROOT / path).exists(), path)
        for tool in (ROOT / "tools").glob("*.py"):
            self.assertIn(f"<code>{tool.name}</code>", PAGE)

    def test_skill_install_commands(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertIn(f"/plugin install {plugin['name']}@{market['name']}", TEXT)
        self.assertIn(f"/{plugin['name']}:ontology", TEXT)
        self.assertTrue((ROOT / "skills" / "ontology" / "SKILL.md").is_file())

    def test_demo_result(self):
        # Same reference date as tests/fixtures/cross_examine/README.md.
        findings = cross_examine(str(DIRTY), today=date(2026, 12, 24))
        counts = Counter(f["severity"] for f in findings)
        for severity in ("block", "warn", "info"):
            self.assertRegex(PAGE, rf'id="n-{severity}">{counts[severity]}<')

    def test_demo_rows(self):
        with open(DIRTY / "sales_2026.csv", encoding="utf-8-sig", newline="") as f:
            orders = {r["order_no"]: r for r in csv.DictReader(f)}
        rows = re.findall(r"<tr><td>(SO\d+)</td>(.*?)</tr>", PAGE)
        self.assertEqual(len(rows), 5)
        for number, cells in rows:
            shown = [re.sub(r"<[^>]+>", "", c) for c in re.findall(r"<td>(.*?)</td>", cells)]
            order = orders[number]
            self.assertEqual(shown, [order[k] for k in ("buyer", "item", "amt", "dt", "status")])


if __name__ == "__main__":
    unittest.main()
