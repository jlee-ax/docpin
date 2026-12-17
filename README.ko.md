<h1 align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="44" height="44" alt=""> DocPin</h1>

<p align="center">
  <a href="#성능-평가"><img src="docs/images/badges/evidence.png" width="290" height="55" alt="Evidence: 원문에 근거한 유도"></a>
  <a href="#답변의-보존과-후속-연구"><img src="docs/images/badges/history.png" width="256" height="55" alt="History: 문헌 간 출처 추적"></a>
  <br />
  <a href="#설치"><img src="docs/images/badges/codex.png" width="95" height="24" alt="Codex 플러그인"></a>
  <a href="https://pi.dev/"><img src="docs/images/badges/pi.png" width="79" height="24" alt="모델 실행 프레임워크 Pi"></a>
  <a href="docs/license.ko.md"><img src="docs/images/badges/license.png" width="165" height="24" alt="DocPin 소스 공개 라이선스"></a>
  <a href="#설치"><img src="docs/images/badges/windows.png" width="98" height="24" alt="Windows x64"></a>
  <a href="#설치"><img src="docs/images/badges/macos.png" width="145" height="24" alt="macOS · Apple silicon"></a>
</p>

<p align="center"><a href="README.md" lang="en">English</a> · <strong>한국어</strong> · <a href="README.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="README.ja.md" lang="ja">日本語</a></p>

<p align="center">
  DocPin은 질문별 연구 계획을 수립해 탐색과 추론을 통합합니다.<br />
  연구자는 논문이 보고한 사실과 그 사실에서 새로 도출한 결론을 구분해 살펴볼 수 있습니다.
</p>

<h3 align="center">목차</h3>

<p align="center">
  <a href="#설치">설치</a><br />
  <a href="#데이터-처리">데이터 처리</a><br />
  <a href="#주요-기능">주요 기능</a><br />
  <a href="#아키텍처">아키텍처</a><br />
  <a href="#성능-평가">성능 평가</a><br />
  <a href="#faq">FAQ</a><br />
  <a href="#이용-조건">이용 조건</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/research-workspace.png">
    <source type="image/avif" srcset="docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif">
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-workspace-dark.png">
    <img src="docs/images/research-workspace.png" width="800" alt="연구 질문과 그 근거가 된 원문, 답변을 보여주는 DocPin 소개 화면">
  </picture>
</p>

<sub>[소개 영상 열기(58초)](docs/media/docpin-overview-1600-loop-e8d74ab2f68c.avif?raw=1) · [영상 제작 방식](docs/SCREENSHOTS.ko.md#animated-overview)</sub>

1. DocPin은 PDF 문헌 연구를 위한 에이전트로, Codex 플러그인으로 제공됩니다. 연구자의 질문을 바탕으로 연구 계획을 세우고, 원전에서 확인할 전제와 각 전제에 의존하는 유도 과제를 명시합니다. 현재 문서와 필요한 외부 원전을 조사해 전제별로 출처를 기록하고, 그 과정에서 확인한 개념과 관계를 후속 연구에 활용합니다.
2. 별도 임베딩 모델이나 로컬 GPU 없이 **경량 언어 모델**(기본 모델 GPT‑6 Luna, [GPT‑5.5·GPT‑6 Luna 시험 기록](#성능-평가))로 논문에서 생략한 계산을 전개하고 그 결과가 성립하는 조건까지 밝힐 수 있습니다. 연구용 하네스는 작성에 쓰인 원문 근거를 고정하고, 유도의 타당성과 답변의 충분성을 독립적으로 검토합니다. 모델 실행 프레임워크로는 **Pi**를 사용해 연구자가 연결한 OpenAI 계정으로 모델을 호출하며, 모델과 역할별 추론 강도는 조정할 수 있습니다.
3. DocPin은 작업 목적에 따라 세 가지 연구 모드를 제공합니다. **Quick**은 읽고 있는 문서와 최근 대화를 바탕으로 질문에 바로 답하고, 요청에 따라 구절을 찾거나 주석을 편집합니다. **Evidence**는 연구 질문에 필요한 전제를 원전에서 확인하고, 그 근거로 설명하거나 계산할 수 있는 범위를 제시합니다. **History**는 앞선 연구에서 축적한 개념과 관계를 지식 그래프에서 따라가며, 관련 원문을 다시 찾아 새 질문에 필요한 근거를 종합합니다.

### DocPin이 돕는 연구 과정

- 문헌을 읽다 해석이 어려운 구절을 만나면 그 대목을 선택해 용어나 논증의 의미를 물을 수 있습니다.
- 한 분야의 여러 논문을 검토할 때는 같은 개념을 저자들이 어떻게 정의하고 어떤 가정을 두는지 비교할 수 있습니다.
- 기존 연구의 방법을 새로운 조건에 적용할 때는 어떤 결론이 여전히 성립하고 어떤 가정에 추가 검증이 필요한지 살펴볼 수 있습니다.


## 설치

DocPin은 **Apple Silicon Mac 또는 Windows x64**에서 설치할 수 있습니다. 설치 기준 버전은 [v0.1.50](https://github.com/jlee-ax/docpin/releases/tag/v0.1.50)입니다. 버전별 변경 사항은 [변경 이력](CHANGELOG.ko.md)에서 확인할 수 있습니다.

**<img src="docs/images/badges/step-register.png" width="43" height="22" alt="1단계"> 플러그인 등록** → **<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="2단계"> DocPin 설치 및 실행**

<details open>
<summary><img src="docs/images/badges/step-register.png" width="43" height="22" alt="1단계"> Codex 플러그인 등록</summary>

[ChatGPT 데스크톱 앱 다운로드](https://chatgpt.com/download/) · [Codex CLI 설치 안내](https://learn.chatgpt.com/docs/codex/cli)

Mac의 터미널 또는 Windows의 PowerShell에서 다음 명령을 차례로 실행합니다.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.50
codex plugin add docpin@docpin
```

<sub>버전 태그로 등록한 경우 [안정 채널로 한 번 전환](docs/MANAGEMENT.ko.md)하면 플러그인이 자동으로 갱신됩니다.</sub>

</details>

**<img src="docs/images/badges/step-launch.png" width="43" height="22" alt="2단계"> DocPin 설치 및 실행**

ChatGPT 데스크톱 앱의 **Codex 대화창**에 다음 문장을 입력합니다.

```text
DocPin을 설치하고 열어 주세요.
```

- **Mac**에서는 Codex가 설치를 시작합니다.
- **Windows**에서는 Codex가 안내한 폴더를 파일 탐색기에서 열고 설치 파일 **DocPin Setup.cmd**를 실행합니다. 파일 탐색기가 확장자를 숨기면 **DocPin Setup**으로 표시됩니다.

<details open>
<summary>Docker 설치 동의 및 OpenAI 계정 연결</summary>

- Docker가 없으면 설치 동의를 요청하며, 동의하면 **Docker Desktop** 공식 설치 프로그램이 열립니다. 화면에 표시되는 이용 약관과 권한 요청을 확인합니다. Windows에서 재부팅이 필요한 경우 설치를 시작한 계정으로 로그인하면 설치가 자동으로 재개됩니다. [Docker Desktop 공식 안내](https://docs.docker.com/desktop/)
- DocPin 실행 후 **Sign in to Pi**가 표시되면 모델 호출에 사용할 OpenAI 계정을 연결합니다. 이 계정은 Codex 로그인과 별도로 연결합니다. [모델 실행 도구 Pi의 기능과 지원 모델](https://pi.dev/) · [OpenAI 계정 인증 안내](https://docs.pi.dev/latest/subscriptions#chatgpt-plan)

</details>

DocPin 0.1.50부터는 **Automatically update**를 한 번 설정하여 새 버전이 나올 때마다 별도의 승인 없이도 앱을 업데이트할 수 있습니다. DocPin은 진행 중인 연구 작업 상태를 고려하여 설치와 재시작 시점을 정합니다.

**Notify me when updates are available**을 선택하면 새 버전 알림을 받고 설치 시점은 직접 정할 수 있습니다. 기본값인 **Manual updates**에서는 요청할 때만 새 버전을 확인합니다.

<sub>**Automatically update** 옵션은 Apple Silicon Mac과 Windows x64에서 모두 검증되었으며, `stable`에 연결된 DocPin에서 사용할 수 있습니다.</sub>

<table align="center">
  <thead>
    <tr><th align="center">Automatic Update Settings</th></tr>
  </thead>
  <tbody>
    <tr>
      <td align="center">
        <a href="docs/images/automatic-update-settings.png"><img src="docs/images/automatic-update-settings.png" width="472" alt="DocPin 0.1.50에서 Automatically update를 선택하고 시험용 0.1.51의 릴리스 정보를 펼친 화면" title="화면에 표시된 0.1.51은 업데이트 검증에 사용한 시험용 버전입니다."></a>
      </td>
    </tr>
  </tbody>
</table>

[상세 설치 안내](docs/INSTALL.ko.md) · [업데이트 설정 방법](docs/MANAGEMENT.ko.md#github-안정-채널로-업데이트) · [문제 해결](docs/TROUBLESHOOTING.ko.md) · [설치 및 복구 검증 기록](docs/evaluation/installation.ko.md)

## 데이터 처리

| 구분 | 처리 기준 |
| --- | --- |
| 연구 데이터 저장 | PDF 원본, 주석, 질문과 답변, 지식 그래프는 사용자 컴퓨터의 데이터 디렉터리에 저장합니다. |
| 모델 추론 | 답변 생성·독립 검토·백그라운드 문헌 분석에 필요한 질문, 원문 구절, 선택 영역, 페이지 이미지는 Pi를 통해 사용자가 선택한 OpenAI 모델로 전송될 수 있습니다. 전송된 자료의 보관·이용 기준은 연결된 OpenAI 계정의 서비스 정책에 따릅니다. |
| 외부 문헌 검색 | 검색 서비스에 검색어를 전송하고, 선택한 출처에서 원문을 조회합니다. 업로드한 PDF, 문서 본문, 선택 구절은 검색 요청에서 제외합니다. |
| 데이터 보존 | 앱을 제거해도 연구 데이터와 설정은 사용자 컴퓨터에 남습니다. |

컴퓨터 외부로 전송되는 정보는 [데이터 처리 정책](PRIVACY.ko.md)에, 취약점 신고 절차는 [보안 정책](SECURITY.ko.md)에 안내되어 있습니다.

## 주요 기능

DocPin은 수식에서 변수가 취할 수 있는 범위, 표의 수치가 측정된 조건, 그래프의 축이 나타내는 변수와 범례가 구분하는 집단을 원문에서 확인합니다. 검토된 인용을 열면 판단에 쓰인 구절이나 도표로 돌아갈 수 있습니다. 예를 들어 두 방법의 비용과 성공률이 보고된 실험에서는, 원문의 측정값에 새로운 비용 조건을 적용해 두 방법의 비용 대비 성능이 같아지는 지점까지 계산할 수 있습니다.

한 논문에서 결론을 도출하는 데 쓰인 가정이 다른 문헌에서도 쓰인다면, 두 연구가 그 가정에 의존하는 이유를 각 원문에서 비교할 수 있습니다. DocPin은 문헌 분석에서 축적한 개념 간 관계를 따라 어떤 추론에 그 가정이 필요한지, 어떤 현상이나 결과를 설명하는 데 특정 원리가 쓰이는지 검토합니다. 이를 통해 지금까지 살펴본 연구의 핵심 개념과 그 개념에 의존하는 이론·결과를 확인할 수 있는 **이론적 기반(Theoretical foundations)**을 제시합니다.

### 연구 목적별 활용 범위

<table>
  <thead>
    <tr>
      <th width="136">연구 모드</th>
      <th>적합한 작업</th>
      <th>결과를 활용할 때 확인할 점</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><img src="docs/images/badges/mode-quick.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>Quick</strong></td>
      <td>현재 PDF를 읽으며 개념을 바로 확인하거나, 관련 구절을 찾아 밑줄과 메모를 정리할 때</td>
      <td>그 해석을 연구의 전제로 쓰려면 <strong>Evidence</strong>에서 원문 근거와 추론에 대한 독립 검토를 받으세요.</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-evidence.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>Evidence</strong></td>
      <td>여러 근거를 결합해 결론을 유도하거나, 조건을 바꿔도 같은 결과가 성립하는지 검토할 때</td>
      <td>결과를 인용할 때는 원문에서 확인한 사실과 추가 가정이나 계산으로 도출한 결론을 구분하세요.</td>
    </tr>
    <tr>
      <td><img src="docs/images/badges/mode-history.png" width="22" height="22" align="middle" alt="">&nbsp;<strong>History</strong></td>
      <td>앞선 연구에서 다룬 개념을 따라 관련 문헌을 다시 찾거나, 같은 가정이 연구마다 어떻게 쓰였는지 비교할 때</td>
      <td>지식 그래프의 연결은 관련 원문을 찾는 단서입니다. 연구 간 공통점과 차이는 각 문헌의 인용 구절을 대조해 판단하세요.</td>
    </tr>
  </tbody>
</table>

### 문헌 연구 사례

<table>
  <tbody>
    <tr>
      <td width="33%" valign="top">
        <strong>Quick</strong><br />
        <a href="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif"><img src="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif" alt="원문 검색 결과와 선택한 구절에 저장한 메모" width="100%"></a><br />
        <a href="docs/media/research-examples/01-Quick-Reading-Notes-Shorter-Transitions.gif"><img src="docs/images/badges/mode-quick.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>문서 질의응답과 주석 편집</strong></a><br />
        현재 문서와 최근 대화를 바탕으로 답을 얻고 관련 구절로 이동할 수 있습니다. 밑줄과 메모는 직접 편집하거나 에이전트에게 추가·수정을 요청할 수 있습니다.
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif" alt="실험값에서 도출한 임계값과 계산 근거" width="100%"></a><br />
        <a href="docs/media/research-examples/02-Evidence-Simulator-Follow-Up.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>원문 근거를 결합한 결과 유도</strong></a><br />
        원문에서 확인한 전제와 연구자가 추가한 가정을 구분해 새로운 조건에서의 결론을 유도합니다. 정량적 결과는 수식·측정값부터 중간 계산까지 확인할 수 있습니다.
      </td>
      <td width="33%" valign="top">
        <strong>Evidence</strong><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/media/research-examples/03-Evidence-Neal-Positivity.gif" alt="PDF의 수식 선택 영역과 성립 조건에 관한 답변 및 추천 질문" width="100%"></a><br />
        <a href="docs/media/research-examples/03-Evidence-Neal-Positivity.gif"><img src="docs/images/badges/mode-evidence.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>결론의 성립 조건과 적용 범위 검토</strong></a><br />
        결론을 유도할 때 사용한 가정을 원문과 대조해, 어느 조건에서 같은 결론이 성립하는지 검토합니다. PDF 영역을 지정해 수식·도표를 조사하고, 제안된 후속 질문으로 남은 쟁점을 이어갈 수 있습니다.
      </td>
    </tr>
    <tr>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/media/research-examples/04-History-Replay-Provenance.gif" alt="지식 그래프의 개념 관계와 근거가 된 원문 구절" width="100%"></a><br />
        <a href="docs/media/research-examples/04-History-Replay-Provenance.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>개념과 관계의 출처 추적</strong></a><br />
        지식 그래프에서 개념·방법·결과 사이의 관계를 탐색하고, 각 관계를 기록할 때 인용한 원문 구절을 확인할 수 있습니다.
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/media/research-examples/05-History-One-Shot-and-Replay.gif" alt="여러 문헌의 실험 조건을 대조한 답변과 인용된 실험표" width="100%"></a><br />
        <a href="docs/media/research-examples/05-History-One-Shot-and-Replay.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>문헌 간 근거 비교와 종합</strong></a><br />
        여러 문헌의 전제·방법·결과를 비교해, 여러 연구 결과에서 일관되게 도출되는 결론과 특정 연구 조건에 한정되는 해석을 구분합니다. 각 판단에 사용한 구절을 문헌별로 인용합니다.
      </td>
      <td width="33%" valign="top">
        <strong>History</strong><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/media/research-examples/06-History-Local-to-Shared-v3.gif" alt="이론적 기반 순위표의 Local·Shared 판정과 원문 근거" width="100%"></a><br />
        <a href="docs/media/research-examples/06-History-Local-to-Shared-v3.gif"><img src="docs/images/badges/mode-history.png" width="19" height="19" align="middle" alt="">&nbsp;<strong>이론적 기반의 순위와 재평가</strong></a><br />
        결론에 필요한 전제를 설명 원리보다 먼저 제시합니다. 같은 역할에서는 서로 다른 쓰임이 확인된 항목(<code>Shared</code>)을 우선하며, 원문 근거를 재검토하면 기존 판정과 순위가 달라질 수 있습니다.
      </td>
    </tr>
  </tbody>
</table>

## 아키텍처

### 원문 인용의 범위와 유도의 타당성

<img src="docs/images/badges/mode-evidence.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Evidence</strong>는 각 유도에 필요한 전제를 연구 계획에 명시합니다. 논문에 보고된 인원수로 새로운 비율을 계산하면, 인원수의 출처와 비율을 산출한 논리는 각각 검토해야 합니다. 원문에서 인원수를 정확히 옮겼더라도 분모를 잘못 정하면 비율은 달라집니다. 일부 전제를 확인할 수 없으면 그 한계를 기록하고, 확보한 전제만으로 도출할 수 있는 결론은 별도로 평가합니다.

[![Evidence 실행 경로와 같은 답변 안에서 전제의 인용을 재사용하는 조건](docs/images/evidence-method.png)](docs/images/evidence-method.svg)

*그림 1. 위쪽은 원문 조사에서 답변 작성과 독립 검토에 이르는 경로입니다. 아래쪽은 위쪽의 인용 판정 중, 앞선 전제에 붙은 인용을 후속 유도에도 사용할 수 있는 조건을 확대한 것입니다.*

모델 호출과 세션 실행은 **Pi**가 맡습니다. **DocPin**은 역할별로 입력과 도구 권한을 정하고, 작성에 사용한 원문과 버전을 고정합니다. 의미 검토에서는 답변이 원문의 뜻과 질문의 요구를 충실히 반영하는지, 수학·과학 검토에서는 답변에 명시된 조건과 중간 단계로 결론을 도출할 수 있는지를 독립적으로 평가합니다. 검토 기록은 본문과 검토 입력의 해시(SHA-256)에 연결됩니다. 모델이 답변을 고치면 같은 원문으로 수정본을 다시 검토합니다.

한 답변 안에서 앞선 전제의 인용을 후속 결론에 다시 표시하려면, 구절 단위의 인용 검토에서 해당 원문을 **그 전제의 출처**로 확인해야 합니다. DocPin은 의미 검토와 수학·과학 검토가 기록한 의존 관계가 같은 전제로 이어지는지, 검토한 유도 단계가 답변의 어느 문장에 해당하는지 대조합니다. 따라서 계산 결과 옆의 인용은 계산에 쓴 전제의 출처를 가리킵니다. 출처와 검토 대상의 일치는 코드가 검사하고, 그 전제에서 결론을 도출할 수 있는지는 모델이 판단합니다.

- <img src="docs/images/badges/mode-quick.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>Quick.</strong> 현재 문서와 최근 대화로 직접 답하며, 추가 문맥이 필요할 때 PDF의 페이지 텍스트를 조회합니다. 주석을 편집할 때는 문서에서 확인한 텍스트 범위나 주석 식별자를 사용하고, 변경 전에 문서와 주석 버전을 대조합니다. Quick 답변은 Evidence의 독립 검토를 거치지 않습니다.

### 답변의 보존과 후속 연구

DocPin은 서버에 보내기 전에 답변과 검토 기록을 보존합니다. 중단된 작업을 재개할 때는 요청·원문 버전·실행 설정이 일치하는지 확인합니다. 전송 확인만 누락된 경우에는 보존한 답변을 다시 보내고, 서버가 돌려준 요청 식별자와 상태, 저장된 본문을 대조합니다. 연구자는 지식 그래프 갱신을 기다리지 않고 서버가 수락한 답변을 읽을 수 있습니다.

[![답변을 저장한 뒤 전송 확인과 조건부 지식 등록이 분기하는 과정](docs/images/evidence-execution-continuity.png)](docs/images/evidence-execution-continuity.svg)

*그림 2. 서버는 답변을 저장할 때 후속 분석 대상인 경우에만 등록 정보를 함께 기록합니다. 이후 지식 축적 작업이 지연되거나 실패해도 저장된 답변은 유지됩니다.*

- <img src="docs/images/badges/mode-history.png" width="20" height="20" align="middle" alt="">&nbsp;<strong>History.</strong> 질문과 독립적으로 각 PDF에서 개념과 관계를 추출합니다. 해당 문서 버전의 분석이 끝나면 검토된 Evidence 답변의 인용 구절을 분석해 그래프를 보완합니다.
  - **후보 선정.** SQLite에서 현재 버전의 원문 참조가 있는 활성 문헌과 노드를 조회합니다. 모델은 개념명·별칭·요약을 비교해 대상 문헌을 좁히고, 개념의 동일성이나 사용·확장 등의 관계를 검토할 노드 쌍을 선별합니다.
  - **관계 판정.** 양쪽 문헌의 해당 버전에서 원문을 다시 조회해 개념의 동일성 또는 관계의 유형과 방향을 판정합니다. 독립 검토에서 승인된 동일 개념은 병합하고 관계는 유향 간선으로 기록합니다. SQLite에는 양쪽 문서 ID·분석 버전·원문 항목 ID를 함께 저장합니다.
  - **질문별 탐색.** 개념명·별칭·요약의 부분 일치로 출발 노드를 찾습니다. 확장 탐색은 출발 노드를 먼저 제시하고, 4홉 이내의 다른 노드를 Personalized PageRank 점수순으로 정렬합니다. **이론적 기반**으로 선정된 개념도 새 답변에 쓰려면 해당 요청에서 관련 원문을 다시 조회해야 하며, 문헌 간 비교는 양쪽 원문으로 독립 검토합니다.

  > <sub>검색어와 일치하는 표현을 찾아 인접 개념으로 탐색을 확장하므로, 같은 주제를 다른 용어로 다룬 문헌은 탐색 범위 안에 연결 경로가 없으면 검색 결과에서 누락될 수 있습니다.</sub>

[연구 계획과 전제 의존 관계](plugins/docpin/app/extensions/evidence-obligation-graph.js) · [Evidence 실행](plugins/docpin/app/scripts/pi_evidence_answer.mjs) · [검토와 인용 판정](plugins/docpin/app/extensions/answer-quality.js) · [Quick 문서 조회](plugins/docpin/app/extensions/quick-reader.js) · [History 원문 탐색](plugins/docpin/app/extensions/history-mode.js)

## 성능 평가

Evidence와 History의 운영 기록 1,031건(서로 다른 질문 문구 477개) 가운데, 답변 작성에 사용된 문서 버전과 인용을 대조할 수 있는 답변은 243건입니다. 그중 **99.6%(242건)**에서 모든 문서 인용을 원문 구절과 페이지까지 추적할 수 있었습니다.

이 242건에서 서로 다른 질문 36개를 골라 인용을 하나씩 해당 진술과 대조했습니다. 원문 **13곳(36.1%)**은 답변의 진술을 직접 뒷받침했고, **20곳(55.6%)**은 계산에 쓰인 값이나 추론에 필요한 전제를 제공했습니다. 같은 표본에서 수치 결과를 재계산한 5건 중 4건은 답변의 값과 일치했습니다. [평가 범위와 개별 판정](docs/evaluation/citation-audit.ko.md)

아래 두 사례는 논문이 생략한 계산을 유도한 답변과, 같은 가정 아래 두 연구에서 각각 어디까지 인과 방향을 식별할 수 있는지 비교한 답변입니다.

<table>
  <thead>
    <tr>
      <th width="50%" align="left" valign="top">Evidence · 주기 도중에 멈춰도 평균 손실 차이가 남는가?</th>
      <th width="50%" align="left" valign="top">History · 두 연구에서 인과 방향을 어디까지 식별할 수 있는가?</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/evidence-focus.png"><img src="docs/evaluation/images/evidence-focus.png" width="100%" alt="① 논문의 세 단계 손실 하한, ② 답변의 잔여 한두 단계 계산, ③ C=2에서의 판정 한계"></a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/images/history-focus.png"><img src="docs/evaluation/images/history-focus.png" width="100%" alt="History에 표시된 Neal의 원문 구절(①), Runge의 식별 결과(②), Neal의 식별 한계(③)"></a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>① 원문의 하한</strong> 한 주기(세 단계) 동안 Adam과 최선의 고정 선택 간 누적 손실 차이는 2C−4 이상입니다. C는 첫 단계의 손실 계수입니다.</td>
      <td width="50%" align="left" valign="top"><strong>① 공통 전제</strong> 두 문헌 모두 인과 Markov 조건과 충실성 가정 아래 관측된 독립성으로 인과 구조를 추론합니다.</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>② 답변이 유도한 값</strong> 마지막에 한 단계가 남으면 손실 차이는 2C, 두 단계가 남으면 2C−2보다 큽니다. 두 결과 모두 검산과 일치합니다.</td>
      <td width="50%" align="left" valign="top"><strong>② Runge의 식별 결과</strong> 재실행 답변은 숨은 교란이 없다는 전제에서 독립성과 시간 순서로 양 끝 변수의 직접 연결을 배제하고, 두 화살표가 가운데로 모이는 구조를 식별했습니다. <a href="docs/evaluation/images/runge-focus.png">Box 2 원문과 답변</a></td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><strong>③ 결론의 범위</strong> C&gt;2이면 장기 평균 손실 차이의 하한은 양수입니다. C=2에서는 이 하한만으로 수렴 여부를 정할 수 없습니다.</td>
      <td width="50%" align="left" valign="top"><strong>③ Neal의 식별 한계</strong> 사슬 구조와 공통 원인 구조는 같은 조건부 독립성을 보이므로 그 정보만으로 둘을 구별할 수 없다는 답변이 그림 11.2와 일치합니다.</td>
    </tr>
    <tr>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.ko.md#evidence">증명 발췌본(10·11쪽) 재실행과 검산</a> · <a href="docs/evaluation/images/evidence.png">전체 화면</a></td>
      <td width="50%" align="left" valign="top"><a href="docs/evaluation/research-cases.ko.md#history">두 문헌의 원문 대조와 재실행</a> · <a href="docs/evaluation/images/history.png">전체 화면</a></td>
    </tr>
  </tbody>
</table>

> <sub>두 사례는 DocPin 0.1.43과 GPT‑6 Luna에서 실행했습니다. [실행 환경](docs/evaluation/research-cases.ko.md#run-conditions) · [사례별 판정 근거](docs/evaluation/research-cases.ko.md#assessment-criteria) · [GPT‑5.5 작성·검토 시간 측정](docs/evaluation/writing-time.ko.md)</sub>

## FAQ

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="질문"> **기존 OpenAI 계정으로 사용할 수 있나요? API 키도 필요한가요?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="답변"> Codex 모델을 이용할 수 있는 OpenAI 계정을 Pi에 연결하면 별도 API 키 없이 사용할 수 있습니다. 모델 사용량에는 연결한 계정의 한도가 적용되며, 사용할 모델은 **Model settings**에서 선택하고 연결을 확인할 수 있습니다.

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="질문"> **첫 PDF를 열었는데 Quick만 보입니다. Evidence와 History는 언제 사용할 수 있나요?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="답변"> Evidence는 PDF의 본문과 도표 분석이 끝나면 사용할 수 있습니다. History는 현재 연구에서 추출한 개념과 관계가 독립 검토를 거쳐 지식 그래프에 등록되면 열립니다.

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="질문"> **주제가 다른 연구의 문헌과 지식 그래프를 따로 관리할 수 있나요?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="답변"> **Research Vault → New research**를 선택하면 현재 연구를 보존하고 빈 연구 공간을 엽니다. 이전 연구를 다시 열면 그때의 문헌과 지식 그래프에서 작업을 이어갈 수 있습니다.

<img src="docs/images/badges/faq-q.png" width="22" height="22" alt="질문"> **다른 컴퓨터에서 같은 계정으로 로그인하면 연구 기록도 이어지나요?**<br />
<img src="docs/images/badges/faq-a.png" width="22" height="22" alt="답변"> 연구 기록은 기기에 저장됩니다. **Research Vault**에서 연구를 `.docpin` 파일로 내보내고 다른 컴퓨터의 DocPin에서 **Import**로 가져오세요. 모델을 사용하려면 그 컴퓨터에서도 계정을 연결해야 합니다.

## 이용 조건

[**DocPin Source-Available License 1.1**](docs/license.ko.md)은 개인 사용과 연구, 기업 등 조직의 내부 업무를 위한 사용·수정을 허용합니다. 공식 배포본은 수정 없이 외부에 무료 웹 서비스로 제공할 수 있습니다. 수정본을 무료로 호스팅하거나 별도 사본을 조직 외부에 배포하려면 사전에 서면 허가를 받아야 합니다. 원본·수정본의 판매와 외부 이용자에게 요금을 받는 호스팅은 금지합니다. 전체 이용 조건은 [v0.1.50에 동봉된 라이선스](https://github.com/jlee-ax/docpin/blob/v0.1.50/LICENSE)에서 확인하세요.

오류는 [GitHub 이슈](https://github.com/jlee-ax/docpin/issues)로 제보하고, 코드와 문서 변경은 포크에서 풀 리퀘스트(PR)로 제안할 수 있습니다. 기여자는 저작권을 보유하며, PR 양식에서 GitHub 공식 릴리스와 플러그인 마켓 배포에 동의합니다. `main` 병합은 관리자가 결정합니다.

### 주요 외부 구성 요소

> **플러그인에 포함**<br>
> [PDF.js](https://mozilla.github.io/pdf.js/)는 브라우저에 PDF 원문을 표시하고, [KaTeX](https://katex.org/)는 답변의 수식을 조판합니다.
>
> **설치 중 다운로드**<br>
> [Pi](https://pi.dev/)는 연결한 OpenAI 계정으로 선택한 모델을 호출합니다. [Docling Serve](https://github.com/docling-project/docling-serve)는 문헌에서 본문과 표를 추출하고, [SearXNG](https://docs.searxng.org/)는 외부 자료를 검색합니다.

각 구성 요소에는 해당 프로젝트의 라이선스가 적용됩니다. 자세한 내용은 [외부 구성 요소 고지](THIRD_PARTY_NOTICES.ko.md)에서 확인할 수 있습니다.
