"""Create a reproducible manual/adapter work queue. No network access."""

from random import Random

from evaluate import CASES


def queue(seed=100):
    sessions = {}
    for case in CASES:
        sessions.setdefault(case["session"], []).append(case)
    rng = Random(seed)
    for run in range(1, 4):
        order = list(sessions)
        rng.shuffle(order)
        for sid in order:
            for case in sessions[sid]:
                for j, turn in enumerate(case["turns"]):
                    yield dict(
                        id=case["id"],
                        run=run,
                        session=f"{run}-{sid}",
                        prompt=turn,
                        files=case["files"] if j == 0 else [],
                        scored=j == len(case["turns"]) - 1,
                    )


if __name__ == "__main__":
    import csv
    import sys

    out = csv.writer(sys.stdout)
    out.writerow(
        [
            "id",
            "run",
            "session",
            "prompt",
            "files",
            "scored",
            "answer",
            "finish",
            "ttft",
            "seconds",
            "tokens",
        ]
    )
    for row in queue():
        row["files"] = "|".join(row["files"])
        out.writerow([*row.values(), "", "", "", "", ""])
