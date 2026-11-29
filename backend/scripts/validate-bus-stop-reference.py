#!/usr/bin/env python3
"""Offline audit of Seoul bus stops against the unmodified Seoul bin exports."""
import argparse
import collections
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

NS = {'x': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
ARS = re.compile(r'(?<!\d)(\d{2})\s*[-–−]\s*(\d{3})(?!\d)')


def read_xlsx(path):
    with zipfile.ZipFile(path) as archive:
        shared = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
            shared = [''.join(t.text or '' for t in item.findall('.//x:t', NS))
                      for item in root.findall('x:si', NS)]
        sheet = ET.fromstring(archive.read('xl/worksheets/sheet1.xml'))
        for row in sheet.findall('.//x:sheetData/x:row', NS):
            values = {}
            for cell in row.findall('x:c', NS):
                value = cell.find('x:v', NS)
                text = value.text if value is not None else ''.join(
                    t.text or '' for t in cell.findall('.//x:t', NS))
                if cell.attrib.get('t') == 's' and text:
                    text = shared[int(text)]
                values[re.match(r'[A-Z]+', cell.attrib['r']).group()] = text
            yield values


def distance_m(a, b, c, d):
    r1, r2 = math.radians(a), math.radians(c)
    dr, dl = r2-r1, math.radians(d-b)
    h = math.sin(dr/2)**2 + math.cos(r1)*math.cos(r2)*math.sin(dl/2)**2
    return round(12742000 * math.asin(min(1, math.sqrt(h))), 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('bus_xlsx', type=Path)
    parser.add_argument('--bins', type=Path, default=Path('backend/data/seoul-bins-202511.json'))
    parser.add_argument('--located', type=Path, default=Path('backend/data/seoul-bins-located-202609.json'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    rows = list(read_xlsx(args.bus_xlsx))
    header = rows.pop(0)
    assert [header.get(c) for c in 'ABCDEF'] == [
        'NODE_ID', 'ARS_ID', '정류소명', 'X좌표', 'Y좌표', '정류소타입']
    stops = collections.defaultdict(list)
    bad_coords = []
    for number, row in enumerate(rows, 2):
        try:
            longitude, latitude = float(row['D']), float(row['E'])
        except (ValueError, TypeError, KeyError):
            bad_coords.append(number)
            continue
        if not 125 < longitude < 130 or not 33 < latitude < 39:
            bad_coords.append(number)
        stops[str(row.get('B') or '').zfill(5)].append({
            'row': number, 'nodeId': row.get('A'), 'name': row.get('C'),
            'longitude': longitude, 'latitude': latitude, 'type': row.get('F')})

    bins = json.loads(args.bins.read_text())['items']
    located = {item['id']: item for item in json.loads(args.located.read_text())['items']}
    counts = collections.Counter()
    examples = collections.defaultdict(list)
    distances = []
    by_code = collections.Counter()
    matched_ids = []
    for item in bins:
        old = located[item['id']]
        codes = sorted(set(''.join(match) for match in ARS.findall(item.get('detail') or '')))
        if not codes:
            counts['noExtractableArs'] += 1
            continue
        counts['withExtractableArs'] += 1
        if len(codes) != 1:
            category = 'multipleArsInDetail'
        elif codes[0] not in stops:
            category = 'arsNotInReference'
        elif len(stops[codes[0]]) != 1:
            category = 'arsDuplicateInReference'
        else:
            category = 'uniqueArsMatch'
            by_code[codes[0]] += 1
            matched_ids.append(item['id'])
            point = stops[codes[0]][0]
            if old['latitude'] is None or old['longitude'] is None:
                counts['newCandidateForUnmatched'] += 1
            else:
                counts['candidateForPreviouslyMatched'] += 1
                distances.append({'id': item['id'], 'meters': distance_m(
                    old['latitude'], old['longitude'], point['latitude'], point['longitude']),
                    'ars': codes[0], 'detail': item['detail'], 'stopName': point['name']})
        counts[category] += 1
        if len(examples[category]) < 8:
            examples[category].append({'id': item['id'], 'address': item['address'],
                                       'detail': item['detail'], 'ars': codes,
                                       'oldHasCoordinate': old['latitude'] is not None})

    duplicate_codes = {code: values for code, values in stops.items() if len(values) > 1}
    distances.sort(key=lambda value: value['meters'])
    report = {
        'purpose': 'Offline validation only; no operating or service DB changes',
        'reference': {'sourceUrl': 'https://data.seoul.go.kr/dataList/OA-15067/A/1/datasetView.do',
                      'file': args.bus_xlsx.name,
                      'sha256': hashlib.sha256(args.bus_xlsx.read_bytes()).hexdigest(),
                      'rows': len(rows), 'columns': list(header.values()),
                      'uniqueArsCodes': len(stops), 'duplicateArsCodes': len(duplicate_codes),
                      'duplicateArsExamples': dict(list(duplicate_codes.items())[:8]),
                      'coordinateBounds': {
                          'minX': min(s['longitude'] for v in stops.values() for s in v),
                          'maxX': max(s['longitude'] for v in stops.values() for s in v),
                          'minY': min(s['latitude'] for v in stops.values() for s in v),
                          'maxY': max(s['latitude'] for v in stops.values() for s in v)},
                      'invalidCoordinateRows': bad_coords[:30],
                      'invalidCoordinateRowCount': len(bad_coords)},
        'binSource': {'file': args.bins.name, 'rows': len(bins)},
        'counts': dict(counts), 'matchedDistinctArsCodes': len(by_code),
        'examples': dict(examples),
        'distanceToExistingBuildingEntranceProxyMeters': {
            'count': len(distances),
            'median': distances[len(distances)//2]['meters'] if distances else None,
            'over50m': sum(d['meters'] > 50 for d in distances),
            'over100m': sum(d['meters'] > 100 for d in distances),
            'over500m': sum(d['meters'] > 500 for d in distances),
            'smallest': distances[:8], 'largest': distances[-8:]},
        'caveat': 'Exact ARS code identifies a stop, not the physical bin. Name, district and conflicting-location checks must precede service promotion.'
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'referenceRows': len(rows), 'counts': dict(counts),
                      'duplicateArsCodes': len(duplicate_codes),
                      'invalidCoordinateRows': len(bad_coords)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
