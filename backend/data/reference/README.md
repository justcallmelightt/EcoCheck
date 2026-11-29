# 위치 기준자료의 세 영역

| 영역 | 경로 | 용도 | 서비스 조회 |
| --- | --- | --- | --- |
| 원본 | `raw/` | 제공기관 파일 원형과 해시 보존. Git 제외 | 불가 |
| 작업용 | `working/` | 파싱, 후보, 충돌, 거리, 검증 보고서. Git 제외 | 불가 |
| 서비스용 | 기존 `backend/data/seoul-bins-located-202609.json` 및 운영 DB | 검증과 승인 후 확정된 좌표·출처만 제공 | 가능 |

현재 원본과 작업용 파일은 이 디렉터리에 로컬로만 저장한다. 운영 DB와 서비스용 파일을 변경하지 않는다. 신규 매칭 후보는 검증만으로 서비스용으로 승격되지 않는다.

버스 자료 검증 재실행:

```sh
python3 backend/scripts/validate-bus-stop-reference.py \
  backend/data/reference/raw/seoul-bus-stops-20261102.xlsx \
  --output backend/data/reference/working/seoul-bus-stops-20261102-audit.json
```

건물DB는 행안부 주소기반산업지원서비스의 2026-10 `건물DB(월전체)` ZIP을 `raw/juso-building-202610-full.zip`으로 보관했다. 서울 파일(`build_seoul.txt`, `jibun_seoul.txt`)만 스트리밍 분석한다. 기존 2026-09 주출입구 파일은 로컬 다운로드 원본을 입력으로 사용한다.

```sh
python3 backend/scripts/validate-building-lot-reference.py \
  backend/data/reference/raw/juso-building-202610-full.zip \
  /path/to/entrc_seoul.txt \
  --output backend/data/reference/working/juso-building-lot-202610-audit.json
```

지하철 후보 파일은 다음처럼 검증한다. 이어 통합 대조에는 `python3 -m pip install -r backend/scripts/requirements-reference.txt`로 설치한 `pyproj`가 필요하다.

```sh
python3 backend/scripts/validate-subway-entrance-reference.py \
  backend/data/reference/raw/seoul-subway-entrances-nearby-stops-20261130.csv \
  --output backend/data/reference/working/subway-entrance-nearby-stops-20261130-audit.json
python3 backend/scripts/audit-location-candidates.py \
  --bus-current backend/data/reference/raw/seoul-bus-stops-20261102.xlsx \
  --bus-historical backend/data/reference/raw/seoul-bus-stops-20251117.xlsx \
  --lot-audit backend/data/reference/working/juso-building-lot-202610-audit.json \
  --output backend/data/reference/working/integrated-candidates-20261130.json
```

검증에 통과한 후보만 별도 승인 절차를 거쳐 서비스용 데이터에 넣는다. 현재 스크립트에는 운영 DB 연결이나 서비스용 파일 쓰기가 없다.
