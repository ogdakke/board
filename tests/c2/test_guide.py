"""Keep the embedded guide in sync with the advertised CLI and MCP surfaces."""
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills"))
from build import GUIDE, OUTPUT, source


def read(path):
    return (ROOT / path).read_text()


guide = GUIDE.read_text()
tools = read("src/mcp/tools/tools.blood")
cli = read("src/cli/cli.blood")
parser = read("src/cli/common.blood")
advertised = json.loads(re.search(r'{\\"commands\\":.*?}(?=\\n)', cli)[0].replace(r'\"', '"'))
commands = set(advertised["commands"])
flags = {
    flag
    for declaration in re.findall(r"(?:globals\(\).*?\{|let allowed[^=]*=)\[(.*?)\]", parser)
    for flag in re.findall(r'"([a-z-]+)"', declaration)
}


def section(title):
    return next(s for s in guide.split("\n## ") if s.startswith(title + "\n"))


class GuideTest(unittest.TestCase):
    def test_embedded_guide(self):
        self.assertEqual(OUTPUT.read_text(), source(guide))

    def test_actions(self):
        actions = set(re.findall(r'Spec\{name:"([a-z_]+)"', tools))
        self.assertEqual(set(re.findall(r"`(board_[a-z_]+)`", section("MCP tools"))), actions)
        self.assertLessEqual(set(re.findall(r"`(board_[a-z_]+)`", guide)), actions)

    def test_commands(self):
        rows = [line for line in section("CLI commands").splitlines() if line.startswith("| ") and not line.startswith("| Goal")]
        self.assertEqual(set(re.findall(r"`([a-z -]+)`", "\n".join(rows))), commands)

    def test_examples(self):
        examples = re.findall(r"`plasma client ([a-z][^`]+)`", guide)
        self.assertGreaterEqual(len(examples), 7)
        for example in examples:
            self.assertTrue(any(example == c or example.startswith(c + " ") for c in commands), example)
            self.assertLessEqual(set(re.findall(r" --([a-z-]+)", example)), flags, example)

    def test_scopes(self):
        for scope in re.findall(r'scope:"([a-z:]+)"', tools):
            self.assertIn(f"`{scope}`", section("Connect"))


if __name__ == "__main__":
    unittest.main()
