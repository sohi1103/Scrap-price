# 오늘의 단가표

고철·비철 단가표와 국제 시세를 보여 주는 웹앱(PWA)입니다.
휴대폰 브라우저에서 열고 **홈 화면에 추가**하면 앱처럼 열립니다.

- `index.html` — 웹앱 본체 (단가표·계산기·기록·국제시세)
- `prices.json` — 참고 시세·국제 시세·환율·전망·뉴스 (매일 아침 6시 KST 자동 갱신)
- `manifest.json`, `sw.js`, `icon-*.png` — 홈 화면 추가·오프라인 캐시용
- `.github/workflows/update-prices.yml` — 매일 06:00 KST 시세 자동 수집 (수동 실행 버튼 포함)
- `scripts/update_prices.py` — 시세 수집 스크립트
