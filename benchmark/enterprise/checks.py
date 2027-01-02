"""Deterministic format checks. Never turn a keyword hit into a passing grade."""
import json
import re
import sys


def strict_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def reject_constant(value):
    raise ValueError(value)


def check(i, answer, supplied=False):
    if i == 78:
        sentences = [s.strip() for s in re.split(r"[.!?]+", answer) if s.strip()]
        words = [len(s.split()) for s in sentences]
        return dict(valid=len(words) == 3 and max(words) <= 15, words=words)
    if i == 79:
        try:
            obj = json.loads(answer, object_pairs_hook=strict_object, parse_constant=reject_constant)
        except ValueError:
            return dict(valid=False, reason="invalid JSON")
        fields = isinstance(obj, dict) and set(obj) == {"name", "department", "salary"}
        expected = {"name":"An", "department":"QC", "salary":12000000}
        return dict(valid=fields and (not supplied or obj == expected))
    if i == 1:
        return dict(review_contradiction=bool(re.search(r"9[,.]11\s*>\s*9[,.]9", answer)))
    return None


if __name__ == "__main__":
    for line in sys.stdin:
        row=json.loads(line)
        result=check(row["id"], row.get("answer",""), "--supplied" in sys.argv)
        if result is not None:
            print(json.dumps(dict(id=row["id"],run=row["run"],**result)))
