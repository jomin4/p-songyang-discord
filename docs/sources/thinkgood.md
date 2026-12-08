# 씽굿

- 코드: `contest_radar/collectors/thinkgood.py`
- 요청: POST https://www.thinkcontest.com/thinkgood/user/contest/subList.do
- 방식: 목록 JSON 1~3쪽(`contest_field=CCFD002|CCFD003`)
- 수집 범위: 게임/소프트웨어(`CCFD002`), 과학(`CCFD003`)
- 지역: 국내

![씽굿 수집 영역](img/thinkgood.png)

색은 [범례](README.md#범례)를 따른다.

## 필드 ↔ 사이트 영역

| 카드 필드 | 사이트에서 읽는 곳 |
|---|---|
| 제목 | `program_nm` (화면 `div.tit`) |
| 분류 | `contest_field_nm` (화면 `div.category p`) |
| 주최 | `host_company` (화면 3번째 칸) |
| 마감 | `receive_period` 끝 날짜 (화면 '진행기간') |
| 상금 | `prize_money` (목록 화면에는 없음) |

## 메모

- `process == "END"`인 항목은 건너뛴다.
- 그림은 분야 필터 없는 전체 목록 화면이다. 봇은 같은 화면이 부르는 API에 분야 코드를 붙여 요청한다.
- 분류 이름(게임/소프트웨어, 과학)은 범위가 넓어 태그 보충에 쓰지 않는다. 제목 키워드가 없으면 '기타'.

분야 태그 규칙은 [분류 규칙](README.md#분류-규칙)에 있다.
