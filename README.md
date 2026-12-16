# 맛집연구소 (matjiplab)

댓글에서 찾은 맛집을 지도와 랭킹으로 보여주는 서비스입니다.

## 첫 번째 지도: 또간집 댓글 맛집 지도

유튜브 또간집 전 회차 댓글 40,522개를 분석해 구독자들이 추천한 맛집을 추출하고,
공공데이터 상가정보로 실존을 확인한 2,095곳(추천 3명 이상)을 지도에 표시합니다.

- `map.html` — 완성된 단일 파일 지도 (브라우저에서 바로 열림)
- `map_template.html` — 지도 UI 템플릿
- `build_map.py` — 데이터·라이브러리를 주입해 map.html 생성
- `collect_episodes.py`, `collect_comments.py` — YouTube Data API 댓글 수집
- `filter_comments.py`, `sample_filter.py` — 추천 패턴 필터
- `extract_gemini.py` — Gemini로 맛집 이름/지역/메뉴 추출
- `validate_sbiz.py` — 공공데이터 상가정보 매칭 검증
- `data/review_overrides.json` — 수동 검수 판정 기록
- `vendor/` — Leaflet, markercluster, 한국 행정구역 경계 (인라인용)

댓글 원본과 상가정보 캐시는 용량 때문에 저장소에 포함하지 않습니다.
