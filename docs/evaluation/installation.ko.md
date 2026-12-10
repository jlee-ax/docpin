# 0.1.44 설치 및 롤백 시험

<p align="center"><a href="../../README.ko.md">DocPin</a> · <a href="installation.md" lang="en">English</a> · <strong>한국어</strong> · <a href="installation.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="installation.ja.md" lang="ja">日本語</a></p>

시험한 ZIP과 v0.1.44 릴리스에서 다운로드한 ZIP의 SHA-256은 모두 `d508794ef444b9c40214ac1c91fb1b5ed3a51ebe789321c98fed4d4c44273521`입니다. 아래 결과는 이 패키지 기준입니다. [릴리스](https://github.com/jlee-ax/docpin/releases/tag/v0.1.44) · [배포 워크플로](https://github.com/jlee-ax/docpin/actions/runs/48295603263)

| 환경 | 관측 결과 |
| --- | --- |
| Apple Silicon Mac, Docker 없음 | 승인 후 Docker가 시작되고 파서와 검색 서비스 준비가 끝나자 DocPin이 열렸습니다. |
| Windows x64 VM, Docker 없음, WSL 2 준비됨 | 표준 사용자가 설치를 시작해 앱을 열었습니다. |
| Windows x64 VM, 가상화 기능을 켜려면 재부팅 필요 | 앞선 관리자 인증은 두 번 실패했습니다. 승인한 실행에서는 재부팅 뒤 같은 표준 사용자가 로그인하자 설치가 한 번 재개됐습니다. 추가 명령이나 설치 동의는 필요하지 않았습니다. |
| 두 플랫폼에서 0.1.43 업데이트 | 포트를 의도적으로 점유해 0.1.44 시작에 실패하도록 했습니다. 두 환경 모두 0.1.43으로 복구됐고 포트를 비운 뒤 기존 시험 PDF, 주석, 답변을 다시 열었습니다. |

업데이트 전후 설치 경로·포트·연구 데이터·설정을 대조했습니다. 계정 구성 보존은 합성 설정으로 확인했으며 설치 시험 중 모델 호출은 없었습니다. [결과와 원자료 해시](records/install-receipts.json)
