"""Summarize the 100-case docs suite without reading the source documents."""
import collections
import json
import math
import statistics
import sys
from pathlib import Path


def stats(rows):
    times = sorted(row['seconds'] for row in rows)
    return {
        'count': len(rows),
        'passed': sum(row['passed'] for row in rows),
        'failures': sorted(row['case'] for row in rows if not row['passed']),
        'median_s': round(statistics.median(times), 2),
        'p95_s': times[math.ceil(.95 * len(times)) - 1],
        'citations': sum(row.get('refs', 0) for row in rows),
        'downloads': dict(collections.Counter(row['download'] for row in rows if 'download' in row)),
        **{key: sum(bool(row.get(key)) for row in rows) for key in
           ('valid','summary','pages','empty','error','prior_match')},
    }


def summarize(path):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    if sorted(row['case'] for row in rows) != list(range(1,101)):
        raise ValueError('Expected exactly one row for each case from 1 to 100')
    groups = collections.defaultdict(list)
    for row in rows:
        groups[row['group'].removesuffix('2')].append(row)
    return {'all': stats(rows), 'original50': stats([row for row in rows if row['case'] <= 50]),
            **{name:stats(group) for name,group in sorted(groups.items())}}


if __name__ == '__main__':
    print(json.dumps(summarize(sys.argv[1]), indent=2))
