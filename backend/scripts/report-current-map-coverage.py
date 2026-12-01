#!/usr/bin/env python3
"""Offline map coverage report from already acquired EcoCheck files only.

The map contains facility proxy coordinates, not surveyed bin locations.
Requires pyproj and matplotlib for the PNG; no network or database access.
"""
import argparse
import collections
import csv
import hashlib
import json
import math
import re
import statistics
from pathlib import Path

from pyproj import Transformer


def distance_m(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371008.8 * 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def point_for(candidate, transformer):
    if candidate['busPoint']:
        p = candidate['busPoint']
        return (p['latitude'], p['longitude'], '버스정류소')
    p = candidate['buildingPoint']
    lon, lat = transformer.transform(p['x'], p['y'])
    return (lat, lon, '건물 주출입구')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--bins', type=Path, default=Path('backend/data/seoul-bins-202511.json'))
    parser.add_argument('--located', type=Path, default=Path('backend/data/seoul-bins-located-202609.json'))
    parser.add_argument('--review', type=Path, default=Path('backend/data/reference/working/candidate-review-20261130.json'))
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    source = json.loads(args.bins.read_text())['items']
    located_file = json.loads(args.located.read_text())
    located = {r['id']: r for r in located_file['items']}
    review_file = json.loads(args.review.read_text())
    candidates = {r['id']: r for r in review_file['reviewQueue']}
    assert len(source) == len(located) == len(set(located)) == 6849
    assert len(candidates) == review_file['counts']['newCandidates']
    assert all(located[k]['latitude'] is None for k in candidates)
    forward = Transformer.from_crs('EPSG:5179', 'EPSG:4326', always_xy=True)
    projected = Transformer.from_crs('EPSG:4326', 'EPSG:5179', always_xy=True)
    districts = collections.defaultdict(lambda: collections.Counter())
    address_tokens = collections.defaultdict(lambda: collections.Counter())
    old_points, new_points = [], []
    token_re = re.compile(r'(?:^|\s)([가-힣0-9]+(?:동|가))(?:\s|$)')
    for row in source:
        id_, district = row['id'], row['district']
        old, new = located[id_], candidates.get(id_)
        districts[district]['total'] += 1
        status = 'existing' if old['latitude'] is not None else 'candidate' if new else 'missing'
        districts[district][status] += 1
        token = token_re.search(row['address'] or '')
        if token:
            address_tokens[(district, token.group(1))][status] += 1
        if status == 'existing':
            old_points.append((old['latitude'], old['longitude']))
        elif status == 'candidate':
            lat, lon, _ = point_for(new, forward)
            new_points.append((lat, lon))
    assert sum(v['existing'] for v in districts.values()) == 4332
    assert sum(v['candidate'] for v in districts.values()) == 1336
    assert sum(v['missing'] for v in districts.values()) == 1181

    # This is a reproducible local anchor, not a published station-center coordinate.
    station_points = sorted({(r['latitude'], r['longitude']) for r in located.values()
                             if r['latitude'] is not None and '신림역' in (r['detail'] or '')})
    assert len(station_points) >= 3
    anchor = (statistics.median(p[0] for p in station_points),
              statistics.median(p[1] for p in station_points))
    sillim = []
    radii = collections.defaultdict(lambda: collections.Counter())
    for row in source:
        id_ = row['id']
        old, new = located[id_], candidates.get(id_)
        if old['latitude'] is not None:
            lat, lon, kind = old['latitude'], old['longitude'], '기존 건물 출입구 대리점'
            status = 'existing'
        elif new:
            lat, lon, kind = point_for(new, forward)
            status = 'candidate'
        else:
            continue
        distance = distance_m(anchor, (lat, lon))
        for radius in (400, 500, 600):
            if distance <= radius:
                radii[radius][status] += 1
        if distance <= 500:
            sillim.append({'id': id_, 'status': status, 'district': row['district'],
                           'address': row['address'], 'detail': row['detail'], 'kind': kind,
                           'latitude': lat, 'longitude': lon, 'distanceM': round(distance)})
    sillim.sort(key=lambda r: (r['distanceM'], r['id']))
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / 'district-coverage.csv').open('w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['district', 'total', 'existing', 'existing_pct', 'new_candidate',
                    'new_candidate_pct', 'still_missing', 'still_missing_pct', 'possible_upper_bound_pct'])
        for district, c in sorted(districts.items()):
            n = c['total']
            w.writerow([district, n, c['existing'], f"{100*c['existing']/n:.1f}",
                        c['candidate'], f"{100*c['candidate']/n:.1f}", c['missing'],
                        f"{100*c['missing']/n:.1f}", f"{100*(c['existing']+c['candidate'])/n:.1f}"])
    with (args.out / 'address-dong-token-coverage.csv').open('w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['district', 'address_dong_token_not_administrative_dong', 'total',
                    'existing', 'new_candidate', 'still_missing'])
        for (district, token), c in sorted(address_tokens.items()):
            w.writerow([district, token, sum(c.values()), c['existing'], c['candidate'], c['missing']])
    with (args.out / 'sillim-approx-500m.csv').open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=sillim[0].keys(), lineterminator='\n')
        w.writeheader()
        w.writerows(sillim)

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    plt.rcParams['font.family'] = 'AppleGothic'
    fig, ax = plt.subplots(figsize=(10, 11), dpi=180)
    fig.patch.set_facecolor('#fafaf8')
    ax.set_facecolor('#f4f5f2')
    ox, oy = zip(*(projected.transform(lon, lat) for lat, lon in old_points))
    nx, ny = zip(*(projected.transform(lon, lat) for lat, lon in new_points))
    ox, oy, nx, ny = [np.asarray(v) / 1000 for v in (ox, oy, nx, ny)]
    # 1 km grid counts of the already displayed proxy points; not bins per km² of land.
    xedges = np.arange(math.floor(min(ox.min(), nx.min())), math.ceil(max(ox.max(), nx.max())) + 1, 1)
    yedges = np.arange(math.floor(min(oy.min(), ny.min())), math.ceil(max(oy.max(), ny.max())) + 1, 1)
    h, _, _ = np.histogram2d(ox, oy, bins=(xedges, yedges))
    occupied_cells = int(np.count_nonzero(h))
    max_cell_count = int(h.max())
    masked = np.ma.masked_where(h.T == 0, h.T)
    im = ax.pcolormesh(xedges, yedges, masked, cmap='YlGnBu', shading='flat', alpha=.82)
    ax.scatter(nx, ny, s=5, color='#e76b35', alpha=.6, linewidths=0, label='새 후보 대리점 1,336 ID')
    sx, sy = projected.transform(anchor[1], anchor[0])
    ax.scatter([sx / 1000], [sy / 1000], s=65, marker='*', color='#b0293e', label='신림역 주변 임시 기준점')
    circle = plt.Circle((sx / 1000, sy / 1000), .5, fill=False, color='#b0293e', linewidth=1.5)
    ax.add_patch(circle)
    ax.set_aspect('equal')
    ax.set_xlabel('EPSG:5179 동쪽 좌표 (km)')
    ax.set_ylabel('EPSG:5179 북쪽 좌표 (km)')
    ax.set_title('서울 수거함 위치자료 분포 · 기존 시설 대리점과 새 후보', fontsize=14, pad=15)
    ax.legend(loc='lower right', facecolor='white', framealpha=.9)
    cb = fig.colorbar(im, ax=ax, shrink=.72, pad=.02)
    cb.set_label('1 km 격자 내 기존 대리 좌표 행 수')
    fig.text(.07, .04, '행정구역 경계/배경지도 없음 · 점은 실제 수거함 설치 위치가 아님 · 2025-11 원본 기준', fontsize=9)
    fig.savefig(args.out / 'seoul-proxy-coverage.png', bbox_inches='tight')
    plt.close(fig)
    print(json.dumps({'districts': len(districts), 'addressDongTokenRows': sum(sum(c.values()) for c in address_tokens.values()),
                      'addressDongTokens': len(address_tokens), 'sillimAnchor': anchor,
                      'stationAnchorSourceUniquePoints': len(station_points),
                      'sillimCounts': {str(k): dict(v) for k, v in radii.items()},
                      'sillimRows': len(sillim),
                      'sillimUniqueProxyPoints': len({(r['latitude'], r['longitude']) for r in sillim}),
                      'occupiedOneKmCells': occupied_cells, 'maxExistingRowsInOneKmCell': max_cell_count,
                      'sourceSha256': {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                                       for p in (args.bins, args.located, args.review)}}, ensure_ascii=False))


if __name__ == '__main__':
    main()
