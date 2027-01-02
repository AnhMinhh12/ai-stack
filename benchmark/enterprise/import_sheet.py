"""Convert the filled CSV from campaign.py to JSONL."""

import csv
import json
import sys
from itertools import zip_longest

from campaign import queue

with open(sys.argv[1], encoding="utf-8-sig", newline="") as f:
    for actual, expected in zip_longest(csv.DictReader(f), queue()):
        if not actual or not expected:
            raise ValueError("Số lượt khác lịch gốc")
        expected["files"] = "|".join(expected["files"])
        if any(actual[k] != str(v) for k, v in expected.items()):
            raise ValueError(expected["session"])
        if not expected["scored"] or not actual["finish"]:
            continue
        item = {k: expected[k] for k in ("id", "run")}
        item.update(answer=actual["answer"], finish=actual["finish"])
        for k in ["ttft", "seconds", "tokens"]:
            if actual[k]:
                item[k] = float(actual[k])
        print(json.dumps(item, ensure_ascii=False))
