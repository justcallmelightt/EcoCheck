#!/usr/bin/env python3
"""Compare offline reference candidates by bin ID without writing service data."""
import argparse
import collections
import hashlib
import importlib.util
import json
from pathlib import Path

from pyproj import Transformer


def load_bus_reader():
    path = Path(__file__).with_name('validate-bus-stop-reference.py')
    spec = importlib.util.spec_from_file_location('bus_validation', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bus_snapshot(module, path):
    rows = list(module.read_xlsx(path))
    assert rows[0].get('B') == 'ARS_ID'
    return {row['B']: {'name': row['C'], 'node': row['A'],
                        'latitude': float(row['E']), 'longitude': float(row['D'])}
            for row in rows[1:]}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--bus-current', type=Path, required=True)
    p.add_argument('--bus-historical', type=Path, required=True)
    p.add_argument('--lot-audit', type=Path, required=True)
    p.add_argument('--bins', type=Path, default=Path('backend/data/seoul-bins-202511.json'))
    p.add_argument('--located', type=Path, default=Path('backend/data/seoul-bins-located-202609.json'))
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    bus = load_bus_reader()
    current, historical = bus_snapshot(bus, a.bus_current), bus_snapshot(bus, a.bus_historical)
    lot_report = json.loads(a.lot_audit.read_text())
    lot_points = lot_report['candidatePoints']
    bins = json.loads(a.bins.read_text())['items']
    located = {item['id']: item for item in json.loads(a.located.read_text())['items']}
    transformer = Transformer.from_crs('EPSG:5179', 'EPSG:4326', always_xy=True)

    counts = collections.Counter()
    historical_counts = collections.Counter()
    cross_source_distances = []
    large_existing_distance = []
    candidate_ids = set()
    conflict_examples = []
    for item in bins:
        bin_id = item['id']
        old = located[bin_id]
        has_existing = old['latitude'] is not None and old['longitude'] is not None
        counts['baselineLocatedDerivative' if has_existing else 'baselineUnmatched'] += 1
        codes = set(''.join(pair) for pair in bus.ARS.findall(item.get('detail') or ''))
        code = next(iter(codes)) if len(codes) == 1 else None
        bus_point = current.get(code) if code else None
        lot_point = lot_points.get(bin_id)
        if bus_point:
            counts['busCandidate'] += 1
            candidate_ids.add(bin_id)
            if code in historical:
                historical_counts['presentInBoth'] += 1
                before = historical[code]
                if before['name'] != bus_point['name']:
                    historical_counts['nameChanged'] += 1
                if before['node'] != bus_point['node']:
                    historical_counts['nodeChanged'] += 1
                movement = bus.distance_m(before['latitude'], before['longitude'],
                                          bus_point['latitude'], bus_point['longitude'])
                if movement > 50:
                    historical_counts['movedOver50m'] += 1
                if movement > 100:
                    historical_counts['movedOver100m'] += 1
            else:
                historical_counts['newOnly'] += 1
            if has_existing:
                d = bus.distance_m(old['latitude'], old['longitude'],
                                   bus_point['latitude'], bus_point['longitude'])
                if d > 500:
                    large_existing_distance.append({'id': bin_id, 'ars': code,
                        'address': item['address'], 'detail': item['detail'],
                        'currentStopName': bus_point['name'],
                        'historicalStopName': historical.get(code, {}).get('name'),
                        'distanceMeters': d,
                        'stopMovementMeters': bus.distance_m(
                            historical[code]['latitude'], historical[code]['longitude'],
                            bus_point['latitude'], bus_point['longitude'])
                            if code in historical else None})
        elif code:
            historical_counts['missingCurrentPresentHistorical' if code in historical
                              else 'missingBoth'] += 1

        if lot_point:
            counts['lotCandidate'] += 1
            candidate_ids.add(bin_id)
        if bus_point and lot_point:
            counts['bothBusAndLot'] += 1
            longitude, latitude = transformer.transform(lot_point['x'], lot_point['y'])
            d = bus.distance_m(latitude, longitude,
                               bus_point['latitude'], bus_point['longitude'])
            cross_source_distances.append(d)
            if d > 500 and len(conflict_examples) < 12:
                conflict_examples.append({'id': bin_id, 'address': item['address'],
                    'detail': item['detail'], 'ars': code, 'stopName': bus_point['name'],
                    'busToBuildingEntranceMeters': d})
        elif bus_point:
            counts['busOnly'] += 1
        elif lot_point:
            counts['lotOnly'] += 1
        if not has_existing and (bus_point or lot_point):
            counts['newDistinctCandidateBins'] += 1
        if has_existing and (bus_point or lot_point):
            counts['existingBinsWithAlternative'] += 1

    cross_source_distances.sort()
    report = {
        'purpose': 'Candidate comparison only; no promotion to operating DB',
        'denominator': len(bins),
        'snapshots': {'bins': a.bins.name, 'buildingEntrances': '2026-09',
                      'buildingLots': '2026-10', 'busHistorical': '2025-11-17',
                      'busCurrent': '2026-11-02'},
        'sha256': {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in
                   [('bins', a.bins), ('located', a.located),
                    ('busCurrent', a.bus_current), ('busHistorical', a.bus_historical)]},
        'counts': dict(counts), 'historicalBusComparisons': dict(historical_counts),
        'candidateUnion': len(candidate_ids),
        'potentialCoverageIfAllPassedReview': counts['baselineLocatedDerivative']
                                             + counts['newDistinctCandidateBins'],
        'crossSourceDistanceMeters': {'count': len(cross_source_distances),
            'median': cross_source_distances[len(cross_source_distances)//2]
                      if cross_source_distances else None,
            'over50': sum(d > 50 for d in cross_source_distances),
            'over100': sum(d > 100 for d in cross_source_distances),
            'over500': sum(d > 500 for d in cross_source_distances),
            'conflictExamples': conflict_examples},
        'existingProxyToBusOver500m': large_existing_distance,
        'candidateIds': sorted(candidate_ids),
        'caveat': 'Potential coverage is an upper bound, not verified service coverage. All candidate coordinates are proxies.'}
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'counts': report['counts'], 'candidateUnion': len(candidate_ids),
                      'historicalBus': report['historicalBusComparisons'],
                      'crossSource': report['crossSourceDistanceMeters'] | {'conflictExamples': 'in report'}},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
