"""Nothing StintRadio or a feature build starts may open a terminal: it would cover the game in the middle of a race."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# started on purpose with a window (a browser, a folder), or handed the console it already has (sr_mcp: Claude's own pipes)
ALLOWED = {("overlay_window.py", "Popen"), ("studio_tab.py", "Popen"), ("sr_mcp.py", "call")}


def _starts(path):
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "subprocess" and n.func.attr in ("run", "Popen", "call", "check_call", "check_output")):
            yield n


def test_every_program_is_started_without_a_window():
    files = [*(ROOT / "StintRadio" / "stintradio").glob("*.py"), *(ROOT / "StintRadio" / "plugin" / "scripts").glob("*.py"),
             ROOT / "dev-plugin" / "scripts" / "kdev.py"]
    bad = [f"{f.name}:{n.lineno}" for f in files for n in _starts(f)
           if (f.name, n.func.attr) not in ALLOWED and "creationflags" not in {k.arg for k in n.keywords}]
    assert not bad, bad


def test_the_start_command_uses_the_windowless_python():
    text = (ROOT / "StintRadio" / "plugin" / "scripts" / "sr.py").read_text(encoding="utf-8")
    assert "DETACHED_PROCESS" not in text and "pythonw.exe" in text
