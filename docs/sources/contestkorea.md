# 공모전코리아

- 코드: `contest_radar/collectors/contestkorea.py`
- 요청: https://www.contestkorea.com/sub/list.php?int_gbn=1&Txt_bcode=030310001
- 방식: 목록 HTML 1~2쪽
- 수집 범위: 학문•과학•IT (`Txt_bcode=030310001`)
- 지역: 국내

![공모전코리아 수집 영역](img/contestkorea.png)

색은 [범례](README.md#범례)를 따른다.

## 필드 ↔ 사이트 영역

| 카드 필드 | 사이트에서 읽는 곳 |
|---|---|
| 제목 | `div.title a span.txt` |
| 분류 | `span.category` (여러 개면 쉼표로 이음) |
| 주최 | `ul.host li.icon_1` ("주최 ." 떼어 냄) |
| 마감 | `span.step-1` 접수 기간의 끝 날짜 |
| 인기 | `span.icon_like` → "관심 N" |

## 메모

- `div.d-day span.condition`이 '마감'·'종료'인 항목은 건너뛴다.
- 상금·이미지·행사일은 목록에 없다.

분야 태그 규칙은 [분류 규칙](README.md#분류-규칙)에 있다.
