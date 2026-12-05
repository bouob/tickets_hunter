"""Checks every pull request must pass. Run it locally before opening a PR:

    python .github/scripts/pr_checks.py               # compare with origin/main
    python .github/scripts/pr_checks.py --base main   # compare with another ref

Standard library only, no network, never starts a browser. CI runs the same
script (.github/workflows/pr-checks.yml), so a green local run is a green CI.

Errors (exit 1):
  1. every .py under src/ compiles (py_compile)
  2. no emoji on lines the PR adds to .py files (Windows cp950 console)
  3. imports follow the dependency direction in
     docs/02-development/code-boundaries.md
  4. the PR does not add private files (settings.json, profiles, cookies)
Warnings (exit 0):
  5. new `if verbose: print()` style debug output (use util.create_debug_logger)
"""
import argparse
import ast
import pathlib
import py_compile
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"

# Emoji code points: pictographs (U+1F000-1FFFF); misc symbols and dingbats
# (U+2600-27BF) minus the dingbat circled digits (U+2776-2793), which are not
# emoji; the emoji in misc technical (watch, hourglass, media controls) and in
# misc symbols and arrows (large squares, star, circle); variation selectors
# (U+FE00-FE0F). Built with chr() so this file itself stays plain ASCII.
_EMOJI_RANGES = [
    (0x1F000, 0x1FFFF), (0x2600, 0x2775), (0x2794, 0x27BF),
    (0x231A, 0x231B), (0x23E9, 0x23F3), (0x23F8, 0x23FA),
    (0x2B1B, 0x2B1C), (0x2B50, 0x2B50), (0x2B55, 0x2B55), (0xFE00, 0xFE0F),
]
EMOJI_RE = re.compile("[%s]" % "".join("%s-%s" % (chr(lo), chr(hi)) for lo, hi in _EMOJI_RANGES))
# IGNORECASE: Windows file names are case-insensitive, so Settings.json or .ENV
# is the same secret file.
FORBIDDEN_PATH_RE = re.compile(
    r"(^|/)settings\.json$|^src/profiles/|^src/instances/|(^|/)config_launcher\.json$"
    r"|(^|/)\.env(\..*)?$|(^|/)\.mcp\.json$|(^|/)chrome_profile/|(^|/)user_data/",
    re.IGNORECASE,
)
VERBOSE_PRINT_RE = re.compile(r"if\s+[\w.\[\]\"']*verbose[\w.\[\]\"']*\s*:\s*print\(")


def git(*args):
    # quotePath=false: otherwise non-ASCII paths come back as "src/\346..."
    # and neither the path patterns nor the "+++ b/" parser would match them.
    # errors="replace": a file that is not UTF-8 must not crash the script; its
    # bytes become U+FFFD and check_added_lines reports the file.
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True).stdout


def check_compile(errors):
    for path in sorted(SRC.rglob("*.py")):
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"[compile] {path.relative_to(ROOT).as_posix()}: {exc.msg}")


def added_lines(base):
    """Yield (path, line) for every line the PR adds to a .py file."""
    diff = git("diff", "-U0", "--no-color", f"{base}...HEAD", "--", "*.py")
    path = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            # Paths with quotes, tabs or backslashes stay quoted: "+++ \"b/..\""
            target = line[4:]
            if target.startswith('"') and target.endswith('"'):
                target = target[1:-1]
            path = target[2:] if target.startswith("b/") else None
        elif path and line.startswith("+") and not line.startswith("+++"):
            yield path, line[1:]


def check_added_lines(base, errors, warnings):
    undecodable = set()
    for path, line in added_lines(base):
        if "\ufffd" in line and path not in undecodable:
            undecodable.add(path)
            warnings.append(f"[encoding] {path}: added lines are not valid UTF-8, emoji check may miss them")
        if EMOJI_RE.search(line):
            errors.append(f"[emoji] {path}: emoji on an added line")
        if VERBOSE_PRINT_RE.search(line):
            warnings.append(f"[debug-print] {path}: use util.create_debug_logger, not if verbose: print()")


def check_forbidden_files(base, errors):
    # --no-renames: a file renamed to settings.json shows up as added, not as R
    names = git("diff", "--no-renames", "--name-only", "--diff-filter=A",
                f"{base}...HEAD").splitlines()
    for name in names:
        if FORBIDDEN_PATH_RE.search(name):
            errors.append(f"[private-file] {name}: never commit settings, profiles or cookies")


def resolve_from(own, node):
    """Absolute module name of an ImportFrom, or None. Relative imports are
    resolved against the importing module, so `from .kham import x` inside
    platforms/ibon.py counts as platforms.kham."""
    if node.level == 0:
        return node.module
    package = own.split(".")[:-1]
    if node.level - 1 > len(package):
        return None
    base = package[:len(package) - (node.level - 1)]
    name = ".".join(base + ([node.module] if node.module else []))
    return name or None


def module_imports(path, own):
    # Bytes, not text: ast.parse then honours a BOM or a PEP 263 coding line the
    # same way py_compile does, instead of failing on a file that compiles.
    tree = ast.parse(path.read_bytes(), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            module = resolve_from(own, node)
            if not module:
                continue
            yield module
            if module == "platforms":
                for alias in node.names:
                    yield f"platforms.{alias.name}"


def dependency_violation(own, name):
    """Why `own` may not import `name`, or None. Direction:
    nodriver_tixcraft -> platforms/* -> nodriver_common -> util / settings."""
    top = name.split(".")[0]
    if own == "util" and top in ("settings", "nodriver_common", "nodriver_tixcraft", "platforms"):
        return "util must not import project modules"
    if own == "settings" and top in ("nodriver_common", "nodriver_tixcraft", "platforms"):
        return "settings may only import util"
    if own == "nodriver_common" and top in ("nodriver_tixcraft", "platforms"):
        return "nodriver_common must not import platforms or nodriver_tixcraft"
    if own.startswith("platforms.") and top == "nodriver_tixcraft":
        return "platforms must not import nodriver_tixcraft"
    if (own.startswith("platforms.") and own != "platforms.__init__"
            and name.startswith("platforms.") and name != own):
        return "platforms must not import each other"
    return None


def check_dependency_direction(errors):
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        own = rel[:-3].replace("/", ".")
        try:
            names = sorted(set(module_imports(path, own)))
        except SyntaxError:
            continue  # already reported by check_compile
        except (UnicodeDecodeError, ValueError) as exc:
            errors.append(f"[parse] src/{rel}: {exc}")
            continue
        for name in names:
            reason = dependency_violation(own, name)
            if reason:
                errors.append(f"[dependency] src/{rel} imports {name}: {reason}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="origin/main", help="ref the PR is compared with")
    args = parser.parse_args()

    errors, warnings = [], []
    check_compile(errors)
    check_dependency_direction(errors)
    try:
        check_added_lines(args.base, errors, warnings)
        check_forbidden_files(args.base, errors)
    except subprocess.CalledProcessError as exc:
        errors.append(f"[git] cannot diff against {args.base}: {exc.stderr.strip()}")

    for w in warnings:
        print(f"WARNING {w}")
    for e in errors:
        print(f"ERROR   {e}")
    print(f"pr_checks: {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
