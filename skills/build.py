"""Embed the agent guide in the native MCP server."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "skills/plasma/SKILL.md"
OUTPUT = ROOT / "src/mcp/guide/guide.blood"


def source(guide: str) -> str:
    escaped = guide.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$").replace("\n", "\\n")
    return (
        "namespace plasma.mcp.guide\n\n"
        "// Generated from skills/plasma/SKILL.md by skills/build.py. Do not edit.\n"
        f'pub const TEXT:str="{escaped}"\n'
    )


if __name__ == "__main__":
    OUTPUT.write_text(source(GUIDE.read_text()))
