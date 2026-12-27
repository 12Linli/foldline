"""Cases shared by the Python library and the web checker core.

docs/index.html embeds a pure Intl-based core (script id
"foldline-core") that mirrors the Python round-trip detection. These
tests pin both implementations to the same answers for normal, gap
and fold inputs -- including the two New York examples the README
and demo link to -- so the browser page cannot silently drift from
the library. The web half runs the extracted core under Node and is
skipped only when Node is unavailable; the Python half always runs.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from foldline import verify_time

# (time_text, zone, kind, [candidate UTC readings in order])
SHARED_CASES = [
    ("2026-06-15 12:00", "America/New_York", "normal",
     ["2026-06-15 16:00:00 UTC"]),
    ("2026-03-08 02:30", "America/New_York", "gap", []),
    ("2026-11-01 01:30", "America/New_York", "fold",
     ["2026-11-01 05:30:00 UTC", "2026-11-01 06:30:00 UTC"]),
    ("2026-06-15 12:00", "Asia/Shanghai", "normal",
     ["2026-06-15 04:00:00 UTC"]),
    ("2026-10-04 02:15", "Australia/Lord_Howe", "gap", []),
    ("2011-12-30 12:00", "Pacific/Apia", "gap", []),
]


def python_answer(time_text, zone):
    result = verify_time(time_text, zone, fold="both", gap="error")
    if result["status"] == "refused":
        return result["kind"], [c["utc"] for c in result["candidates"]]
    return result["kind"], [row["from"]["utc"]
                             for row in result["conversions"]]


class SharedCaseTests(unittest.TestCase):
    def test_python_matches_shared_cases(self):
        for time_text, zone, kind, utcs in SHARED_CASES:
            with self.subTest(time_text=time_text, zone=zone):
                self.assertEqual(python_answer(time_text, zone),
                                 (kind, utcs))

    @unittest.skipUnless(shutil.which("node"),
                         "node not available to run the web core")
    def test_web_core_matches_shared_cases(self):
        html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        match = re.search(r'<script id="foldline-core">(.*?)</script>',
                          html, re.S)
        self.assertIsNotNone(match, "foldline-core script not found")
        cases = [{"time": t, "zone": z} for t, z, _, _ in SHARED_CASES]
        runner = match.group(1) + """
const cases = JSON.parse(process.argv[2]);
const out = cases.map(c => {
  const wall = FoldlineWeb.parseLocalInput(c.time.replace(" ", "T"));
  const r = FoldlineWeb.classify(wall, c.zone);
  return {kind: r.kind, utcs: r.candidates.map(x => x.utc)};
});
console.log(JSON.stringify(out));
"""
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "core.js"
            script.write_text(runner, encoding="utf-8")
            r = subprocess.run(["node", str(script), json.dumps(cases)],
                               capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        answers = json.loads(r.stdout)
        for (time_text, zone, kind, utcs), answer in zip(SHARED_CASES,
                                                         answers):
            with self.subTest(time_text=time_text, zone=zone):
                self.assertEqual((answer["kind"], answer["utcs"]),
                                 (kind, utcs))


if __name__ == "__main__":
    unittest.main()
