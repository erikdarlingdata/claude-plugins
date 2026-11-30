"""
Every plugin's version can live in up to four files: its two plugin.json
files and its entry in each marketplace (Claude Code and Copilot CLI). They
have to agree. A stale version shipped once, the day Copilot support merged,
and only a manual check caught it. This test finds each entry by name, so it
covers every plugin, not only the first entry of each marketplace.

Descriptions are not checked. The marketplace entries are written longer or
shorter than plugin.json on purpose.
"""
import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MARKETPLACES = (".claude-plugin/marketplace.json", ".github/plugin/marketplace.json")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _manifests(name):
    """(file, entry) for each place that describes the plugin."""
    found = []
    for rel in (f"plugins/{name}/.claude-plugin/plugin.json", f"plugins/{name}/plugin.json"):
        f = REPO / rel
        if f.exists():
            found.append((rel, _load(f)))
    for rel in MARKETPLACES:
        f = REPO / rel
        if not f.exists():
            continue
        for entry in _load(f)["plugins"]:
            if entry.get("name") == name:
                found.append((rel, entry))
    return found


class ManifestsAgree(unittest.TestCase):
    def test_every_plugin_has_one_version(self):
        names = sorted(p.name for p in (REPO / "plugins").iterdir() if p.is_dir())
        checked = 0
        for name in names:
            found = _manifests(name)
            if not found:
                continue  # a plugin for another harness, with no manifest here
            checked += 1
            values = {rel: m["version"] for rel, m in found if "version" in m}
            with self.subTest(plugin=name):
                self.assertEqual(
                    len(set(values.values())), 1,
                    f"{name} version disagrees:\n"
                    + "\n".join(f"  {v}  {k}" for k, v in sorted(values.items())),
                )
        self.assertGreater(checked, 0, "no plugin manifests found")

    def test_every_marketplace_entry_has_a_plugin_folder(self):
        for rel in MARKETPLACES:
            f = REPO / rel
            if not f.exists():
                continue
            for entry in _load(f)["plugins"]:
                with self.subTest(marketplace=rel, plugin=entry.get("name")):
                    self.assertTrue((REPO / "plugins" / entry["name"]).is_dir())


if __name__ == "__main__":
    unittest.main()
