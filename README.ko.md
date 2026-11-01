<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark) and (max-width: 640px)" srcset="docs/images/docpin-header-dark-mobile.png">
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/docpin-header-dark.png">
    <source media="(max-width: 640px)" srcset="docs/images/docpin-header-light-mobile.png">
    <img src="docs/images/docpin-header-light.png" width="960" alt="DocPin: Codex를 위한 PDF 연구 앱">
  </picture>
</h1>

<p align="center">
  <a href="https://github.com/jlee-ax/docpin/releases/latest"><img src="https://img.shields.io/github/v/release/jlee-ax/docpin?color=0a66c2&amp;label=release" alt="최신 릴리스"></a>
  <a href="https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml"><img src="https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml/badge.svg" alt="배포 패키지 검사"></a>
</p>
<p align="center"><strong><a href="#설치">설치</a></strong> · <a href="#연구-방식">주요 기능</a> · <a href="docs/VALIDATION.md">검증 범위</a> · <a href="README.md">English</a></p>

DocPin은 PDF 읽기, 근거를 연결한 답변, 여러 논문을 아우르는 연구를 위한 로컬 작업 공간입니다.
**Codex 데스크톱 플러그인**으로 설치·관리합니다. 문서와 대화를 나란히 두고,
인용을 통해 답변에 사용된 원문으로 돌아갈 수 있습니다.

## 연구 방식

<table>
  <thead><tr><th width="140">모드</th><th>목적과 근거 처리</th></tr></thead>
  <tbody>
    <tr><td><img src="docs/images/mode-quick.png" width="108" height="32" alt="Quick"></td><td>구문 검색, 하이라이트와 읽는 도중의 질문. Evidence의 독립 검토를 거치지 않는 가벼운 경로입니다.</td></tr>
    <tr><td><img src="docs/images/mode-evidence.png" width="108" height="32" alt="Evidence"></td><td>원문 근거에 기반한 설명과 독립 검토. 수학적 추론과 허용된 외부자료 조사를 지원합니다.</td></tr>
    <tr><td><img src="docs/images/mode-history.png" width="108" height="32" alt="History"></td><td>검토된 지식을 바탕으로 여러 논문을 탐구합니다. 답변할 때는 원문 근거를 다시 가져옵니다.</td></tr>
  </tbody>
</table>

History는 검토된 지식이 추가된 뒤 사용할 수 있습니다. 그래프는 탐색을 위한 맥락이며,
원문 근거를 대신하지 않습니다.

## 근거 확인과 연구의 연속성

- **인용 카드:** 커서를 올려 원문을 미리 읽고, 클릭해 문서 위치로 이동합니다.
  페이지와 수식을 함께 표시하며, 주장별 정보가 있는 경우 직접 근거와 추론의 전제를 구분합니다.
- **진행 과정:** Activity에서 탐색·작성·수정·검토를 구분합니다.
  미해결 검토와 승인된 결과를 동일한 상태로 표시하지 않습니다.
- **연구 히스토리:** 여러 논문의 개념·방법·결과를 탐색합니다.
  비교 설명에는 그 관계가 의존하는 양쪽 출처의 근거를 다시 가져옵니다.
- **Research Vault:** 연구 묶음을 저장·전환·내보낼 수 있습니다.
  추가 탐구가 유용한 경우 다음 질문을 제안합니다.

<details>
<summary>인용 카드 예시</summary>

<picture>
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <img src="docs/images/citation-preview.png" alt="원문, 페이지 정보와 렌더링된 수식을 보여주는 인용 카드">
</picture>

배포된 UI에 직접 작성한 예제 데이터를 넣어 촬영했습니다. 실제 모델 답변 기록은 아닙니다.

</details>

독립 검토와 근거 추적이 모든 해석·인용의 정확성을 보증하지는 않습니다.
[검증 범위와 알려진 한계](docs/VALIDATION.md)

## 설치

**Apple Silicon macOS**와 **Windows x64**를 지원합니다. 플러그인을 지원하는 Codex
데스크톱과 로컬 Linux Docker 엔진이 필요하며, Windows는 Docker Desktop의 WSL2/Linux
컨테이너를 사용합니다. Intel Mac, Windows ARM, 원격 Docker와 다중 사용자 호스팅은
이번 버전의 지원 범위가 아닙니다.

**Codex CLI**를 사용할 수 있는 환경에서 버전이 지정된 플러그인 소스를 등록합니다.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

Codex에서 설치된 플러그인의 **setup** 스킬을 실행합니다. 패키지를 검증하고 전용
Python·Node·Pi 런타임을 준비한 뒤 Docker를 확인하고 로컬 앱을 시작합니다.
시스템 Python·Node는 바꾸지 않습니다. Docker 설치, OS 권한, 약관 동의와 OpenAI 인증은
사용자 확인이 필요합니다.

권장 사양은 **RAM 16 GiB**, **Docker 사용 가능 약 8 GiB**, **Docker 설치 후 여유 공간
10 GiB**이며 연구 저장 공간은 별도입니다. 첫 설치는 인터넷 연결이 필요합니다.
플러그인 등록만으로 앱이 실행되지는 않습니다.

[설치 안내](docs/INSTALL.ko.md) · [업데이트·제거·재설치](docs/MANAGEMENT.md) · [문제 해결](docs/TROUBLESHOOTING.md)

현재 설치 경로는 GitHub입니다. 공식 플러그인 디렉터리에는 아직 등록되지 않았습니다.
릴리스 ZIP은 플러그인 패키지이며 서명된 OS 설치 프로그램은 아닙니다.

## 데이터와 계정

연구 파일과 저장 상태는 로컬에 보관하지만 **모델 추론은 외부에서 이루어집니다.**
질문·문서 일부·확인한 이미지가 Pi를 통해 선택한 OpenAI 모델에 전달될 수 있으며,
백그라운드 처리도 포함됩니다. 외부자료 조사는 검색 제공자와 원문 사이트에도 연결합니다.
[데이터 처리와 보존](PRIVACY.md)

DocPin의 Pi/OpenAI 인증은 Codex 로그인과 별도입니다. 이용 가능한 계정이 필요하며,
제공자의 이용 조건과 사용 한도가 적용됩니다. 모델 크레딧은 포함되지 않습니다.
기본 설치 경로에서는 제공자 API 키를 직접 입력할 필요가 없습니다.

플러그인 갱신과 앱 업데이트는 별개입니다. 앱 관리 시 선택한 설치 위치·포트·연구·설정·계정을
보존합니다. 플러그인만 제거해도 실행 중인 앱이 종료되지는 않으며, 앱 코드 제거는
연구 데이터 삭제가 아닙니다.

## 프로젝트 정보

[릴리스](https://github.com/jlee-ax/docpin/releases) · [변경 이력](CHANGELOG.md) · [문의](https://github.com/jlee-ax/docpin/issues) · [보안](SECURITY.md)

오류 제보에는 OS, 버전과 재현 절차를 적어주세요. 비공개 PDF·계정 파일·토큰·연구 내보내기·전체
로그는 첨부하지 마세요. 보안 취약점은 [비공개로 제보](https://github.com/jlee-ax/docpin/security/advisories/new)할 수 있습니다.

**오픈소스 라이선스가 아닌 소스 공개 방식**입니다. 개인·연구·조직 내부 사용과 내부 수정을
허용합니다. GitHub 내 보기·포크 등 [이용 조건](LICENSE)에 명시된 예외를 제외한 외부
재배포·재판매·제삼자 대상 호스팅은 별도 허락이 필요합니다.
제삼자 구성요소에는 각각의 [라이선스와 고지](THIRD_PARTY_NOTICES.md)가 적용됩니다.
