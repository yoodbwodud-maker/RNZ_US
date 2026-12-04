# RN Zone US (미국 주식 + ETF) — 휴대폰만으로 알림 받기

GitHub 서버가 미국 정규장 중 5분마다 대신 실행해서 ntfy로 폰에 푸시합니다.

## 설정 (10분, 한 번만)

1. 폰에 **ntfy** 앱 설치 → 구독(+) → 한국 버전과 다른 주제 이름을 길게 정함 (예: `rnzone-us-kim-8f3k2a`)
2. github.com 로그인 → 우상단 **+ → New repository** → 이름 `rnzone-us`, **Private** 선택 → Create
3. **Add file → Upload files** → 압축을 푼 파일 전부 업로드 (`.github` 폴더 포함) → Commit
   - 폰 브라우저에서 폴더 업로드가 안 되면: 파일 4개를 각각 **Add file → Create new file** 로 만들고 내용 붙여넣기.
     `.github/workflows/rnzone.yml` 은 파일명 칸에 경로 그대로 입력하면 폴더가 생김
4. `config.json` 열기 → 연필(편집) → `ntfy_topic` 을 1번의 주제 이름으로 바꾸고 Commit
5. 저장소 **Settings → Actions → General → Workflow permissions → "Read and write permissions"** 체크 → Save
6. **Actions 탭 → RN Zone US → Run workflow → test_push 체크 → Run** → 폰에 테스트 알림 오면 완료
7. **Actions 탭 → RN Zone US → Run workflow → test_push 체크 해제 → Run** → 초기 종목 감시 등록 완료

이후 미국 정규장 중 자동 실행. 아무것도 켜둘 필요 없음.

## 범위 바꾸기
폰에서 `config.json` 편집 → Commit. 다음 실행부터 반영.
- `arm_lo` / `arm_hi` : 위 RN선 아래쪽/위쪽 %
- `fire_lo` / `fire_hi` : 아래 RN선 아래쪽/위쪽 % (알림)
- `top_n` : 미국 주식 시총 상위 종목수 (기본 500)
- `top_etf_n` : 미국 주요 ETF 종목수 (기본 100, 0으로 설정 시 제외)
- `extra_codes` : 무조건 포함할 추가 티커 예 `["NVDA", "TSLA", "SOXL", "TQQQ"]`

## 알림 기록 및 초기화
- `state.json` 의 `alerts` 에 누적 기록, `states` 에 현재 감시(`ARMED`) 목록 저장
- 감시 상태를 처음부터 다시 시작하려면 `state.json` 파일을 삭제하고 Commit 하면 다음 실행 때 자동 재생성
