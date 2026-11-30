#!/usr/bin/env python3
"""Read-only lot-to-building/entrance audit using official Seoul TXT snapshots."""
import argparse
import collections
import hashlib
import json
import re
import zipfile
from pathlib import Path

LOT = re.compile(r'^\s*(?:서울(?:특별시)?\s+)?(?:\S+구\s+)?'
                 r'(?P<dong>\S+(?:동|가|리))\s+(?P<san>산\s*)?'
                 r'(?P<main>\d+)(?:-(?P<sub>\d+))?(?=\b|\s|\()')


def number(value):
    return str(int(value or '0'))


def lot_key(district, dong, san, main, sub):
    return district, dong, number(san), number(main), number(sub)


def road_key(district, code, underground, main, sub):
    return district, code, number(underground), number(main), number(sub)


def lines(archive, member):
    with archive.open(member) as stream:
        for line in stream:
            yield line.decode('cp949').rstrip('\r\n').split('|')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('building_zip', type=Path)
    p.add_argument('entrances', type=Path)
    p.add_argument('--bins', type=Path, default=Path('backend/data/seoul-bins-202511.json'))
    p.add_argument('--located', type=Path, default=Path('backend/data/seoul-bins-located-202609.json'))
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    bins = json.loads(a.bins.read_text())['items']
    located = {x['id']: x for x in json.loads(a.located.read_text())['items']}
    wanted = collections.defaultdict(list)
    for item in bins:
        m = LOT.match(item['address'])
        if m:
            wanted[lot_key(item['district'], m['dong'], '1' if m['san'] else '0',
                           m['main'], m['sub'])].append(item)

    road_to_lots = collections.defaultdict(set)
    matches = collections.defaultdict(set)
    statistics = collections.Counter()
    with zipfile.ZipFile(a.building_zip) as archive:
        for row in lines(archive, 'build_seoul.txt'):
            statistics['buildingRows'] += 1
            if len(row) < 29:
                statistics['malformedBuildingRows'] += 1
                continue
            road = road_key(row[2], row[8], row[10], row[11], row[12])
            road_to_lots[road].add(row[15])
            key = lot_key(row[2], row[3], row[5], row[6], row[7])
            if key in wanted:
                matches[key].add(('primary', road, row[15], row[9]))
        for row in lines(archive, 'jibun_seoul.txt'):
            statistics['relatedLotRows'] += 1
            if len(row) < 13:
                statistics['malformedRelatedLotRows'] += 1
                continue
            key = lot_key(row[2], row[3], row[5], row[6], row[7])
            if key in wanted:
                road = road_key(row[2], row[8], row[9], row[10], row[11])
                for building_id in road_to_lots.get(road, ()):  # related parcel -> building
                    matches[key].add(('related', road, building_id, ''))

    coordinates = collections.defaultdict(set)
    with a.entrances.open(encoding='cp949') as source:
        for line in source:
            row = line.rstrip('\r\n').split('|')
            if len(row) >= 18 and row[16] and row[17]:
                coordinates[road_key(row[4], row[6], row[8], row[9], row[10])].add(
                    (row[16], row[17]))

    categories = collections.Counter()
    examples = collections.defaultdict(list)
    by_bin = {}
    candidate_points = {}
    for key, items in wanted.items():
        building_matches = matches.get(key, set())
        points = {point for _, road, _, _ in building_matches
                  for point in coordinates.get(road, ())}
        roads = {road for _, road, _, _ in building_matches}
        buildings = {building_id for _, _, building_id, _ in building_matches}
        if not building_matches:
            result = 'lotNotInBuildingDB'
        elif not points:
            result = 'buildingWithoutEntranceCoordinate'
        elif len(buildings) > 1 or len(roads) > 1 or len(points) > 1:
            result = 'multipleBuildingsOrCoordinates'
        else:
            result = 'uniqueBuildingEntranceProxyCandidate'
        for item in items:
            categories[result] += 1
            if located[item['id']]['latitude'] is None:
                categories[result + ':previouslyUnmatched'] += 1
            else:
                categories[result + ':previouslyMatched'] += 1
            by_bin[item['id']] = result
            if result == 'uniqueBuildingEntranceProxyCandidate':
                x, y = next(iter(points))
                candidate_points[item['id']] = {'x': float(x), 'y': float(y),
                    'roadKey': list(next(iter(roads))),
                    'matchKinds': sorted({kind for kind, _, _, _ in building_matches})}
            if len(examples[result]) < 8:
                examples[result].append({'id': item['id'], 'district': item['district'],
                                         'address': item['address'], 'detail': item['detail'],
                                         'buildingCount': len(building_matches),
                                         'roadCount': len(roads), 'coordinateCount': len(points)})
    report = {
        'purpose': 'Offline candidate audit, not approved service coordinates',
        'buildingSource': 'https://business.juso.go.kr/jst/jstAddressDownload?menu=7',
        'buildingFile': a.building_zip.name,
        'buildingSha256': hashlib.sha256(a.building_zip.read_bytes()).hexdigest(),
        'entranceFile': a.entrances.name,
        'entranceSha256': hashlib.sha256(a.entrances.read_bytes()).hexdigest(),
        'sourcePeriodDifference': 'Building 2026-10 versus entrance coordinates 2026-09; bin source 2025-11',
        'statistics': dict(statistics), 'parsedLotBins': sum(len(v) for v in wanted.values()),
        'uniqueLotKeys': len(wanted), 'categories': dict(categories), 'byBinStatus': by_bin,
        'examples': dict(examples),
        'candidateBinIds': sorted(k for k, v in by_bin.items()
                                  if v == 'uniqueBuildingEntranceProxyCandidate'),
        'candidatePoints': candidate_points,
        'caveat': 'Building entrance is a proxy; one road key can cover several buildings and one lot can map to multiple buildings. Do not auto-promote.'}
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'parsedLotBins': report['parsedLotBins'], 'categories': report['categories']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
