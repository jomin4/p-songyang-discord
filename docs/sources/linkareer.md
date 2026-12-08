# 링커리어

- 코드: `contest_radar/collectors/linkareer.py`
- 요청: POST https://api.linkareer.com/graphql (화면: linkareer.com/list/contest)
- 방식: GraphQL `activities` 1쪽(20건)
- 수집 범위: 공모전(유형 `3`) › 과학/공학(카테고리 `35`), 모집 중
- 지역: 국내

![링커리어 수집 영역](img/linkareer.png)

색은 [범례](README.md#범례)를 따른다.

## 필드 ↔ 사이트 영역

| 카드 필드 | 사이트에서 읽는 곳 |
|---|---|
| 제목 | `title` (화면 `h5.activity-title`) |
| 분류 | `categories[].name` (화면에는 필터로만 보임) |
| 주최 | `organizationName` (화면 `p.organization-name`) |
| 마감 | `recruitCloseAt` (화면 D-n) |
| 상금 | `benefits[].name` 혜택 목록 |
| 이미지 | 화면에는 있지만 봇은 쓰지 않음(예시 이미지 사용) |

## 메모

- 과학/공학 카테고리에는 개발과 무관한 공고도 섞여 있다. 제목 키워드가 없으면 '기타'로 올라간다.

분야 태그 규칙은 [분류 규칙](README.md#분류-규칙)에 있다.
