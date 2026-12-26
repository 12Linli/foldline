"""Use Foldline as a deterministic agent tool: verify before acting."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from foldline import TOOL_SCHEMA, verify_time

print(json.dumps(TOOL_SCHEMA, indent=2))
# Ambiguous: refused with both candidates, agent must ask the user.
print(verify_time("2026-11-01 01:30", "America/New_York", to_zone="Asia/Shanghai"))
# Explicit policy: converts deterministically.
print(verify_time("2026-11-01 01:30", "America/New_York",
                  to_zone="Asia/Shanghai", fold="later"))

# Batch: many times, one structured result; bad/refused items are
# reported in place and never stop the rest.
from foldline import BATCH_TOOL_SCHEMA, verify_batch
print(BATCH_TOOL_SCHEMA["name"])
batch = verify_batch(
    [{"time_text": "2026-06-15 12:00", "zone_name": "America/New_York"},
     {"time_text": "2026-11-01 01:30", "zone_name": "America/New_York"}],
    to_zone="Asia/Shanghai")
print(batch["status"], batch["summary"])
