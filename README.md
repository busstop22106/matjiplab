# 맛집연구소 (matjiplab)

댓글에서 찾은 맛집을 지도와 랭킹으로 보여주는 서비스입니다.

## 첫 번째 지도: 또간집 본편 + 댓글 맛집 지도

유튜브 또간집 전 회차 본편 출연·1등(또갈집) 데이터와 구독자 댓글 추천 맛집을 분리 저장하고, 지도·리스트·상세 패널에서 **🏆 1등집 · 🎬 본편 출연 · 💬 댓글 추천**으로 구분해 보여줍니다.

- `index.html` — 배포/서버용 지도 (`data/*.json` 런타임 fetch)
- `map.html` — 오프라인·로컬(`file://`)용 단일 파일 지도 (`python3 build_map.py map.html --inline`)
- `map_template.html` — 지도 UI 템플릿
- `build_map.py` — 데이터·경계·라이브러리를 주입해 `index.html` / `map.html` 생성
- `classify_regions.py` — 또간집 회차 기준 동네·도시 권역(`ttRegion`, `ttGroup`, `regions`) 재분류 및 지역별 댓글 언급 통계 산출
- `collect_episode_comments.py` — `Agent-Reach` (`yt-dlp`) 기반 전 회차(`EP.0`~`EP.115`, 116편) 영상별 유튜브 댓글 재수집
- `attribute_comments.py` — 회차 마스터 구축, 나무위키 메타 결합, 댓글 추천 맛집(`byEpisode`) 회차별 귀속
- `data/episodes_master.json` — `EP.0`~`EP.115` 116개 전 회차 마스터(결과 `winner`/`hold`/`withdrawn`, 나무위키 사유, 특수편 태그, 댓글 귀속 통계)
- `data/namu_metadata.json` — 나무위키 또간집 공식 선정 룰(8개) 및 회차별 비고·게스트·특수편 메타데이터
- `data/show_places.json` — 또간집 전 회차(`EP.0`~`EP.115`) 본편 출연/1등집 분리 데이터
- `data/comment_places.json` — 전 회차 유튜브 댓글에서 추출·검증·회차별 귀속(`byEpisode`)한 구독자 추천 맛집(2,095곳) 분리 데이터
- `collect_episodes.py`, `collect_comments.py` — YouTube Data API 댓글 수집
- `filter_comments.py`, `sample_filter.py` — 추천 패턴 필터
- `extract_gemini.py` — Gemini로 맛집 이름/지역/메뉴 추출
- `validate_sbiz.py` — 공공데이터 상가정보 매칭 검증
- `data/review_overrides.json` — 수동 검수 판정 기록
- `vendor/` — Leaflet, markercluster, 한국 행정구역 경계 (인라인용)

댓글 원본과 상가정보 캐시는 용량 때문에 저장소에 포함하지 않습니다. 분리된 `data/comment_places.json` 및 `data/show_places.json`만으로 UI 재빌드가 가능합니다.

## 네이버 지도(NCP Maps) 전환 가이드

기본 엔진은 API 키가 필요 없는 Leaflet이며, 네이버 지도 JS API v3(`oapi.map.naver.com`, `ncpKeyId`) 어댑터와 자동 폴백(키 미설정·`file://`·인증/로드 실패 시 Leaflet 전환)이 내장되어 있습니다.

1. **NCP 콘솔에서 키 발급**
   - 네이버 클라우드 플랫폼 콘솔의 **Services > Application Services > Maps** 에서 신규 Application을 등록하고 **Web Dynamic Map**을 선택합니다. (구 `AI NAVER API`가 아닌 단독 `Maps` 상품 기준 월 600만 건 무료)
   - **Web 서비스 URL**에는 포트·경로를 제외한 도메인만 등록합니다. (예: `https://matjiplab.vercel.app`, `http://localhost`)
   - 요금 초과 방지를 위해 콘솔의 **한도 및 알림 설정**에서 월 호출 상한을 무료 제공량 이하로 설정하는 것을 권장합니다.

2. **즉시 테스트 (재빌드 없이)**
   - 배포 또는 로컬 서버 URL 뒤에 `?naverKey=발급받은_CLIENT_ID`를 붙여 동작을 바로 확인할 수 있습니다.
   - 네이버 키가 적용된 상태에서 Leaflet과 비교하려면 `?engine=leaflet`을 붙이면 됩니다.

3. **영구 적용 (HTML 재빌드)**
   ```bash
   python3 build_map.py index.html --naver-key 발급받은_CLIENT_ID
   python3 build_map.py map.html --inline --naver-key 발급받은_CLIENT_ID
   ```
   (또는 `NAVER_MAP_KEY=발급받은_CLIENT_ID python3 build_map.py index.html`)
