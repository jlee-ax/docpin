<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center"><strong>Codex에서 PDF를 읽고 원문 근거를 따라 연구합니다.</strong></p>
<p align="center">
  <a href="#설치">설치</a> ·
  <a href="#evidence-원문과-추론의-연결">기술 소개</a> ·
  <a href="docs/INSTALL.ko.md">사용 안내</a> ·
  <a href="https://github.com/jlee-ax/docpin/releases/tag/v0.1.21">v0.1.21</a> ·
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

PDF URL을 열거나 파일을 업로드하고, 문서의 특정 부분을 선택해 질문합니다.
원문과 대화를 나란히 보며 읽기를 이어갈 수 있습니다.

## Evidence: 원문과 추론의 연결

Evidence는 DocPin의 핵심 연구 처리 체계입니다. **원문이 직접 진술한 사실**과
**그 원문을 전제로 답변에서 도출한 내용**을 구분하고, 탐색·작성·검토·수정 과정에서
그 연결을 유지합니다. Pi 하네스는 질문·정확한 원문 기록·현재 답변·적용 가능한 검토
결과를 역할 사이에 전달하며, 각 역할의 도구 권한과 실행 횟수를 제한합니다.

<a href="docs/images/evidence-method.svg">
  <img src="docs/images/evidence-method.png" alt="DocPin Evidence 실행 하네스와 하단에 확대한 근거 사용 판정 알고리즘: 연구와 원문 확보, 설명과 유도, 별도 검토, 범위가 유지되는 전제 재사용과 결과 전달">
</a>

<sub>상단은 검토된 결과의 실행 경로, 하단은 그 안의 전제 재사용 판정 연산을 확대한 하나의 도식입니다. [원본 SVG](docs/images/evidence-method.svg)</sub>

### 작동 알고리즘

1. **연구 과제 구성.** 확인할 원문 근거와 설명할 과제를 구분하고, 계획한 유도에
   필요한 전제를 기록합니다. 문서 구조를 살펴 정확한 구절을 가져오며, 허용된 경우
   페이지 이미지나 외부자료를 조사합니다. 외부 근거는 해당 연구 요구에 맞춰 검토합니다.
2. **고정된 근거로 작성.** 관측한 원문과 근거 충족 여부를 고정한 뒤 정의·가정·유도
   단계를 작성합니다. 미해결 근거 요구가 있다는 이유만으로 확보한 전제에서 가능한
   유도까지 배제하지 않으며, 그 유도를 승인해도 원래의 근거 공백은 그대로 남습니다.
3. **작성된 답변 검토.** 의미 검토와 수학 검토가 각각 의미·설명의 충실성·작성된
   논리의 타당성을 평가합니다. 구절별 인용 검토는 제안된 원문과 진술의 연결을 확인합니다.
   각 판단은 검토한 답변에 결합되며 서로 다른 적용 범위를 갖습니다.
4. **전제 재사용 판정.** 기존 인용 후보에 대해 정확한 출처가 일치하고, 두 검토의
   의존 관계 탐색이 앞선 전제에 도달하며, 보고된 유도가 작성 단계 조건을 충족할 때만
   최초 승인된 구절 검토를 재사용합니다. 이는 전제로서의 지원이며 원문이 결론을
   직접 말했다는 승인이 아닙니다. 적용 가능한 부정적 검토 결과는 계속 유지합니다.
5. **수정과 전달.** 제한된 교정 과정에서도 원문과 소진한 시도 횟수를 유지하며,
   본문이 바뀌면 전체 답변을 새로 검토합니다. 준비된 결과는 전달 전에 보존하고,
   전달 재시도 시 서버에 저장된 답변과 대조합니다.

모델은 설명을 제안하고 의미를 판단하며, 호스트는 출처 동일성·검토 적용 조건·실행 상태를
관리합니다. 별도 검토 호출도 같은 모델 오류를 공유할 수 있습니다. 도식은 검토된 결과의
경로를 나타내며, 경고가 붙는 미검토 본문·원문 발췌 대체 결과·실패 종료는 이 경로 밖에 있습니다.

<details>
<summary>구현 근거와 관련 연구</summary>

배포 앱에 포함된 구현을 직접 확인할 수 있습니다.

- [근거 요구와 유도 의존 관계](plugins/docpin/app/extensions/evidence-obligation-graph.js)
- [실행 관리와 역할별 맥락](plugins/docpin/app/scripts/pi_evidence_answer.mjs)
- [답변 검토와 전제 재사용 판정](plugins/docpin/app/extensions/answer-quality.js): `inheritCheckedPassagePremises` 포함
- [체크포인트 기반 복구와 전달](plugins/docpin/app/scripts/pi_evidence_runner.py)

관련 연구로는 생성된 답변의 사후 출처 확인과 수정을 다룬 [RARR](https://aclanthology.org/2023.acl-long.910/),
인용 평가 체계인 [ALCE](https://aclanthology.org/2023.emnlp-main.398/), 과학 문헌 검색·피드백·인용
검증을 다룬 [OpenScholar](https://www.nature.com/articles/s41586-025-10072-4)가 있습니다.
이 소개는 DocPin에 구현된 절차를 기술합니다. 알고리즘의 신규성·비교 성능 우위나
과학적 추론의 형식 검증을 입증하는 자료는 아닙니다.

</details>

### 근거 확인

인용에 커서를 올리면 원문·페이지·수식이 담긴 카드가 열리고, 클릭하면 문서로 이동합니다.
주장별 정보가 있는 경우 해당 구절의 사용 이유와 직접 근거·유도 전제의 구분을 확인할 수
있습니다. Activity는 실제 수행한 작업을 보여주며, 추가 탐구가 유용한 경우 후속 질문을 제안합니다.

<a href="docs/images/citation-preview.png">
<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="docs/images/citation-preview-mobile-dark.png">
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/citation-preview-dark.png">
  <img src="docs/images/citation-preview.png" alt="원문 발췌, 페이지 번호와 렌더링된 수식을 보여주는 인용 카드">
</picture>
</a>

## Quick: 읽기·탐색·메모

읽는 도중에 질문하고, 구절을 찾아 하이라이트하거나 채팅으로 메모를 삽입합니다.
문서 작업은 모델이 만든 좌표 대신 리더의 텍스트 범위에 연결됩니다. 파서가 문서를
준비하는 동안에도 사용할 수 있으며, Evidence의 독립 검토 단계와는 별도 경로로 응답합니다.

## History: 여러 논문을 이어 연구

History는 개념·주장·방법·결과를 원문과 연결된 그래프로 유지합니다. 독립적으로 검토한
문서 단위 지식과, 승인된 Evidence 상호작용에서 별도 검토를 거친 지식이 축적됩니다.
저장되는 지식은 원래의 출처 참조를 유지하며 답변 본문을 그대로 보관하는 방식은 아닙니다.

새 질문에서는 그래프 관계를 따라 필요한 문서에 접근하고, 정확한 근거를 다시 읽어 새로운
설명이나 논문 간 비교를 구성합니다. 중요한 관계 설명은 그 관계가 의존하는 각 출처의
근거를 요구합니다. 그래프는 탐색 맥락을 제공하고, 답변은 실제로 가져온 원문을 인용합니다.

<a href="docs/images/research-history.png">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-history-dark.png">
  <img src="docs/images/research-history.png" alt="주제별 지식 그래프와 선택한 경사하강법 노드의 관계·원문 근거를 보여주는 History 예시">
</picture>
</a>

**Theoretical foundations**는 어떤 정의·가정·원리가 다른 개념의 기반이 되는지,
그 이유를 원문에 근거해 분석합니다. 후보와 이웃 개념의 원문을 확인하고 별도 검토를 거쳐,
적용 범위가 있는 분석 결과를 그래프에 함께 보여줍니다. 문서 수에 따른 순위나
답변 생성을 지휘하는 신호로 사용하지 않습니다.

Library는 원문 문서를 관리하고, Research Vault는 연구 묶음의 저장·전환·내보내기를
지원합니다. 이 기능들은 각자의 처리·검토 경로를 통해 Evidence와 함께 지속적인 연구를 지원합니다.

## 설치

**Apple Silicon macOS · Windows x64**

DocPin은 로컬 앱을 설치하고 관리하는 Codex 플러그인입니다.
플러그인을 지원하는 Codex 데스크톱과 로컬 Linux Docker 엔진이 필요합니다.

<details>
<summary>권장 사양과 지원 범위</summary>

RAM 16 GiB, Docker 사용 가능 약 8 GiB, Docker 설치 후 여유 공간 10 GiB를 권장합니다.
연구 저장 공간은 별도이며 첫 설치에는 인터넷 연결이 필요합니다.
Windows에서는 Docker Desktop의 WSL2/Linux 컨테이너를 사용합니다.

Intel Mac, Windows ARM, 원격 Docker와 다중 사용자 호스팅은 이번 버전의 지원 범위가
아닙니다. 릴리스 ZIP은 플러그인 패키지이며 서명된 OS 설치 프로그램이 아닙니다.

</details>

### 1. 플러그인 등록

**Codex CLI**가 설치된 환경에서 실행합니다.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

### 2. 로컬 앱 설정

Codex에서 설치된 플러그인의 **setup** 스킬을 실행합니다. 패키지를 검증하고 전용
Python·Node·Pi 런타임을 준비한 뒤 Docker를 확인하고 DocPin을 엽니다.
시스템 Python·Node는 바꾸지 않습니다. Docker 설치, OS 권한과 약관 동의는 사용자
확인이 필요합니다.

### 3. 계정 연결

안내에 따라 DocPin의 Pi/OpenAI 인증을 완료합니다. Codex 로그인과는 별도입니다.
기본 설치 경로에서는 제공자 API 키를 직접 입력할 필요가 없습니다.
제공자의 이용 조건과 사용 한도가 적용되며 모델 크레딧은 포함되지 않습니다.

[설치 안내](docs/INSTALL.ko.md) · [문제 해결](docs/TROUBLESHOOTING.md)

플러그인 등록만으로 앱이 실행되지는 않습니다. 현재 설치 경로는 GitHub이며
공식 플러그인 디렉터리에는 아직 등록되지 않았습니다.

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
