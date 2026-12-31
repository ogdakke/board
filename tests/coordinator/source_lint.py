"""Check Plasma-specific ownership rules that Blood's compiler cannot infer."""

from pathlib import Path
import re


BOARD_ROUTE_ID = re.compile(r"\b22_?\d{3}(?:u32)?\b")
ROUTE_DECLARATION = re.compile(r"priv const [A-Z][A-Z_]*: u32 = 22\d{3}u32")
FUNCTION = re.compile(r"(?m)^(?:(?:pub|priv)\s+)?fn\s+(\w+)\b")
TASK_CREATION = re.compile(
    r'\bemit\s*\(\s*[^,]+,\s*\.Created\b'
    r'|\bset_task_state\s*\(\s*[^,]+,\s*[^,]+,\s*"waiting"\s*,\s*0(?:i64)?\s*,\s*"ready"'
)


def source_findings(root):
    for path in sorted((root / "src/api/plasma").glob("*.blood")):
        for line_number, line in enumerate(path.read_text().splitlines(), 1):
            code = line.partition("//")[0].strip()
            if BOARD_ROUTE_ID.search(code):
                if path.name == "routes.blood" and ROUTE_DECLARATION.fullmatch(code):
                    continue
                yield (path.relative_to(root), line_number, "board_route_id",
                       "use the named route ID declared in routes.blood")

    for path in sorted((root / "src/tasks").glob("*.blood")):
        source = path.read_text()
        functions = list(FUNCTION.finditer(source))
        for index, function in enumerate(functions):
            if path.name == "tasks.blood" and function[1] == "finish_creation":
                continue
            end = functions[index + 1].start() if index + 1 < len(functions) else len(source)
            body = source[function.end():end]
            body = re.sub(r"(?m)^[ \t]*//[^\n]*", "", body)
            for match in TASK_CREATION.finditer(body):
                line_number = source.count("\n", 0, function.end()) + body.count("\n", 0, match.start()) + 1
                yield (path.relative_to(root), line_number, "task_creation_owner",
                       "use finish_creation for initial readiness and the task.created event")
