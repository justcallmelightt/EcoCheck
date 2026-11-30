#!/usr/bin/env python3
"""Produce a reproducible, offline review queue; never publish coordinates."""
import argparse
import collections
import hashlib
import importlib.util
import json
import re
from pathlib import Path

from pyproj import Transformer


def module_at(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def name_tokens(value):
    text = re.sub(r'\d{2}\s*[-–−]\s*\d{3}', '', value or '')
    text = re.sub(r'버스정류(?:소|장)|정류(?:소|장)|앞|부근|근처', '', text)
    return re.sub(r'[^가-힣A-Za-z0-9]', '', text).lower()


def name_evidence(detail, stop_name):
    original, official = name_tokens(detail), name_tokens(stop_name)
    if len(original) < 3 or len(official) < 3:
        return 'insufficient'
    return 'overlap' if original in official or official in original else 'different'


def band(meters):
    if meters < 25:
        return '0-25m'
    if meters < 50:
        return '25-50m'
    if meters < 100:
        return '50-100m'
    if meters < 250:
        return '100-250m'
    if meters < 500:
        return '250-500m'
    return '500m+'


def candidate_id(bin_id, kind, source_hash, source_record_id, coordinates):
    identity = json.dumps([bin_id, kind, source_hash, source_record_id, coordinates],
                          ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(identity.encode()).hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--bus-current', type=Path, required=True)
    p.add_argument('--bus-historical', type=Path, required=True)
    p.add_argument('--lot-audit', type=Path, required=True)
    p.add_argument('--bins', type=Path, default=Path('backend/data/seoul-bins-202511.json'))
    p.add_argument('--located', type=Path, default=Path('backend/data/seoul-bins-located-202609.json'))
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    bus_module = module_at('validate-bus-stop-reference')
    lot_module = module_at('validate-building-lot-reference')

    def snapshot(path):
        rows = list(bus_module.read_xlsx(path))
        assert [rows[0].get(c) for c in 'ABCDE'] == [
            'NODE_ID', 'ARS_ID', '정류소명', 'X좌표', 'Y좌표']
        result = collections.defaultdict(list)
        for row in rows[1:]:
            code = str(row.get('B') or '').zfill(5)
            try:
                point = {'name': row['C'], 'node': row['A'],
                         'longitude': float(row['D']), 'latitude': float(row['E'])}
            except (KeyError, ValueError, TypeError):
                continue
            if 125 < point['longitude'] < 130 and 33 < point['latitude'] < 39:
                result[code].append(point)
        return result

    current, historical = snapshot(a.bus_current), snapshot(a.bus_historical)
    lot = json.loads(a.lot_audit.read_text())
    source_hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in
                     [('bins', a.bins), ('located', a.located), ('busCurrent', a.bus_current),
                      ('busHistorical', a.bus_historical), ('lotAudit', a.lot_audit)]}
    bins = json.loads(a.bins.read_text())['items']
    located = {item['id']: item for item in json.loads(a.located.read_text())['items']}
    assert len(located) == len(bins) == len({item['id'] for item in bins})
    transformer = Transformer.from_crs('EPSG:5179', 'EPSG:4326', always_xy=True)
    review = []
    remaining = collections.Counter()
    distances = collections.Counter()
    overlap_distances = collections.Counter()
    evidence = collections.Counter()
    reasons = collections.Counter()
    for item in bins:
        bin_id = item['id']
        old = located[bin_id]
        old_point = old['latitude'] is not None and old['longitude'] is not None
        codes = sorted(set(''.join(pair) for pair in bus_module.ARS.findall(item.get('detail') or '')))
        code = codes[0] if len(codes) == 1 else None
        stops = current.get(code, []) if code else []
        stop = stops[0] if len(stops) == 1 else None
        lot_point = lot['candidatePoints'].get(bin_id)
        if not old_point and not (stop or lot_point):
            if len(codes) > 1:
                remaining['multiple_ars_codes'] += 1
            elif len(codes) == 1 and not stops:
                remaining['ars_not_in_current_reference'] += 1
            elif len(codes) == 1 and len(stops) > 1:
                remaining['duplicate_ars_in_reference'] += 1
            elif lot_module.LOT.match(item.get('address') or ''):
                status = lot['byBinStatus'].get(bin_id)
                if status == 'lotNotInBuildingDB':
                    remaining['lot_not_in_building_db'] += 1
                elif status == 'multipleBuildingsOrCoordinates':
                    remaining['lot_multiple_buildings_or_coordinates'] += 1
                elif status == 'buildingWithoutEntranceCoordinate':
                    remaining['lot_building_without_entrance_coordinate'] += 1
                else:
                    raise AssertionError('Unexpected lot status: ' + str(status))
            elif re.search(r'\d', item.get('address') or ''):
                remaining['other_address_with_number'] += 1
            else:
                remaining['address_without_number'] += 1
            continue
        if stop and old_point:
            d = bus_module.distance_m(old['latitude'], old['longitude'],
                                      stop['latitude'], stop['longitude'])
            distances[band(d)] += 1
        else:
            d = None
        cross = None
        if stop and lot_point:
            longitude, latitude = transformer.transform(lot_point['x'], lot_point['y'])
            cross = bus_module.distance_m(latitude, longitude, stop['latitude'], stop['longitude'])
            overlap_distances[band(cross)] += 1
        if old_point:
            continue
        flags = []
        if stop:
            match = name_evidence(item.get('detail'), stop['name'])
            evidence[match] += 1
            if match != 'overlap':
                flags.append('stop_name_' + match)
            before = historical.get(code, [])
            if len(before) != 1:
                flags.append('ars_missing_or_ambiguous_historical')
            else:
                movement = bus_module.distance_m(before[0]['latitude'], before[0]['longitude'],
                                                 stop['latitude'], stop['longitude'])
                if movement > 50:
                    flags.append('stop_moved_over_50m_since_historical')
                if before[0]['name'] != stop['name']:
                    flags.append('stop_name_changed_since_historical')
            # Bus source has no district column or district polygon proof.
            flags.append('district_not_independently_verified')
        if lot_point:
            flags.append('building_entrance_is_proxy')
            # The building DB is one month newer than its coordinate reference.
            flags.append('building_and_coordinate_snapshot_mismatch')
        if stop and lot_point:
            flags.append('multiple_source_candidates')
            if cross is not None and cross >= 50:
                flags.append('source_points_50m_or_more_apart')
        flags.append('actual_bin_location_unverified')
        for flag in set(flags):
            reasons[flag] += 1
        bus_candidate = None
        if stop:
            coordinates = [stop['latitude'], stop['longitude']]
            bus_candidate = {'candidateId': candidate_id(bin_id, 'bus_stop_proxy',
                                                          source_hashes['busCurrent'], code, coordinates),
                             'latitude': stop['latitude'], 'longitude': stop['longitude'],
                             'sourceDataset': '서울시 버스정류소 위치정보 OA-15067',
                             'sourceHash': source_hashes['busCurrent'],
                             'sourceRecordId': code, 'matchMethod': 'unique_ars_code',
                             'coordinateKind': 'bus_stop_proxy', 'crs': 'EPSG:4326',
                             'snapshot': '2026-11-02'}
        building_candidate = None
        if lot_point:
            coordinates = [lot_point['x'], lot_point['y']]
            road_id = '|'.join(map(str, lot_point['roadKey']))
            building_candidate = {
                'candidateId': candidate_id(bin_id, 'building_entrance_proxy',
                                            lot['entranceSha256'], road_id, coordinates),
                'x': lot_point['x'], 'y': lot_point['y'], 'roadKey': lot_point['roadKey'],
                'sourceDataset': '행안부 위치정보 요약DB 주출입구 + 건물DB 지번',
                'sourceHash': lot['entranceSha256'], 'buildingSourceHash': lot['buildingSha256'],
                'sourceRecordId': road_id, 'matchMethod': 'unique_lot_building_road_entrance',
                'coordinateKind': 'building_entrance_proxy', 'crs': 'EPSG:5179',
                'snapshot': '2026-09'}
        review.append({'id': bin_id, 'district': item['district'],
                       'address': item['address'], 'detail': item['detail'],
                       'sources': ['bus_stop'] * bool(stop) + ['building_entrance'] * bool(lot_point),
                       'ars': code if stop else None, 'officialStopName': stop['name'] if stop else None,
                       'busPoint': bus_candidate, 'buildingPoint': building_candidate,
                       'nameEvidence': name_evidence(item.get('detail'), stop['name']) if stop else None,
                       'busToBuildingMeters': cross, 'manualReviewReasons': sorted(set(flags)),
                       'promotion': 'manual_review_required'})
    assert len(review) + sum(remaining.values()) == sum(
        x['latitude'] is None for x in located.values())
    report = {'purpose': 'Offline review queue only; no service or operating DB writes',
              'sourceHashes': source_hashes,
              'snapshots': {'bins': '2025-11', 'buildingEntrances': '2026-09',
                            'buildings': '2026-10', 'busCurrent': '2026-11-02',
                            'busHistorical': '2025-11-17'},
              'counts': {'newCandidates': len(review), 'automaticServicePromotions': 0,
                         'manualReview': len(review), 'remainingUnmatchedIfAllApproved': sum(remaining.values()),
                         'existingBusAlternativeDistanceCount': sum(distances.values())},
              'nameEvidence': dict(evidence), 'manualReasonCounts': dict(reasons),
              'distanceBandsExistingProxyToBus': dict(distances),
              'distanceBandsBusToBuildingCandidate': dict(overlap_distances),
              'remainingUnmatchedTypes': dict(remaining), 'reviewQueue': review,
              'caveat': 'A nearby facility is not a surveyed bin location. 50m and 500m are review bands, not allowed service error.'}
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: report[k] for k in ('counts', 'nameEvidence', 'distanceBandsExistingProxyToBus',
                                             'distanceBandsBusToBuildingCandidate', 'remainingUnmatchedTypes')},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
