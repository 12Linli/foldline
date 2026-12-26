# Contributing

Standard library only, Python 3.9+. Run tests before submitting:

```bash
python3 -m unittest discover -s tests -v
```

New timezone cases must cite a real IANA tzdb transition (zone, date,
expected kind/offset). Refusal-by-default semantics are the point of
the tool: do not add silent gap/fold resolution.
