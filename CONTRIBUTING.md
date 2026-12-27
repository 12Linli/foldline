# Contributing

Standard library only, Python 3.9+. Run tests before submitting:

```bash
python3 -m unittest discover -s tests -v
```

New timezone cases must cite a real IANA tzdb transition (zone, date,
expected kind/offset). Refusal-by-default semantics are the point of
the tool: do not add silent gap/fold resolution.

On Windows, install the package (`pip install .`) or `pip install
tzdata` first: Windows has no system IANA tzdb for `zoneinfo`, and
the package declares `tzdata` as a Windows-only dependency for
exactly that reason. Bug reports are most useful with the zone,
the exact wall-clock input, expected vs actual result, and the
Python version / operating system.
