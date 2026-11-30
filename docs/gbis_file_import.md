# 버스 노선·정류소 파일 일괄 적재 (API 한도 없이)

경기버스정보 **API 일일 한도(1,000/일)** 를 쓰지 않고, 공공데이터포털의 **파일데이터**를 내려받아 한 번에 적재하는 방법입니다.
파일 다운로드(1회)만 수동이고, 적재 스크립트는 **외부 API를 전혀 호출하지 않습니다.**

## 1. 파일 내려받기 (수동, 1회)

| 데이터 | 주소 | 용도 |
|---|---|---|
| 경기도_버스 노선 경유정류소 정보 | `data.go.kr/data/15124068/fileData.do` | **핵심** (노선별 정류소·좌표) |
| 경기도_버스 노선 인가정보 | `data.go.kr/data/15123951/fileData.do` | 노선 메타(첫차/막차 등) |

- 공공데이터포털 로그인 후 **다운로드** (CSV 또는 TXT)
- 파일이 크면 압축을 풀어 두세요

> 파일데이터는 보통 월 1회 갱신됩니다. 필요할 때 다시 받아 적재하면 됩니다.

## 2. 파일 넣기

```
/root/yp_parity/yp_project/data/gbis/
├── route_station.csv     ← 노선-정류소 파일
└── route_info.csv        ← (선택) 노선 인가정보
```

> `data/gbis/`는 git에서 제외됩니다(대용량).

## 3. 미리보기

```bash
docker exec -i yp_flask python3 /yp_project/scripts/import_gbis_file.py \
  /yp_project/data/gbis/route_station.csv --dry-run
```

출력 예:
```
[import] 파일 route_station.csv · 1,234,567행 · 미리보기
[import] 커버리지 내 노선 412개 · 제외 행 1,210,000개
   ...
```

## 4. 적재

```bash
docker exec -i yp_flask python3 /yp_project/scripts/import_gbis_file.py \
  /yp_project/data/gbis/route_station.csv
```

- **양평·여주 커버리지**(위도 37.18~37.70 / 경도 127.27~127.85) 행만 적재
- `upDown`(상/하행)이 있으면 방향별 노선으로 분리 저장 (`routeId:upDown`)
- 기존 노선은 정류소 목록만 교체

## 5. 반영

```bash
docker restart yp_flask     # 그래프 재구성 (1시간 캐시)
```

## 6. 확인

```bash
docker exec -i yp_flask python3 -c "
from run import app
from models import GbisRoute, GbisRouteStop
with app.app_context():
    print('노선', GbisRoute.query.count(), '정류장', GbisRouteStop.query.count())
"
```

## 지원하는 컬럼 이름

| 항목 | 인식하는 컬럼명(예) |
|---|---|
| 노선ID | `routeId`, `노선ID`, `노선아이디` |
| 노선번호 | `routeName`, `노선번호`, `노선명` |
| 방향 | `upDown`, `상하행`, `방향` |
| 순번 | `staOrder`, `정류소순번`, `순번` |
| 정류소ID | `stationId`, `정류소ID` |
| 정류소명 | `stationName`, `정류소명`, `정류장명` |
| 경도 | `x`, `경도`, `lon`, `lng` |
| 위도 | `y`, `위도`, `lat` |
| 기점/종점 | `startStationName`, `endStationName` |
| 첫차/막차 | `upFirstTime`, `upLastTime` |

구분자는 `,` `|` `\t` 자동 감지, 인코딩은 UTF-8/CP949 자동 처리.

## 대안 (파일 다운로드가 번거로울 때)

1. **TAGO 버스 API 활용신청** (data.go.kr 1613000)
   - 노선/정류소/도착 정보, **10,000회/일**
   - 현재 키는 열차만 등록되어 있어 별도 활용신청 필요
2. **GBIS API 점진 적재** (현재 방식)
   - 1,000/일 한도 내에서 매일 자동 보충 (스케줄러)

## 주의

- 파일데이터는 **로그인 후 다운로드**만 수동입니다. 이후 적재·갱신은 자동화 가능합니다.
- 적재 후 `docker restart yp_flask`로 그래프를 다시 만들어야 검색에 반영됩니다.
