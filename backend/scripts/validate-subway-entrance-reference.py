#!/usr/bin/env python3
"""Audit whether the official subway/nearby-stop CSV has unique exit points."""
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument('csv_file', type=Path)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    with a.csv_file.open(encoding='utf-8-sig', newline='') as source:
        reader = csv.reader(source)
        header = [s.lstrip('\ufeff') for s in next(reader)]
        rows = [[s.lstrip('\ufeff') for s in row] for row in reader]
    expected = ['지하철역ID', '출입구번호', '정류장ID', '주변건물',
                '출구와정류장간이동거리', '지하철역X좌표', '지하철역Y좌표']
    assert header == expected
    exit_points = collections.defaultdict(set)
    invalid = []
    xs, ys = [], []
    for index, row in enumerate(rows, 2):
        try:
            x, y = float(row[5]), float(row[6])
        except (IndexError, TypeError, ValueError):
            invalid.append({'row': index, 'stationId': row[0], 'exit': row[1]})
            continue
        exit_points[(row[0], row[1])].add((x, y))
        xs.append(x)
        ys.append(y)
    groups_with_multiple_points = [
        (key, values) for key, values in exit_points.items() if len(values) > 1]
    report = {
        'source': 'https://t-data.seoul.go.kr/dataprovide/trafficdataviewfile.do?data_id=10045',
        'file': a.csv_file.name,
        'sha256': hashlib.sha256(a.csv_file.read_bytes()).hexdigest(),
        'rows': len(rows), 'columns': header,
        'stationIds': len({row[0] for row in rows}),
        'stationExitGroupsWithCoordinates': len(exit_points),
        'stationExitGroupsWithMultipleCoordinates': len(groups_with_multiple_points),
        'invalidCoordinateRows': invalid,
        'coordinateBounds': {'minX': min(xs), 'maxX': max(xs),
                             'minY': min(ys), 'maxY': max(ys)},
        'exampleOfNonUniqueExit': {'stationId': groups_with_multiple_points[0][0][0],
                                   'exit': groups_with_multiple_points[0][0][1],
                                   'differentCoordinates': len(groups_with_multiple_points[0][1])},
        'decision': 'Reject as a numbered-exit point reference: station+exit has multiple coordinate pairs and no station name. Do not assign one arbitrarily.'}
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'rows': len(rows), 'stationExitGroups': len(exit_points),
                      'nonUniqueGroups': len(groups_with_multiple_points),
                      'invalidCoordinateRows': len(invalid)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
