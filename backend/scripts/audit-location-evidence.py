#!/usr/bin/env python3
"""Separate reference-point checks from evidence of an actual bin position.

Reads the ignored offline review queue and writes only to an explicit working path.
No coordinate is promoted or written to a service database.
"""
import argparse
import collections
import json
from pathlib import Path


def classify(row):
    flags = set(row['manualReviewReasons'])
    sources = set(row['sources'])
    if 'bus_stop' in sources:
        bus_checks = {
            'ars_unique_current': bool(row['ars'] and row['busPoint']),
            'historical_ars_unique': 'ars_missing_or_ambiguous_historical' not in flags,
            'stop_name_stable': 'stop_name_changed_since_historical' not in flags,
            'stop_point_stable_50m': 'stop_moved_over_50m_since_historical' not in flags,
            'detail_name_overlap': row['nameEvidence'] == 'overlap',
            'district_independent': 'district_not_independently_verified' not in flags,
        }
    else:
        bus_checks = None
    if 'building_entrance' in sources:
        building_checks = {
            'unique_lot_to_entrance': bool(row['buildingPoint']),
            'snapshot_aligned': 'building_and_coordinate_snapshot_mismatch' not in flags,
            'district_in_lot_key': bool(row['district']),
            'district_independent': False,
        }
    else:
        building_checks = None
    conflict = row['busToBuildingMeters'] is not None and row['busToBuildingMeters'] >= 50
    # These are evidence-review groups, never automatic service-promotion groups.
    if conflict or 'stop_moved_over_50m_since_historical' in flags:
        group = 'conflicting_reference_points'
    elif 'stop_name_different' in flags or 'stop_name_insufficient' in flags:
        group = 'weak_original_to_facility_link'
    elif 'stop_name_changed_since_historical' in flags:
        group = 'changed_facility_name'
    elif sources == {'building_entrance'}:
        group = 'unique_building_proxy_snapshot_gap'
    else:
        group = 'stable_bus_proxy_pending_district_and_bin_proof'
    return {
        'id': row['id'], 'referenceReviewGroup': group,
        'busReferenceChecks': bus_checks, 'buildingReferenceChecks': building_checks,
        'crossSourceConflict50m': conflict,
        'actualBinVerified': False,
        'servicePromotion': 'not_authorized',
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--review', type=Path, required=True)
    parser.add_argument('--located', type=Path, default=Path('backend/data/seoul-bins-located-202609.json'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if 'working' not in args.output.parts:
        parser.error('Output must be inside a working directory')
    source = json.loads(args.review.read_text())
    rows = [classify(row) for row in source['reviewQueue']]
    groups = collections.Counter(row['referenceReviewGroup'] for row in rows)
    located = json.loads(args.located.read_text())
    existing = [row for row in located['items'] if row['latitude'] is not None]
    assert len(rows) == source['counts']['newCandidates']
    assert len(existing) == located['locatedCount']
    assert sum(groups.values()) == len(rows)
    assert all(not row['actualBinVerified'] and row['servicePromotion'] == 'not_authorized' for row in rows)
    report = {
        'purpose': 'Reference evidence triage only; no actual-bin proof or service publication',
        'sourceReviewHashes': source['sourceHashes'],
        'newCandidateCount': len(rows),
        'referenceReviewGroups': dict(sorted(groups.items())),
        'existingCoordinateAudit': {
            'count': len(existing),
            'actualBinVerifiedByAvailableFields': 0,
            'coordinateKind': located.get('coordinateKind'),
            'coordinateSource': located.get('coordinateSource'),
            'note': 'Zero means no per-bin actual-position proof in this input, not that every coordinate is wrong.'
        },
        'automaticActualBinPromotions': 0,
        'rows': rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({key: report[key] for key in ('newCandidateCount', 'referenceReviewGroups',
                                                   'existingCoordinateAudit', 'automaticActualBinPromotions')},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
