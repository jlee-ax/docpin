<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center"><strong>원문 출처에 결합된 에이전트 실행 기반 PDF 연구 시스템.</strong></p>
<p align="center">
  <a href="#설치">설치</a> ·
  <a href="#evidence-실행-아키텍처">아키텍처</a> ·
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

DocPin은 Codex 플러그인과 로컬 PDF 연구 애플리케이션으로 구성됩니다.
Python HTTP 서버가 문서 상태와 연구 저장소를 관리하고, PDF.js가 문서를 렌더링하며,
Docling이 구조화된 문서 레코드를 생성합니다. 호스트의 Pi 런타임은 모델 호출과
문서 도구를 실행합니다. Quick·Evidence·History는 별도의 실행 경로를 갖습니다.

## Evidence 실행 아키텍처

관리형 Evidence 경로는 **역할별 모델 실행**과 **주장 단위 출처 귀속**을 결합합니다.
호스트는 보존된 레코드로 탐색·작성·검토 맥락을 구성하고, 역할별 도구 권한을 설정하며,
호출 전에 실행 예산을 예약·저장합니다. 원문 접근, 답변 타당성, 구절별 인용 검토는
서로 다른 승인 범위의 레코드를 생성합니다.

핵심 연산은 작성된 유도에서 원문 구절을 전제로 사용할 수 있는지 판정하는 것입니다.
정확한 출처 결합, 각 검토가 보고한 의존 관계, 유도 검토 결과를 결합하여 기존
구절 검토 기록을 전제 근거로 재사용합니다. 이 인용은 `derivation_premise`로 기록되며,
원문이 결론을 직접 진술한다는 의미로 취급하지 않습니다.

<a href="docs/images/evidence-method.svg">
  <img src="docs/images/evidence-method.png" alt="DocPin Evidence 실행 하네스와 하단에 확대한 근거 사용 판정 알고리즘: 연구와 원문 확보, 설명과 유도, 별도 검토, 범위가 유지되는 전제 재사용과 결과 전달">
</a>

<sub>관리형 실행 구조와 내부의 근거 사용 판정 연산을 하나로 배치했습니다. 도식의 범위는 검토된 결과의 실행 경로입니다. [원본 SVG](docs/images/evidence-method.svg)</sub>

### 실행 상태와 역할 격리

각 단계는 요청·원문·답변·검토 레코드 중 해당 역할에 적용되는 입력을 전달받습니다.
호스트는 레코드 재사용과 재시작 전에 결합 관계를 검증합니다. 모델과 추론 설정은
요청 시점의 스냅샷으로 고정됩니다.

| 레코드 | 호스트가 검증하는 결합 |
| :--- | :--- |
| 요청 체크포인트 | `request_id`, `claim_id`, 원문 세대, `input_receipt`, 모델·런타임 리비전 |
| 근거 레코드 집합 | 실제 가져온 Evidence ID, 원문 세대 식별자, 허용된 외부 근거 지원 범위 |
| 검토 구성요소 | `answer_sha256`, `input_sha256`, 검토 맥락, 모델 맥락, 검토 세대 |
| 전달 준비 결과 | 보존된 결과 페이로드와 서버의 저장 본문 일치 확인 기록 |

탐색 역할에는 호출 수가 제한된 문서 도구와 허용된 외부자료 도구가 제공됩니다.
작성·교정은 고정된 원문을 사용하며, 검토 입력은 전체 답변 또는 지정된 구절 그룹을
대상으로 구성됩니다. 호출 횟수와 완료 기록은 재시작 후에도 유지됩니다. 이 제약은
[`pi_evidence_answer.mjs`](plugins/docpin/app/scripts/pi_evidence_answer.mjs)에 구현되며,
Python의 [`_validate_job`](plugins/docpin/app/scripts/pi_evidence_runner.py#L5275)
경로에서도 검증합니다.

### 연구 과제 표현과 근거 획득

계획기는 질문을 설명 단위, 원문 근거 요구, 유도로 표현합니다. 각 유도는 필요한
근거 요구의 ID를 `depends_on`에 기록합니다. 근거 충족 기록은 해당 요구를 실제로
가져온 문서·외부·시각 Evidence ID에 연결하며, 미해결 요구를 별도로 유지합니다.
호스트는 [`evidence-obligation-graph.js`](plugins/docpin/app/extensions/evidence-obligation-graph.js)에서
식별자 집합과 출처 조인의 정합성을 검증합니다. 관련성과 충분성은 모델이 판단합니다.

작성 맥락에는 다음 세 경로의 근거가 입력됩니다.

- **문서:** 인벤토리를 순회하여 정확한 레코드를 선택합니다. 도구 결과 기록은
  해당 원문 세대에서 실제로 가져온 레코드를 식별합니다.
- **시각:** 허용된 페이지 읽기가 앵커에 결합된 관측을 생성하고, 별도 원문 감사가
  이를 검토합니다. 작성 단계에는 검토된 관측과 결합 정보가 전달되며, 페이지 픽셀은
  시각 검사 단계에서만 사용됩니다.
- **외부자료:** 질의 구성·후보 선택·SSRF 방어가 적용된 가져오기·출처 권위 검토를
  제한된 트랜잭션으로 실행합니다. 승인된 구절은 근거 요구 ID와 지원 범위를 유지합니다.
  검색 스니펫은 발견용 메타데이터이며, `orientation` 지원은 배경 설명으로 제한됩니다.

작성기는 고정된 근거 레코드를 입력받고 답변과 함께 정확한 근거 사용 관계를 제안합니다.
호스트는 설명에 사용된 리터럴 값을 원문 필드의 정확한 구간에 결합합니다.
미해결 근거 요구가 있어도 확보한 전제에 따른 유도는 검토할 수 있으며, 유도 승인 후에도
해당 근거 충족 기록은 바뀌지 않습니다. 요청·원문 입력은
[`qualityInputs`](plugins/docpin/app/extensions/answer-quality.js#L768)에서 구성합니다.

### 검토 결합과 전제 재사용 판정

의미 검토는 주장 지원과 설명 충실성을, 수학 검토는 원문 충실성과 작성된 논리의
타당성을 평가합니다. 두 검토는 각각 답변 구간 간 의존 관계를 보고합니다.
선택된 출처는 검토 사이에 전달하되 각 검토의 판정은 별도로 유지합니다.
구절별 인용 검토는 더 좁은 범위인 **원문 구절·대상 진술·제안된 사용 유형**을 평가합니다.

[`inheritCheckedPassagePremises`](plugins/docpin/app/extensions/answer-quality.js#L3402)는
아직 승인되지 않은 `local_attribution`, `direct_fact`, `derivation_premise`
후보에 적용됩니다. *segment*는 답변 검토 단위이고, *statement*는
그 안에서 식별된 텍스트 구간입니다. 재사용에는 다음 조건이 모두 필요합니다.

1. **출처 동일성.** 대상 진술과 최초 승인된 앞선 전제의 출처 결합 및 `obligation_id`가
   일치해야 합니다. 로컬 근거의 요구 키는 null입니다. 배경 설명 전용 출처는 제외합니다.
2. **양 끝 진술의 적격성.** 각 진술이 속한 segment의 의미 판정은 `supported` 또는
   `conditional`이어야 하며, 각 진술의 수학 검토 결과는 `faithful: true`여야 합니다.
   전제는 답변 본문에서 대상보다 앞서야 합니다.
3. **의존 관계의 합치.** 각 검토의 `retention_context`를 순회했을 때 대상 segment에서
   전제 segment에 모두 도달해야 합니다. 두 경로 자체가 같아야 하는 조건은 아닙니다.
4. **유도 적격성.** 대상은 `complete: true`, `premises_available: true`인 유도의
   보고된 `shown` 단계에 포함되어야 합니다. 작성된 논리의 타당성이 제공된 경우,
   해당 판정과 보존된 관측이 모두 참이어야 합니다.
5. **단계 소속.** 같은 segment에서는 전제와 대상이 동일한 shown 단계에 포함되어야 합니다.
   다른 segment에서는 대상 segment가 유도에 보고된 segment 집합에 속해야 합니다.

적격 후보에는 최초 구절 검토 기록을 `inherited_use: "derivation_premise"` 및
`premise_statement_id`와 함께 연결합니다. 순회 전에 최초 승인 집합을 스냅샷으로
고정하므로, 상속된 승인을 다시 이용한 재귀적 재사용은 허용되지 않습니다.
판정 결합 시 적용 가능한 내용상 지적과 명시적 외부 인용 거절은 계속 유효합니다.

### 교정·전달과 잔여 오류

교정은 저장된 시도 예산과 동일한 고정 근거 집합 안에서 실행됩니다. 모델이 재작성한
교정본은 전체 답변을 새로 검토합니다. 별도의 종료 경로에서는 검토된 구간을 변경 없이
남기되, 해당 구간이 의존하는 구간도 함께 보존합니다. 원래 검토 기록과 보존된 텍스트의
해시를 기록하고 결과를 `reviewed_limited`로 표시합니다.

제출 전 결과 페이로드를 체크포인트에 저장하며, 복구 시 보존된 결과를 재전송하고
서버의 저장 확인 기록을 대조합니다. 요청 소유권이나 원문 세대의 결합이 무효화되면
이전 체크포인트에 따른 성공 전달을 허용하지 않습니다.

승인 절차는 결정론적 결합 검사와 오류 가능성이 있는 모델 판단으로 구성됩니다.
별도 검토 호출 사이에도 상관된 오류가 발생할 수 있습니다. 경고가 붙는 미검토 본문,
원문 발췌, 실패 종료는 도식의 검토 결과 경로 밖에서 별도로 처리합니다.

<details>
<summary>관련 연구와 평가 범위</summary>

[RARR](https://aclanthology.org/2023.acl-long.910/)는 생성 후 출처 귀속과 수정,
[ALCE](https://aclanthology.org/2023.emnlp-main.398/)는 인용 정확성과 완전성,
[OpenScholar](https://www.nature.com/articles/s41586-025-10072-4)는 과학 문헌 검색·자기 피드백·
인용 검증을 다룹니다. 여기서 기술하는 대상은 DocPin에 구현된 실행 및 근거 사용 프로토콜입니다.
아키텍처 도식과 아래의 배포 검사는 비교 품질·지연 시간·비용의 실험 결과를 입증하지 않습니다.

</details>

### 인용 인터페이스

Evidence·History 인용은 호버 시 원문 발췌·페이지 참조·로컬 KaTeX 렌더링을 제공하고,
활성화 시 원문 문서로 이동합니다. 주장 단위 기록이 있는 경우 출처 귀속 이유와
직접 지원·유도 전제의 구분을 표시합니다. Activity는 제한된 실행 이벤트를 렌더링합니다.
후속 질문은 조건부 출력이며 모든 답변에 강제되는 말미 항목은 아닙니다.

<a href="docs/images/citation-preview.png">
<picture>
  <source media="(max-width: 640px) and (prefers-color-scheme: dark)" srcset="docs/images/citation-preview-mobile-dark.png">
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/citation-preview-dark.png">
  <img src="docs/images/citation-preview.png" alt="원문 발췌, 페이지 번호와 렌더링된 수식을 보여주는 인용 카드">
</picture>
</a>

## Quick: 텍스트 범위 해석

Quick은 모델 본문과 검증된 리더 작업을 반환합니다.
[`docpin_quick_read`](plugins/docpin/app/extensions/quick-reader.js#L12)는 캐시된
PDF 텍스트와 저장된 주석을 검색합니다. 조회한 텍스트 범위에는 페이지 오프셋과
텍스트 버전 해시가 결합되며, 호스트는 이 앵커를 기준으로 하이라이트·메모 위치를
확정합니다. 원문 식별자·연구 범위·PDF 지문·주석 리비전이 일치하지 않는 조회 결과는
거부합니다. Docling이 구조화된 레코드를 준비하는 동안에도 사용할 수 있고,
Evidence 검토 프로토콜과는 별도로 실행됩니다.

## History: 지식 영속화와 원문 기반 종합

History 수집은 PDF 세대별 문서 기준선과 승인된 Evidence 상호작용의 지식 보강이라는
두 입력을 갖습니다. 별도 검토자가 제안된 노드와 유형화된 엣지를 평가한 뒤 저장합니다.
그래프 레코드에는 의미 레이블·요약·정확한 source/Evidence 참조를 유지합니다.
원문 보관 전환이나 파서 세대 변경 시 비활성 근거를 현재 그래프에서 제외합니다.

History 추론은 그래프 순회, 원문 레코드 선택, 정확한 Evidence 조회를 거쳐 답변을
제출합니다. 출처 간 관계를 주장하려면 그 주장이 의존하는 각 출처의 근거가 필요합니다.
그래프 요약과 연관도는 검색 맥락으로 사용하고, 사실 귀속은 가져온 원문 구절에 대해 평가합니다.
저장 구조와 추론 경로는
[`history_sqlite_schema.sql`](plugins/docpin/app/paper_agent/history_sqlite_schema.sql),
[`history-mode.js`](plugins/docpin/app/extensions/history-mode.js)에 정의되어 있습니다.

<a href="docs/images/research-history.png">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-history-dark.png">
  <img src="docs/images/research-history.png" alt="주제별 지식 그래프와 선택한 경사하강법 노드의 관계·원문 근거를 보여주는 History 예시">
</picture>
</a>

**Theoretical foundations**는 가져온 원문 구절을 기준으로 후보 개념을
`formal_prerequisite`, `explanatory_principle`, `not_foundational`로 분류합니다.
긍정 판정에는 각 의존 관계의 양 끝을 뒷받침하는 정확한 인용과 별도 원문 검토가 필요합니다.
보존된 판정은 원문 세대·직접 연결된 노드와 관계·정책·구현 리비전에 결합되며,
해당 입력이 바뀌면 무효화됩니다.
[`평가 정책`](plugins/docpin/app/scripts/pi_history_foundations.py#L42)과
[`캐시 검증`](plugins/docpin/app/paper_agent/history_foundations.py#L33)이 이 분석 뷰를
관리합니다. 결과는 위상 기반 중심성과 구분되며 답변 생성의 제어 입력으로 사용하지 않습니다.

Library는 원문 활성화·보관 상태를 관리합니다. Research Vault는 모델·계정 설정을
유지하면서 앱 소유 연구 상태를 전환·내보냅니다.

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
