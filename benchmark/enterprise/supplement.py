"""One additional pass on text-compatible cases only, with simulated file contents."""

import json

from evaluate import CASES, ROOT
from pilot import cases

skip = set(cases) | set(range(72, 78)) | {51, 53, 54, 55, 56, 58, 59, 60, 80}
batch = {}
for c in CASES:
    if c["id"] in skip:
        continue
    prompt = c["turns"][0]
    for f in c["files"]:
        prompt += "\n--- " + f + " ---\n" + (ROOT / "inputs" / f).read_text()
    batch[c["id"]] = [prompt]
print(json.dumps(batch))
