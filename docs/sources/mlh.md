# MLH

- 코드: `contest_radar/collectors/mlh.py`
- 요청: https://www.mlh.com/seasons/<시즌>/events
- 방식: 시즌 페이지 안 `<script data-page="app">` JSON
- 수집 범위: 전체(시즌 행사). 시즌은 끝나는 해 이름, 8월부터 다음 해
- 지역: 해외

![MLH 수집 영역](img/mlh.png)

색은 [범례](README.md#범례)를 따른다.

## 필드 ↔ 사이트 영역

| 카드 필드 | 사이트에서 읽는 곳 |
|---|---|
| 제목 | `name` (화면 `h4`) |
| 행사일 | `startsAt` ~ `endsAt` (화면 날짜 줄) |
| 장소 | `formatLabel` + `location` (화면 도시 줄, In-Person 배지) |
| 이미지 | 화면에는 있지만 봇은 쓰지 않음 |

## 메모

- 항상 해커톤 태그.
- 접수 마감이 없어 카드에는 대회일만 보인다.

분야 태그 규칙은 [분류 규칙](README.md#분류-규칙)에 있다.
