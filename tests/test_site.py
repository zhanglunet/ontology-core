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

PAGES = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / "site").glob("*.html"))}
PAGE = "\n".join(PAGES.values())
TEXT = re.sub(r"<[^>]+>", "", PAGE)
MAP = json.loads(re.search(r'id="map-data">(.*?)</script>', PAGES["index.html"], re.S)[1])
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
        for name in ("href", "src"):
            if name in attrs:
                self.hrefs.append(attrs[name])


class SiteTest(unittest.TestCase):
    def setUp(self):
        self.links = {}
        for name, page in PAGES.items():
            self.links[name] = Links()
            self.links[name].feed(page)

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
        for name, links in self.links.items():
            self.assertEqual(len(links.ids), len(set(links.ids)), name)
            for href in links.hrefs:
                if not href.startswith("https://"):
                    file, _, target = href.partition("#")
                    self.assertTrue((ROOT / "site" / (file or name)).is_file(), href)
                    if target:
                        self.assertIn(target, self.links[file or name].ids, href)
                match = re.search(r"ontology-core/(?:blob|tree)/main/(.+)", href)
                if match:
                    self.assertTrue((ROOT / match.group(1)).exists(), href)

    def test_pages_share_menu_and_footer(self):
        def shared(page):
            menu = re.search(r'<header class="top">.*?</header>', page, re.S)[0]
            return menu.replace(' aria-current="page"', ""), re.search(r"<footer>.*?</footer>", page, re.S)[0]
        for name, page in PAGES.items():
            self.assertEqual(shared(page), shared(PAGES["index.html"]), name)
            self.assertIn(f'<a href="{name}" aria-current="page">', page)

    def test_old_homepage_links_still_lead_somewhere(self):
        moved = json.loads(re.search(r"const moved = (\{.*?\});", PAGES["index.html"])[1])
        self.assertEqual(len(moved), 15)
        for target, page in moved.items():
            self.assertIn(target, self.links[page + ".html"].ids)
            self.assertNotIn(target, self.links["index.html"].ids)

    def test_map_follows_the_core(self):
        self.assertEqual({c["id"] for c in MAP["concepts"]}, set(CORE["entities"]))
        labels = dict(re.findall(r'data-entity="(\w+)"><h3>(\S+) ', PAGE))
        self.assertEqual({c["id"]: c["label"] for c in MAP["concepts"]}, labels)
        things = {t["id"]: t for t in MAP["things"]}
        for urn, thing in things.items():
            self.assertRegex(urn, rf"^urn:onto:[a-z-]+:{thing['type']}:[\w-]+$")
            for field in CORE["fact_envelope"]["required"]:
                self.assertTrue(thing[field], f"{urn} {field}")
            for relation in thing["relations"]:
                target = CORE["entities"][thing["type"]]["relations"][relation["name"]]
                self.assertIn(things[relation["to"]]["type"], target if isinstance(target, list) else [target])
        repos = {r["id"] for r in MAP["repos"]}
        for name in MAP["names"]:
            self.assertIn(name["thing"], things)
            self.assertIn(name["repo"], repos)
        self.assertEqual({n["thing"] for n in MAP["names"]}, set(things))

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
        for severity, shown in re.findall(r'data-n="(\w+)">(\d+)<', PAGE):
            self.assertEqual(int(shown), counts[severity])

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
