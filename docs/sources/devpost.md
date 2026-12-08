# Devpost

- 코드: `contest_radar/collectors/devpost.py`
- 요청: https://devpost.com/api/hackathons?status[]=upcoming&status[]=open
- 방식: 공식 API 1~3쪽
- 수집 범위: 전체(모집 중·예정 해커톤)
- 지역: 해외

## 필드 ↔ 사이트 영역

| 카드 필드 | 사이트에서 읽는 곳 |
|---|---|
| 제목 | `title` |
| 주최 | `organization_name` |
| 마감 | `submission_period_dates`의 끝 |
| 상금 | `prize_amount` (태그 제거) |
| 이미지 | `thumbnail_url` |
| 장소 | `displayed_location.location` |
| 인기 | `registrations_count` → "N명 등록" |

## 메모

- 항상 해커톤 태그.
- **그림 없음**: 목록 화면이 자동 브라우저에 봇 확인("잠시만 기다리십시오") 화면을 띄운다. 확인 절차는 풀지 않는다. 봇은 같은 데이터를 공식 API로 받으므로 수집에는 영향이 없다.

분야 태그 규칙은 [분류 규칙](README.md#분류-규칙)에 있다.
