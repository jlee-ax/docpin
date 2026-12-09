<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center"><strong>Codex를 위한 원문 근거 기반 PDF 연구.</strong></p>
<p align="center">
  <a href="#설치">설치</a> ·
  <a href="#evidence-실행-아키텍처">아키텍처</a> ·
  <a href="docs/INSTALL.ko.md">사용 안내</a> ·
  <a href="https://github.com/jlee-ax/docpin/releases/tag/v0.1.44">게시된 릴리스 v0.1.44</a> ·
  <a href="README.md">English</a>
</p>

<p align="center">
<picture>
  <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/research-workspace.png">
  <source type="image/avif" srcset="docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
  <img src="docs/images/research-workspace.png" width="800" alt="PDF 원문과 출처가 연결된 연구 답변을 보여주는 DocPin 소개">
</picture>
</p>

<sub>소개 애니메이션은 편집된 재구성으로, 실제 화면 녹화나 응답 속도 측정이 아닙니다. 정지 화면은 배포된 UI에 직접 작성한 예제 데이터를 넣어 촬영했습니다. [시각 자료 안내](docs/SCREENSHOTS.md)</sub>

DocPin은 로컬 PDF 리더, 호스트의 Pi 에이전트 런타임, 연구 저장소로 구성된
Codex 플러그인입니다.

**릴리스 노트:** [0.1.44 변경 사항과 검증 범위](CHANGELOG.ko.md).

## Evidence 실행 아키텍처

Evidence는 **구조화된 연구 계획**, **유도를 구분하는 출처 귀속**, **호스트 관리형
실행 하네스**를 결합합니다. 하네스는 질문·원문 세대·현재 답변·적용 가능한 검토 기록을
탐색·작성·검토 역할 사이에 전달합니다.

<a href="docs/images/evidence-method.svg">
  <img src="docs/images/evidence-method.png" alt="DocPin Evidence 실행 하네스와 내부의 전제 근거 판정 알고리즘을 확대한 통합 도식">
</a>

<sub>검토된 결과의 실행 경로와 내부의 근거 사용 판정 알고리즘. [원본 SVG](docs/images/evidence-method.svg)</sub>

- **연구 맥락 구성.** 계획기는 설명 목표·원문 근거 요구·유도 의존 관계를 구분합니다.
  구조화된 문서 레코드, 원문 감사를 거친 시각 관측, 출처 권위를 검토한 외부 구절은
  정확한 출처를 유지합니다. 작성·교정은 동일하게 고정된 근거를 사용하며, 유도를
  평가할 때에도 미해결 원문 요구를 유지합니다.
- **유도 기반 출처 귀속.** 답변 단위의 의미·수학 검토와 구절 단위의 인용 검토를
  분리합니다. 승인된 구절을 유도의 전제로 재사용하려면 출처 결합이 일치하고,
  두 검토의 의존 관계 탐색이 앞선 전제에 도달하며, 작성된 유도 단계 조건을 충족해야 합니다.
  재사용은 전제 지원 범위와 적용 가능한 부정 판정을 보존하며, 상속된 승인으로
  추가 재사용을 허용하지 않습니다.
- **실행 제어.** 호스트는 역할별 맥락과 도구 권한을 설정하고 검토 기록을 해당 답변에
  결합하며, 재시작 후에도 소진한 호출 예산을 유지합니다. 모델이 재작성한 교정본은
  새 검토를 받아야 합니다. 준비된 결과는 전달 전에 저장하고, 재전송 시 서버에
  저장된 답변과 일치하는지 확인합니다.

이 체계가 강제하는 것은 출처 동일성·검토 적용 범위·실행 한도입니다.
근거의 충분성과 추론의 정확성은 모델의 판단 영역입니다.

[연구 과제 표현](plugins/docpin/app/extensions/evidence-obligation-graph.js) ·
[실행 하네스](plugins/docpin/app/scripts/pi_evidence_answer.mjs) ·
[검토·출처 귀속](plugins/docpin/app/extensions/answer-quality.js)

## 연구 모드 구성

| 모드 | 역할 | 결과 |
| :--- | :--- | :--- |
| **Quick** | 현재 문서 읽기와 주석 작업 | 구절 검색·하이라이트·채팅을 통한 메모 삽입 |
| **Evidence** | 문서와 허용된 외부자료를 통한 질문 탐구 | 검토된 설명·유도, 확인 가능한 인용과 맥락별 후속 질문 |
| **History** | 여러 문서에 걸쳐 축적된 연구 종합 | 원문 기반 비교·지식 관계·이론적 기반 분석 |

## 모드별 구현과 보장 범위

### Quick

Quick은 조회한 텍스트 범위를 기준으로 문서 작업을 실행합니다. 구조 파싱과 별도로
PDF.js 텍스트를 사용하며, 버전이 지정된 앵커로 원문·페이지·텍스트 범위를 결합합니다.
**보장 범위:** 원문·연구 범위·PDF 지문·주석 리비전이 달라진 조회 결과는 사용 전에
거부합니다. 구절의 의미적 관련성은 모델이 판단합니다.
[구현](plugins/docpin/app/extensions/quick-reader.js)

### Evidence

주장에 연결된 인용 카드에서 원문 구절·페이지·수식과, 기록된 경우 해당 구절의 선정 이유를
확인할 수 있습니다. Activity는 실행 이벤트를 표시하고, 후속 질문은 필요한 연구를 확장합니다.
**보장 범위:** 검증된 인용은 실제 가져온 원문과 적용 가능한 인용 검토 기록에 연결됩니다.
직접 사실 근거와 유도 전제의 지원 범위를 구분하며, 인용 승인을 전체 답변 승인으로
취급하지 않습니다.

<a href="docs/images/citation-preview.png">
<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="docs/images/citation-preview-mobile-dark.png">
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/citation-preview-dark.png">
  <img src="docs/images/citation-preview.png" alt="원문 구절·페이지 참조·렌더링된 수식을 제공하는 인용 미리보기">
</picture>
</a>

### History

문서 전체 분석과 승인된 Evidence 상호작용에서 별도 검토를 거친 개념·유형화된 관계를
그래프에 축적합니다. History는 그래프로 원문을 탐색한 뒤 정확한 구절을 다시 가져와
새로운 종합 답변을 작성합니다. **보장 범위:** 참조를 원문 세대에 결합하고 비활성 근거를
제외하며, 문서 간 관계 주장에는 그 주장이 의존하는 각 출처의 근거를 요구합니다.
그래프 요약은 탐색 맥락이며 인용의 권위가 되지 않습니다.
[구현](plugins/docpin/app/extensions/history-mode.js)

History의 **Theoretical foundations**는 원문에서 형식적 전제와 설명 원리를 평가합니다.
긍정적인 의존 관계 판정에는 양 끝 개념의 근거와 별도 원문 검토가 필요합니다.
원문이나 그래프 맥락이 바뀌면 해당 판정을 무효화합니다. 이 분석은 중심성 순위와
구분되며 답변 생성의 제어 입력으로 사용하지 않습니다.
[평가 정책](plugins/docpin/app/scripts/pi_history_foundations.py#L42)

<a href="docs/images/research-history.png">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-history-dark.png">
  <img src="docs/images/research-history.png" alt="유형화된 지식 관계·원문 참조·이론적 기반 분석을 보여주는 History 예시">
</picture>
</a>

Library는 원문 활성화·보관을 관리합니다. Research Vault는 모델·계정 설정을 유지하면서
연구 단위를 전환하고 내보냅니다.

## 설치

**Apple Silicon macOS · Windows x64**

DocPin은 연구자의 컴퓨터에서 문서 분석·검색 서비스를 실행하는 Codex 플러그인입니다.
플러그인을 지원하는 Codex 데스크톱과 Codex CLI를 준비하세요. [데스크톱 다운로드](https://chatgpt.com/download/) · [Codex CLI 설치](https://learn.chatgpt.com/docs/codex/cli)

<details>
<summary>권장 사양과 지원 범위</summary>

RAM 16 GiB, Docker 사용 가능 약 8 GiB, Docker 설치 후 여유 공간 10 GiB를 권장합니다.
연구 저장 공간은 별도이며 첫 설치에는 인터넷 연결이 필요합니다.
Windows에서는 Docker Desktop의 WSL2/Linux 컨테이너를 사용합니다.

Intel Mac, Windows ARM, 원격 Docker와 다중 사용자 호스팅은 이번 버전의 지원 범위가
아닙니다. 릴리스 ZIP은 플러그인 패키지이며 서명된 OS 설치 프로그램이 아닙니다.

</details>

아래 명령으로 DocPin 0.1.44를 등록하세요.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.44
codex plugin add docpin@docpin
```

Codex에 **“DocPin의 setup을 실행해 주세요”**라고 한 번 요청하세요. Mac에서는 Codex 대화에서
진행하고, Windows에서는 Codex가 안내한 폴더에서 **DocPin Setup.cmd**를 엽니다. 설치기는
실행 중인 로컬 Docker 엔진을 재사용합니다. Docker가 없으면 설치 여부를 묻고, 승인하면
공식 Docker Desktop 설치 프로그램을 실행합니다.

화면에 표시되는 Docker 약관과 운영체제 권한을 확인하세요. Windows에서 WSL 2를 활성화하려고
재부팅한 경우에는 같은 Windows 계정으로 로그인하면 설치가 자동으로 이어집니다.
문서 분석·검색 서비스가 준비되면 DocPin이 열립니다.

안내에 따라 DocPin의 Pi/OpenAI 인증을 완료합니다. Codex 로그인과는 별도입니다.
기본 설치 경로에서는 제공자 API 키를 직접 입력할 필요가 없습니다.
제공자의 이용 조건과 사용 한도가 적용되며 모델 크레딧은 포함되지 않습니다.

[설치 안내](docs/INSTALL.ko.md) · [문제 해결](docs/TROUBLESHOOTING.md)

현재 배포 경로는 GitHub입니다. 공식 플러그인 디렉터리 등록은 별도입니다.

## 실행 구조와 데이터

**연구 데이터는 로컬에 저장하고, 모델 추론은 외부에서 수행합니다.**
앱은 PDF·대화·연구 기록을 보관합니다. Docker는 파서와 검색 서비스를 실행하고,
호스트의 Pi가 선택한 OpenAI 모델에 연결합니다. 추론·검토에 필요한 질문·문서 일부·이미지는
외부로 전달될 수 있으며 백그라운드 작업도 포함됩니다.
외부자료 조사는 검색 제공자와 원문 사이트에 연결합니다.
[데이터 처리와 보존](PRIVACY.md)

플러그인 갱신과 앱 업데이트는 별개입니다. 앱 관리 시 선택한 설치 위치·포트·연구·설정·계정을
보존합니다. 플러그인만 제거해도 실행 중인 앱이 종료되지는 않으며, 앱 코드 제거는
연구 데이터 삭제가 아닙니다. [업데이트·제거·재설치](docs/MANAGEMENT.md)

## 검증과 지원

[![배포 패키지 검사](https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml/badge.svg)](https://github.com/jlee-ax/docpin/actions/workflows/release-check.yml)

CI는 macOS·Windows·Linux의 패키지 무결성과 문서를 검사하며, 실제 앱 동작이나 모델
품질 시험은 아닙니다. 네이티브 설치·관리와 Codex 통합 검증은
[검증 범위](docs/VALIDATION.md)에 정리했습니다.
독립 검토가 모든 해석·인용의 정확성을 보증하지는 않습니다.

[오류 제보](https://github.com/jlee-ax/docpin/issues)에는 OS, 버전과 재현 절차를 적어주세요.
비공개 PDF·계정 파일·토큰·연구 내보내기·전체 로그는 첨부하지 마세요.
취약점은 [비공개로 제보](https://github.com/jlee-ax/docpin/security/advisories/new)할 수 있습니다.

## 이용 조건

DocPin은 **오픈소스가 아닌 소스 공개 방식**입니다. 개인·연구·조직 내부 사용과 내부 수정을
허용합니다. GitHub 내 보기·포크 등 [이용 조건](LICENSE)에 명시된 예외를 제외한 외부
재배포·재판매·제삼자 대상 호스팅은 별도 허락이 필요합니다.
제삼자 구성요소에는 각각의 [라이선스와 고지](THIRD_PARTY_NOTICES.md)가 적용됩니다.

[릴리스](https://github.com/jlee-ax/docpin/releases) · [변경 이력](CHANGELOG.md) · [보안 정책](SECURITY.md)
