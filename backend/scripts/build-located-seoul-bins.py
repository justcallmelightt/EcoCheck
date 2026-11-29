#!/usr/bin/env python3
"""Attach verified address entrance proxies to the Seoul bin catalog.

The input X/Y coordinates are GRS80 UTM-K (EPSG:5179). A matched building
entrance is only an address proxy; it is not a surveyed bin position.
"""

import argparse
import json
from pathlib import Path

from pyproj import Transformer


def build(bins_path: Path, matches_path: Path) -> dict:
    catalog = json.loads(bins_path.read_text(encoding="utf-8"))
    matches = json.loads(matches_path.read_text(encoding="utf-8"))
    if catalog.get("sourceDate") != "2025-11" or matches.get("matchedBins") is None:
        raise ValueError("예상한 서울시 수거함/주소 매칭 데이터가 아닙니다.")

    items = catalog["items"]
    by_id = {item["id"]: item for item in items}
    if len(by_id) != len(items) or len(items) != catalog["count"]:
        raise ValueError("수거함 ID 또는 원본 개수가 일치하지 않습니다.")

    transformer = Transformer.from_crs("EPSG:5179", "EPSG:4326", always_xy=True)
    located_ids = set()
    for match in matches["items"]:
        longitude, latitude = transformer.transform(match["x"], match["y"])
        if not (37 <= latitude <= 38 and 126 <= longitude <= 128):
            raise ValueError(f"서울 범위를 벗어난 좌표: {match['roadAddress']}")
        for bin_id in match["binIds"]:
            if bin_id not in by_id or bin_id in located_ids:
                raise ValueError(f"누락 또는 중복된 수거함 ID: {bin_id}")
            bin_item = by_id[bin_id]
            if bin_item["district"] != match["district"]:
                raise ValueError(f"자치구가 다른 수거함 ID: {bin_id}")
            bin_item["latitude"] = round(latitude, 8)
            bin_item["longitude"] = round(longitude, 8)
            located_ids.add(bin_id)

    if len(located_ids) != matches["matchedBins"]:
        raise ValueError("매칭 수거함 개수가 메타데이터와 다릅니다.")
    if len(matches["items"]) != matches["matchedAddresses"]:
        raise ValueError("매칭 주소 개수가 메타데이터와 다릅니다.")
    if any((item["latitude"] is None) != (item["longitude"] is None) for item in items):
        raise ValueError("위도와 경도 중 한쪽만 있는 항목이 있습니다.")

    catalog["coordinateSource"] = matches["source"]
    catalog["coordinateSourceUrl"] = matches["sourceUrl"]
    catalog["coordinateCRS"] = "EPSG:5179 (GRS80 UTM-K) → EPSG:4326 (WGS84)"
    catalog["coordinateKind"] = "도로명주소 건물 주출입구 대리 좌표"
    catalog["accuracyNote"] = matches["accuracyNote"]
    catalog["locatedCount"] = len(located_ids)
    catalog["unlocatedCount"] = len(items) - len(located_ids)
    catalog["notice"] = (
        "원본에는 수거함 좌표가 없습니다. 좌표가 있는 항목도 같은 도로명주소의 "
        "건물 출입구 대리 위치이며 실제 수거함 위치가 아닙니다."
    )
    return catalog


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bins", type=Path)
    parser.add_argument("matches", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(f"출력 파일이 이미 있습니다: {args.output}")
    result = build(args.bins, args.matches)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"수거함 {result['count']:,}건 중 좌표 {result['locatedCount']:,}건, 미확정 {result['unlocatedCount']:,}건")


if __name__ == "__main__":
    main()
