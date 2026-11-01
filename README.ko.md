<p align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="72" alt="DocPin 로고"></p>
<h1 align="center">DocPin</h1>
<p align="center"><strong>Codex 안에서 이어가는 PDF 연구</strong><br>논문과 답변을 나란히 두고, 설명의 근거까지 확인하세요.</p>
<p align="center"><a href="#시작하기">시작하기</a> · <a href="#논문과-함께-연구하기">주요 기능</a> · <a href="#설치-전-궁금한-점">자주 묻는 질문</a> · <a href="README.md">English</a></p>
<p align="center">Apple Silicon macOS · Windows x64 · <a href="https://github.com/jlee-ax/docpin/releases/tag/v0.1.21">v0.1.21</a></p>

DocPin은 PDF와 대화를 나란히 두는 연구 앱입니다. 증명의 조건을 묻거나, 실험 결과를
찾거나, 앞서 읽은 논문과 비교해 보세요. 대화를 벗어나지 않고 답변의 근거를 미리 읽고,
인용을 눌러 문서의 해당 위치로 이동할 수 있습니다.

<picture>
  <source media="(max-width: 640px)" srcset="docs/images/citation-preview-mobile.png">
  <img src="docs/images/citation-preview.png" alt="원문, 페이지 번호와 수식을 함께 보여주는 DocPin 인용 미리보기">
</picture>

*배포된 UI에 직접 작성한 예제 데이터를 넣어 촬영한 인용 카드입니다. 실제 모델이 생성한 답변 기록은 아닙니다.*

## 시작하기

**플러그인을 지원하는 Codex 데스크톱**, **로컬 Linux Docker 엔진**,
**모델 이용이 가능한 OpenAI 계정**이 필요합니다. Windows에서는 Docker Desktop의
WSL2/Linux 컨테이너를 사용합니다. 권장 사양은 RAM 16 GiB, Docker 사용 가능 메모리
약 8 GiB, Docker 설치 후 여유 공간 10 GiB입니다. 연구 자료를 위한 공간은 별도입니다.

### 1. Codex에서 설치하기

Codex 대화에 다음 내용을 입력하세요.

> https://github.com/jlee-ax/docpin 의 v0.1.21 태그에서 DocPin 플러그인 소스를
> 등록하고 설치한 뒤 setup 스킬을 실행해 주세요. 기존 설치, 연구 데이터와 계정은 보존하세요.

Setup은 전용 Python·Node·Pi 런타임을 준비하고, Docker를 확인한 뒤 버전이 고정된
파서·검색 이미지를 내려받습니다. 시스템 Python·Node는 바꾸지 않습니다.
Docker 설치, OS 권한과 약관 동의는 사용자가 확인해야 합니다.

<details>
<summary>Codex CLI로 설치하려면</summary>

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

그다음 Codex에서 **DocPin setup**을 요청하세요. 플러그인을 추가하는 것만으로 앱이
설치되거나 실행되지는 않습니다.

</details>

### 2. 계정 연결하기

Setup이 알려준 로컬 주소를 여세요. 인증 안내가 나오면 OpenAI 공식 페이지에서
Pi/OpenAI 연결을 완료합니다. **Codex 로그인과는 별도입니다.** 기본 설치 경로에서는
제공자 API 키를 직접 입력할 필요가 없습니다. 계정의 이용 조건과 사용 한도가 적용되며,
모델 크레딧은 포함되지 않습니다.
파일은 로컬에 저장하지만 모델 처리에 필요한 내용은 OpenAI로 전송됩니다.
[외부로 전달되는 정보](PRIVACY.md)를 확인하세요.

### 3. PDF를 열고 질문하기

PDF URL을 입력하거나 파일을 업로드하세요. Evidence 준비 중에는 **Quick**으로
읽기를 시작할 수 있습니다. 근거를 자세히 살펴볼 질문은 **Evidence**를 선택하세요.
History는 연구에 검토된 지식이 추가된 뒤 사용할 수 있습니다.

| 이런 질문을 해보세요 | 모드 |
| --- | --- |
| “주요 실험을 설명하는 문단을 찾아줘.” | Quick |
| “이 결과는 어떤 가정에 의존하며, 각 가정은 증명에서 어떻게 쓰이는가?” | Evidence |
| “이 방법들이 공유하는 가정과 서로 다른 조건을 비교해줘.” | History |

Docker 준비, 포트 충돌이나 기존 설치가 있다면 [설치 상세 안내](docs/INSTALL.ko.md)를 확인하세요.

## 논문과 함께 연구하기

### 참고문헌 목록을 넘어, 설명의 근거까지

**Evidence**에서는 자료 탐색, 답변 작성과 독립 검토를 구분해 진행합니다.
본문 인용에 커서를 올리면 근거 카드를 읽을 수 있고, 클릭하면 문서 위치로 이동합니다.
카드에는 페이지 정보와 렌더링된 수식이 함께 표시됩니다. 주장별 정보가 제공되는 경우,
직접 뒷받침하는 근거와 추론의 전제로 사용한 근거를 구분합니다. 허용된 외부자료 조사는
PDF만으로 부족한 내용을 보완할 수 있습니다.

**Quick**은 읽는 도중의 질문, 구문 검색, 문서 이동과 하이라이트를 위한 가벼운 경로입니다.
Evidence의 독립 검토 과정을 거치지는 않습니다.

<details>
<summary>전체 작업 화면 보기</summary>

![왼쪽 PDF 읽기 영역과 오른쪽 대화 영역으로 구성된 DocPin 첫 실행 화면](docs/images/workspace.png)

실제 첫 실행 화면입니다. 문서나 대화 기록이 앱에 포함되어 배포되지는 않습니다.

</details>

### 앞서 읽은 논문을 다음 연구에 연결하기

**History**는 검토된 개념·방법·결과를 지식 그래프로 연결합니다. 그래프는 탐색을 돕지만
원문 근거를 대신하지 않습니다. 답변할 때는 해당 문서의 근거를 다시 가져오며,
관계를 비교하는 설명에는 그 관계가 의존하는 양쪽 출처의 근거를 사용합니다.

Research Vault에서는 연구 묶음을 저장·전환·내보낼 수 있습니다. 추가 탐구가 유용한
경우에는 다음 질문을 제안해 부족한 부분을 살피거나 연구를 확장하도록 돕습니다.
모든 답변에 추천을 붙이지는 않습니다.

Activity는 탐색·작성·수정·검토의 진행을 보여줍니다. 이런 절차는 답변을 확인할 수 있게
돕는 것이며, **모든 해석과 인용의 정확성을 보증하지는 않습니다.** 중요한 결론은
원문과 함께 확인하세요. [검증 범위와 알려진 한계](docs/VALIDATION.md)

## 설치 전 궁금한 점

<details>
<summary>모든 처리가 내 컴퓨터 안에서 이루어지나요?</summary>

연구 파일과 저장 상태는 로컬에 보관하지만, 모델 추론은 외부에서 이루어집니다.
질문·문서 일부·확인한 이미지가 Pi를 통해 선택한 OpenAI 모델에 전달될 수 있으며,
백그라운드 연구 처리도 포함됩니다. 외부자료 조사 시에는 검색 제공자와 원문 사이트에
연결합니다. [데이터 처리와 보존 안내](PRIVACY.md)를 확인하세요.

</details>

<details>
<summary>업데이트하거나 제거하면 연구 자료도 바뀌나요?</summary>

플러그인 갱신과 앱 업데이트는 별개입니다. 앱 관리기는 선택한 설치 위치·포트·연구·설정·계정을
보존합니다. 플러그인만 제거해도 실행 중인 앱이 종료되지는 않으며, 앱 코드를 지워도 연구는
삭제되지 않습니다. [업데이트·제거·재설치 안내](docs/MANAGEMENT.md)에 따라 진행하세요.

</details>

<details>
<summary>지원하는 컴퓨터와 설치 경로는 무엇인가요?</summary>

Apple Silicon Mac과 Windows x64에서 로컬 Linux Docker 엔진을 사용하는 구성을 지원합니다.
Intel Mac, Windows ARM, 원격 Docker와 다중 사용자 호스팅은 지원 범위가 아닙니다.
위의 GitHub 플러그인 소스를 통해 설치하세요. 공식 플러그인 디렉터리에는 아직 등록되지
않았습니다. 릴리스 ZIP은 플러그인 패키지이며, 서명된 네이티브 OS 설치 프로그램은 아닙니다.

</details>

## 문서와 문의

[설치](docs/INSTALL.ko.md) · [업데이트·제거](docs/MANAGEMENT.md) · [문제 해결](docs/TROUBLESHOOTING.md) · [변경 이력](CHANGELOG.md)

질문이나 재현 가능한 오류는 [Issues](https://github.com/jlee-ax/docpin/issues)에 OS,
버전과 재현 절차를 적어 알려주세요. 계정 파일·토큰·비공개 문서·연구 내보내기·전체 로그는
첨부하지 마세요. 보안 취약점은 [비공개로 제보](https://github.com/jlee-ax/docpin/security/advisories/new)해 주세요.

## 이용 조건

DocPin은 **오픈소스 라이선스가 아닌 소스 공개 방식**입니다. 개인·연구·조직 내부 사용과
내부 수정을 허용합니다. GitHub 내 보기·포크 등 [이용 조건](LICENSE)에 명시된 예외를
제외한 외부 재배포·재판매·제삼자 대상 호스팅은 별도 허락이 필요합니다.
제삼자 구성요소에는 각각의 [라이선스와 고지](THIRD_PARTY_NOTICES.md)가 적용됩니다.
