# 검증 범위

<p align="center"><a href="../README.ko.md">DocPin</a> · <a href="VALIDATION.md" lang="en">English</a> · <strong>한국어</strong> · <a href="VALIDATION.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="VALIDATION.ja.md" lang="ja">日本語</a></p>

앱의 과거 동작 시험과 배포 파일 검사는 검증 대상이 다릅니다. [0.1.37 기술 기록](RELEASE-0.1.37.ko.md)은 해당 패키지의 검사를 별도로 설명합니다. 파일 무결성 검사, 스크립트로 만든 답변, 설치 환경의 실제 모델 답변은 각각 다른 동작을 검증합니다. 설치 성공이나 모델 정확도를 모든 환경에 일반화할 수 없습니다.

## 런타임 기준선

- **0.1.17** Apple Silicon Mac과 Azure Windows x64에서 실제 설치, 업데이트 실패 복구, 제거·재설치를 시험했습니다. Quick·Evidence·History 실모델 시험은 연결을 확인한 것입니다.
- **0.1.19** Windows CI에서 설치 위치·수명 주기·데이터 보존·SDK를 검사했습니다. 서비스는 별도로 시험했으며 Docker 없는 CI는 완전한 앱 환경이 아닙니다.
- **0.1.20** Mac·Windows 네이티브 업데이트, 실제 Codex setup·아이콘, 설치·재설치·재시작을 확인하고 연구·계정 해시와 설치 ID를 대조했습니다.

0.1.21은 문서·고지·플러그인 메타데이터와 앱 `package.json` 버전을 바꿨습니다. 그 외 앱 파일과 History 승인 기록은 고정한 0.1.20과 동일합니다. 배포 검사는 이 경계를 확인합니다.

## 배포 검사

목록·안전한 경로·대소문자 충돌·메타데이터, 훅·MCP 추가 여부, 알려진 자격 증명 패턴, 문서 링크와 ZIP 재현성을 확인합니다. GitHub Actions에서는 macOS·Windows·Linux에서 배포본을 검사합니다. Docker 서비스나 Codex GUI 실행 시험은 별도입니다. 격리된 Codex 설정으로 익명 의존성 다운로드와 GitHub 마켓플레이스 등록·설치 경로도 확인합니다. 계정과 연구 데이터는 공개 자료와 CI 산출물에서 제외합니다.

## 알려진 한계

지원 대상은 Apple Silicon macOS와 Windows x64입니다. Windows 첫 실행에서 로딩 표시가 한 번 새로고침으로 복구된 사례의 원인은 확인되지 않았습니다. [문제 해결](TROUBLESHOOTING.ko.md)

검토된 답변·수학적 해석도 틀리거나 불완전할 수 있습니다. 모델 사용 권한, 외부 접속, 문서 분석은 실패할 수 있고 Quick은 검증된 Evidence 대체 수단이 아닙니다. 기존 다크 테마 대비와 로그인 모의 시험의 한계는 이 릴리스에서 바뀌지 않았습니다. 전체 접근성 인증·과거 UI 시험 전수 통과·소수 성공 사례의 성능 벤치마크를 의미하지 않습니다. 비공개 QA·연구·계정 진단은 공개하지 않으며 제3자 감사 결과도 아닙니다.
