"""Public guard for this fork: check only what a push ADDS (Jeff, 2026-12-23).

Ty's tools/public_scan.py and tools/workflow_audit.py read the whole tree. On this fork the tree already
holds hundreds of old hits (mostly made-up test data), so the guard failed on every push and the failure
emails meant nothing. This runs Ty's same scanner and audit, unchanged, and fails only on lines added
between BASE and HEAD, so a red run means someone just added a phone, address, email or private word.
Ty's two tools are not edited (upstream syncs stay clean).

    python tools/public_scan_changes.py <base-sha> [--quiet-words]
"""
from __future__ import annotations

import io
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import public_scan  # noqa: E402

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=True).stdout


def added_lines(base: str) -> dict[str, dict[int, str]]:
    """{file: {line number in HEAD: text}} for every line added since base (text files only)."""
    out: dict[str, dict[int, str]] = {}
    cur, n = None, 0
    for line in git("diff", "-U0", "--no-color", "--diff-filter=AMR", base, "HEAD").splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
            continue
        m = HUNK.match(line)
        if m:
            n = int(m.group(1))
            continue
        if cur and line.startswith("+") and not line.startswith("+++"):
            out.setdefault(cur, {})[n] = line[1:]
            n += 1
    return out


def changed_files(base: str) -> list[str]:
    return [f for f in git("diff", "--name-only", "--diff-filter=AMR", base, "HEAD").splitlines() if f]


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    quiet = "--quiet-words" in args
    args = [a for a in args if a != "--quiet-words"]
    base = args[0] if args else "HEAD~1"
    sc = public_scan.Scanner(public_scan.load_rules(public_scan.RULES), None)
    found = []
    adds = added_lines(base)
    for rel, lines in sorted(adds.items()):
        if sc.skip(rel):
            continue
        for n, text in sorted(lines.items()):
            found += [(rel, n, kind, s) for _, _, kind, s in sc.scan_text(rel, text)]
    # A changed downloadable archive is read whole, as Ty's guard does: it is what people download.
    for rel in changed_files(base):
        p = ROOT / rel
        if p.suffix.lower() in public_scan.ARCHIVES and p.is_file() and not sc.skip(rel):
            try:
                with zipfile.ZipFile(io.BytesIO(p.read_bytes())) as z:
                    for name in z.namelist():
                        inner = z.read(name)
                        if b"\0" not in inner[:4096] and not sc.skip(name):
                            found += sc.scan_text("%s!%s" % (rel, name), inner.decode("utf-8", "replace"))
            except zipfile.BadZipFile:
                found.append((rel, 0, "archive", "not a readable zip"))
    for rel, n, kind, s in found:
        print("%s:%d  %-8s %s" % (rel, n, kind, "(hidden)" if quiet and kind == "private" else s))
    print("public scan (new lines since %s): %d finding(s)" % (base[:12], len(found)))

    # Ty's workflow audit, kept only where it points at a line this push added.
    audit = subprocess.run([sys.executable, str(ROOT / "tools" / "workflow_audit.py"), str(ROOT)],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    new_audit = []
    for line in audit.stdout.splitlines():
        m = re.match(r"^(\S+)\s+(\S+?):(\d+)\s", line)
        if m and int(m.group(3)) in adds.get(m.group(2), {}):
            new_audit.append(line)
    for line in new_audit:
        print(line)
    print("workflow audit (new lines): %d finding(s)" % len(new_audit))
    return 1 if (found or new_audit) else 0


if __name__ == "__main__":
    sys.exit(main())
