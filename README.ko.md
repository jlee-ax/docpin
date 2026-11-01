<p align="center"><img src="plugins/docpin/assets/docpin-brand.png" width="88" alt="DocPin"></p>

# DocPin

**논문을 읽고, 근거를 확인하고, 지식을 연결하세요.**

DocPin은 Codex 데스크톱 플러그인으로 설치·관리하는 PDF 연구 앱입니다.
문서와 대화를 나란히 두고, 인용의 원문을 확인하며, 여러 논문에서 얻은 지식을
하나의 연구 히스토리로 이어갈 수 있습니다.

[시작하기](#시작하기) · [English](README.md) · [릴리스](https://github.com/jlee-ax/docpin/releases) · [설치 안내](docs/INSTALL.ko.md)

![문서를 열기 전 DocPin의 밝은 PDF·대화 작업 화면](docs/images/workspace.png)

*실제 첫 실행 화면입니다. 다운로드에 사용자의 문서나 대화는 포함되지 않습니다.*

## 읽기에서 연구까지

| 모드 | 적합한 작업 | 특징 |
| --- | --- | --- |
| **Quick** | 읽는 중 질문, 구문 찾기, 이동·하이라이트 | Evidence의 독립 검토 과정을 거치지 않는 가벼운 문서 작업 |
| **Evidence** | 근거를 확인해야 하는 질문과 깊이 있는 설명 | 정확한 원문 근거, 독립 검토, 인용 미리보기, 허용된 외부자료 조사 |
| **History** | 누적된 연구에서 개념·결과·관계 연결 | 지식 그래프로 탐색하고, 실제 원문 근거를 다시 가져와 답변 |

- **원문과 함께 읽기:** 인용에 커서를 올려 미리 보고, 클릭하면 문서 위치로 이동합니다. 수식은 앱 안에서 렌더링합니다.
- **진행 과정 확인:** Activity에서 탐색·작성·수정·검토와 남은 확인 사항을 구분합니다.
- **연구 이어가기:** 검토된 지식이 History에 쌓입니다. Research Vault로 연구를 저장·전환·내보낼 수 있습니다.
- **다음 질문으로 확장:** 필요한 경우 추가 연구 질문을 제안합니다. 모든 답변에 기계적으로 붙이지 않습니다.

근거 추적과 검토가 모든 해석·인용의 정확성을 보증하지는 않습니다.
중요한 결론은 연결된 원문과 함께 확인하세요.

## 시작하기

**지원 환경:** Apple Silicon Mac, Windows x64. 플러그인을 지원하는 Codex 데스크톱,
로컬 Linux Docker 엔진, DocPin에서 연결할 수 있는 OpenAI 계정이 필요합니다.
Windows는 Docker Desktop의 WSL2/Linux 컨테이너를 사용합니다.

권장 사양은 **RAM 16 GiB**, **Docker 사용 가능 메모리 약 8 GiB**,
**Docker 설치 후 여유 공간 10 GiB**입니다. 연구 자료를 위한 공간은 별도입니다.

Codex에서 다음과 같이 요청하세요.

> https://github.com/jlee-ax/docpin 의 v0.1.21 태그에서 DocPin 플러그인 소스를 등록하고 설치한 뒤 setup을 진행해 주세요. 기존 설치와 연구 데이터는 보존하세요.

Codex CLI를 사용하는 경우 등록·플러그인 설치 명령은 다음과 같습니다.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

그다음 Codex에서 **DocPin setup**을 실행합니다. 전용 Python·Node·Pi 런타임 준비,
Docker 확인, 고정된 파서·검색 이미지 준비, 로컬 앱 실행을 이어갑니다.
Docker 설치·약관·OS 권한과 OpenAI 인증은 사용자가 확인해야 합니다.
기존 시스템 Python·Node는 바꾸지 않습니다.

PDF URL 또는 업로드로 문서를 열고 질문하세요. History는 검토된 지식이 추가된 뒤
사용할 수 있습니다. PDF를 열자마자 준비되는 기능은 아닙니다.

[설치·최초 실행 상세 안내 →](docs/INSTALL.ko.md)

## 데이터와 비용

연구 파일과 저장 상태는 내 컴퓨터에 보관합니다. 다만 **추론까지 모두 로컬에서
이루어지는 것은 아닙니다.** 질문·문서 일부·확인한 이미지가 Pi를 통해 선택한 OpenAI
모델로 전달될 수 있으며, 백그라운드 연구 처리도 포함됩니다. 외부 연구는 검색 제공자와
원문 사이트에 연결합니다.

Codex 로그인과 DocPin의 Pi/OpenAI 인증은 별도입니다. 계정의 사용 조건·한도가 적용되며
모델 크레딧을 제공하거나 특정 모델의 이용 가능성을 보장하지 않습니다.
기본 경로에서 별도의 제공자 API 키를 직접 입력할 필요는 없습니다.

[개인정보·데이터 처리](PRIVACY.md) · [보안 제보](SECURITY.md)

## 설치 이후

플러그인 갱신과 앱 업데이트는 별개입니다. 앱 관리기는 설치 위치·포트·연구·설정·계정을
보존합니다. 플러그인만 지워도 실행 중인 앱이 자동 종료되지는 않으며, 앱 코드를 지워도
연구는 자동 삭제되지 않습니다.

[업데이트·제거·재설치](docs/MANAGEMENT.md) · [문제 해결](docs/TROUBLESHOOTING.md)

## 공개 범위

첫 GitHub 공개 버전은 **0.1.21**입니다. 검증한 0.1.20 실행 코드를 유지하면서 공개 문서,
고지, 플러그인 메타데이터를 정리했습니다. 답변 생성·검토 정책·연구 저장 코드는 동일합니다.
Intel Mac, Windows ARM, 원격 Docker, 다중 사용자 호스팅은 지원 범위가 아닙니다.

공식 플러그인 디렉터리에는 아직 등록되지 않았습니다. 지금은 GitHub에서 설치합니다.
[검증 범위와 알려진 한계](docs/VALIDATION.md), [변경 이력](CHANGELOG.md)을 확인하세요.

## 문의와 이용 조건

일반 문의는 [GitHub Issues](https://github.com/jlee-ax/docpin/issues), 보안 취약점은
[비공개 제보](https://github.com/jlee-ax/docpin/security/advisories/new)를 이용하세요.
계정 파일·토큰·비공개 문서·연구 내보내기·전체 로그는 공개하지 마세요.

**오픈소스 라이선스가 아닌 소스 공개 방식**입니다. 개인·연구·조직 내부 설치·사용 및
내부 수정을 허용합니다. GitHub 내 보기·포크 등 명시된 예외를 제외한 외부 재배포,
재판매, 제삼자 대상 호스팅은 별도 허락이 필요합니다. 제삼자 구성요소에는 각각의
라이선스가 적용됩니다.

[이용 조건](LICENSE) · [제삼자 고지](THIRD_PARTY_NOTICES.md)
