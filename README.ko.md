<h1><img src="plugins/docpin/assets/docpin-brand.png" width="40" height="40" alt=""> DocPin</h1>

**Codex에서 PDF를 읽고 원문 근거를 따라 연구하는 앱입니다.**

[설치](#설치) · [v0.1.21](https://github.com/jlee-ax/docpin/releases/tag/v0.1.21) · [검증 범위](docs/VALIDATION.md) · [English](README.md)

DocPin은 PDF와 연구 대화를 나란히 보여줍니다. PDF URL을 열거나 파일을 업로드하고,
문서의 특정 부분에 질문한 뒤 인용을 통해 원문을 확인할 수 있습니다.
Codex 플러그인이 로컬 앱의 설치·관리를 맡으며, 모델 추론은 Pi를 통해 사용자의
OpenAI 계정으로 실행합니다.

## 연구 모드

- **Quick**은 읽는 도중의 질문, 구문 검색과 하이라이트에 사용합니다.
  파서가 Evidence를 준비하는 동안에도 작동하며, Evidence의 독립 검토는 거치지 않습니다.
- **Evidence**는 근거 탐색과 독립 검토를 통해 주장·가정·수학적 추론을 살펴봅니다.
  허용된 외부자료 조사로 출처를 보완할 수 있습니다.
- **History**는 여러 논문의 개념·방법·결과를 연결하며, 검토된 지식이 추가된 뒤 사용할 수
  있습니다. 그래프는 탐색을 안내하고, 답변은 그래프 자체가 아닌 원문 근거를 가져와 인용합니다.

인용에 커서를 올리면 원문·페이지·수식이 담긴 카드가 열리고, 클릭하면 문서로 이동합니다.
주장별 정보가 있는 경우 직접 근거와 추론에 사용한 전제를 구분합니다.
Activity는 해당 요청에서 실제로 수행한 탐색·작성·검토 등의 진행 과정을 표시합니다.

<details>
<summary>인용 카드 예시 보기</summary>

<picture>
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <img src="docs/images/citation-preview.png" alt="원문, 페이지 정보와 렌더링된 수식을 보여주는 인용 카드 예시">
</picture>

배포된 UI에 직접 작성한 예제 데이터를 넣어 촬영했습니다. 실제 모델 답변 기록은 아닙니다.

</details>

Research Vault에서 연구 묶음을 저장·전환·내보낼 수 있습니다.
추가 탐구가 유용한 경우에는 대화 맥락에 맞는 후속 질문을 제안합니다.

## 설치

**Apple Silicon macOS**와 **Windows x64**를 지원합니다. 플러그인을 지원하는 Codex
데스크톱과 로컬 Linux Docker 엔진이 필요합니다. Windows에서는 Docker Desktop의
WSL2/Linux 컨테이너를 사용합니다.

권장 사양은 RAM 16 GiB, Docker 사용 가능 약 8 GiB, Docker 설치 후 여유 공간 10 GiB입니다.
연구 저장 공간은 별도이며 첫 설치는 인터넷 연결이 필요합니다.

### 1. 플러그인 등록

**Codex CLI**가 설치된 환경에서 다음 명령을 실행합니다.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

### 2. 앱 설정과 실행

Codex에서 설치된 플러그인의 **setup** 스킬을 실행합니다. 패키지를 검증하고 전용
Python·Node·Pi 런타임을 준비한 뒤 Docker를 확인하고 로컬 앱을 엽니다.
시스템 Python·Node는 바꾸지 않습니다. Docker 설치, OS 권한과 약관 동의는 사용자
확인이 필요합니다.

### 3. 계정 연결

안내에 따라 DocPin의 Pi/OpenAI 인증을 완료합니다. Codex 로그인과는 별도입니다.
기본 설치 경로에서는 제공자 API 키를 직접 입력할 필요가 없습니다.
제공자의 이용 조건과 사용 한도가 적용되며 모델 크레딧은 포함되지 않습니다.

[설치 안내](docs/INSTALL.ko.md) · [문제 해결](docs/TROUBLESHOOTING.md)

플러그인 등록만으로 앱이 실행되지는 않습니다. 현재 설치 경로는 GitHub이며 공식
플러그인 디렉터리에는 아직 등록되지 않았습니다. 릴리스 ZIP은 플러그인 패키지로,
서명된 OS 설치 프로그램이 아닙니다. Intel Mac, Windows ARM, 원격 Docker와 다중 사용자
호스팅은 이번 버전의 지원 범위가 아닙니다.

## 실행 구조와 데이터

로컬 앱은 PDF·대화·연구 기록을 보관합니다. Docker는 파서와 검색 서비스를 실행하며,
호스트의 Pi 런타임이 선택한 OpenAI 모델에 연결합니다. 추론과 검토에 필요한 질문·문서
일부·이미지는 외부로 전달될 수 있고, 백그라운드 작업도 포함됩니다.
외부자료 조사는 검색 제공자와 원문 사이트에도 연결합니다.
[데이터 처리와 보존](PRIVACY.md)

플러그인 갱신과 앱 업데이트는 별개입니다. 앱 관리 시 선택한 설치 위치·포트·연구·설정·계정을
보존합니다. 플러그인만 제거해도 실행 중인 앱이 종료되지는 않으며, 앱 코드 제거는
연구 데이터 삭제가 아닙니다. [업데이트·제거·재설치](docs/MANAGEMENT.md)

## 검증과 지원

[![배포 패키지 검사](https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml/badge.svg)](https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml)

이 배포 검사는 macOS·Windows·Linux에서 패키지 무결성과 문서를 확인합니다.
실제 앱 동작이나 모델 답변 품질을 시험하는 CI는 아닙니다. 앞서 수행한 네이티브
설치·관리와 Codex 통합 검증, 남아 있는 한계는 [검증 범위](docs/VALIDATION.md)에
정리했습니다. 독립 검토가 모든 해석·인용의 정확성을 보증하지는 않습니다.

[오류 제보](https://github.com/jlee-ax/docpin/issues)에는 OS, 버전과 재현 절차를 적어주세요.
비공개 PDF·계정 파일·토큰·연구 내보내기·전체 로그는 첨부하지 마세요.
보안 취약점은 [비공개로 제보](https://github.com/jlee-ax/docpin/security/advisories/new)할 수 있습니다.

## 이용 조건

DocPin은 **오픈소스가 아닌 소스 공개 방식**입니다. 개인·연구·조직 내부 사용과 내부 수정을
허용합니다. GitHub 내 보기·포크 등 [이용 조건](LICENSE)에 명시된 예외를 제외한 외부
재배포·재판매·제삼자 대상 호스팅은 별도 허락이 필요합니다.
제삼자 구성요소에는 각각의 [라이선스와 고지](THIRD_PARTY_NOTICES.md)가 적용됩니다.

[릴리스](https://github.com/jlee-ax/docpin/releases) · [변경 이력](CHANGELOG.md) · [보안 정책](SECURITY.md)
