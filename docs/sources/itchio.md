# itch.io

- 코드: `contest_radar/collectors/itchio.py`
- 요청: https://itch.io/jams/upcoming
- 방식: 목록 HTML 1쪽
- 수집 범위: 전체(예정 게임잼)
- 지역: 해외

![itch.io 수집 영역](img/itchio.png)

색은 [범례](README.md#범례)를 따른다.

## 필드 ↔ 사이트 영역

| 카드 필드 | 사이트에서 읽는 곳 |
|---|---|
| 제목 | `h3 a` |
| 이미지 | `div.jam_cover img` |
| 주최 | `div.hosted_by a` |
| 마감·행사일 | `div.timestmap`의 시작 시각 + `span.date_duration` 기간 |
| 인기 | `.jam_stats .number` → "N명 참가" |
| 장소 | 항상 온라인 |

## 메모

- 항상 게임 태그.
- 180일보다 긴 잼은 마감 없이 둔다.

분야 태그 규칙은 [분류 규칙](README.md#분류-규칙)에 있다.
