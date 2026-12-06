from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    observations = [
        json.loads(line)
        for line in (ROOT / 'evidence' / 'ac-observations.jsonl').read_text(encoding='utf-8').splitlines()
        if line.strip()
    ]
    results = json.loads((ROOT / 'evidence' / 'pytest-results.json').read_text(encoding='utf-8'))
    lines = [
        '# Acceptance evidence generated from a real pytest run.',
        '# suite total={total} passed={passed} failed={failed}'.format(**results),
        '# fields: AC | status item | expected | observed | test node | note',
    ]
    order = {'AC1': 0, 'AC2': 1, 'AC3': 2}
    for item in sorted(observations, key=lambda row: (order.get(row['ac'], 9), row['test'])):
        lines.append(
            ' | '.join(
                [
                    item['ac'],
                    item['item'],
                    'expected=' + str(item['expected']),
                    'observed=' + str(item['observed']),
                    item['test'],
                    'note=' + str(item.get('note', '')),
                ]
            )
        )
    target = ROOT / 'docs' / 'checks' / 'ac-evidence.log'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('wrote ' + str(target) + ' with ' + str(len(observations)) + ' rows')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

