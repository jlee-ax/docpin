# DocPin 설치

[DocPin](../README.ko.md) / 설치 안내 · [English](INSTALL.md)

Codex에 플러그인을 추가하고, setup으로 로컬 앱을 준비한 뒤 모델 계정을 연결합니다.
저장소를 복제하거나 시스템 Python·Node를 직접 설치할 필요는 없습니다.

## 시작 전 준비

| 항목 | 필요한 환경 |
| --- | --- |
| 컴퓨터 | Apple Silicon Mac 또는 Windows x64 |
| Codex | 플러그인을 지원하는 데스크톱 앱, 현재 OS 사용자로 로그인 |
| Docker | 실행 중인 로컬 Linux 엔진. Windows는 Docker Desktop의 WSL2/Linux 컨테이너 |
| 자원 | 권장 RAM 16 GiB, Docker 사용 가능 약 8 GiB, Docker 설치 후 여유 공간 10 GiB. 연구 공간은 별도 |
| 모델 계정 | 모델 이용이 가능한 OpenAI 계정. DocPin에서의 연결은 Codex 로그인과 별도 |

첫 설치에서는 런타임과 컨테이너 이미지를 내려받습니다. GitHub, 공식 런타임 배포처,
npm, 컨테이너 저장소에 연결할 수 있어야 합니다. 앱 사용 시에는 모델 제공자와 요청한
자료 사이트에도 연결합니다. 모델 크레딧은 포함되지 않으며 계정의 이용 조건과 한도가 적용됩니다.

Intel Mac, Windows ARM, 원격 Docker, 다중 사용자·공개 서버 호스팅은 이번 버전의
지원 범위가 아닙니다. 비공개 문서를 사용하기 전 [데이터 처리 범위](../PRIVACY.md)를 확인하세요.

## 1. 플러그인 추가와 setup

Codex 대화에 다음 내용을 입력하세요.

> https://github.com/jlee-ax/docpin 의 v0.1.21 태그에서 DocPin 플러그인 소스를
> 등록하고 설치한 뒤 setup 스킬을 실행해 주세요. 기존 설치, 연구 데이터와 계정은 보존하세요.

소스와 플러그인 이름은 모두 **DocPin**입니다. GitHub를 통한 설치이며, 공식 플러그인
디렉터리에는 아직 등록되지 않았습니다. Codex가 안내하는 설치·실행 요청을 확인하세요.
플러그인을 추가하는 것만으로 앱이 실행되지는 않습니다.

Setup은 패키지와 다운로드 해시를 확인하고, 전용 런타임을 준비합니다. 이어 Docker를
확인하고 digest로 고정된 파서·검색 이미지를 내려받아 앱을 설치·실행합니다.
시스템 PATH·Python·Node는 바꾸지 않습니다.

**확인할 결과:** 사용한 설치 위치와 검증된 로컬 주소가 안내되고 앱이 열립니다.
기본 주소는 `http://127.0.0.1:8765`이며, 다른 포트를 선택했다면 안내된 주소를 사용하세요.

<details>
<summary>Codex CLI로 설치하기</summary>

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

그다음 Codex에서 **DocPin setup**을 요청하세요. CLI 설치 성공만으로 데스크톱 앱에서
플러그인이 로드됐다고 판단할 수는 없습니다. 목록이 갱신되지 않으면 진행 중인 작업을
끝낸 뒤 Codex를 다시 열어 확인하세요.

</details>

<details>
<summary>이미 DocPin이나 “DocPin Local” 시험 설치가 있다면</summary>

Setup은 기록된 설치 ID와 위치를 확인해 기존 앱을 재사용합니다. Setup을 동시에 두 번
실행하지 마세요. 이전 비공개 시험의 `DocPin Local`은 공개 소스와 별개입니다.
전환할 때는 이전 Codex 플러그인 항목만 제거하고, 앱이나 연구 폴더는 지우지 마세요.
여러 설치가 발견되면 계속 사용할 설치를 선택합니다. [관리와 데이터 보존](MANAGEMENT.md)

</details>

## 2. 모델 계정 연결

DocPin에 인증 안내가 나오면 OpenAI 공식 페이지에서 Pi/OpenAI 연결을 완료하세요.
**Codex 로그인과 DocPin 로그인은 별도입니다.** 암호나 토큰을 대화에 입력하지 마세요.
기본 설치 경로에서는 제공자 API 키가 필요하지 않습니다.

신규 설치는 밝은 화면과 GPT-6 Luna로 시작합니다. 기존 설정은 업데이트 후에도 유지됩니다.
계정에서 선택된 모델을 사용할 수 없다면 **Model settings**에서 이용 가능한 모델을
선택하고 연결 검사를 완료하세요. 다른 모델로 자동 대체하지 않습니다.

**확인할 결과:** 설정을 불러온 뒤 앱에 선택된 모델이 표시됩니다. 계속 “Model settings”만
보인다면 인증이 끝났다고 가정하지 말고, 해당 메뉴에서 연결 상태를 확인하세요.

## 3. 첫 논문 열기

문서 입력창에 PDF URL을 붙여넣거나 PDF 파일을 업로드하세요. HTML 페이지는 활성 문서로
받지 않습니다. 파서가 Evidence를 준비하는 동안 Quick을 사용할 수 있습니다.

**Quick**에서 “주요 실험을 설명하는 문단을 찾아줘”로 시작해 보세요. 준비가 끝나면
**Evidence**로 바꾸어 결과가 보장하는 범위와 필요한 가정을 물을 수 있습니다.
인용에 커서를 올려 근거 카드를 읽고, 클릭해 문서 위치로 이동하세요.

**확인할 결과:** PDF와 대화가 나란히 표시되고, 인용이 포함된 Evidence 답변에서는
근거로 이동할 수 있습니다. History는 검토된 지식이 쌓인 뒤 사용할 수 있으며,
PDF를 열었다는 것만으로 즉시 준비되지는 않습니다.

## 설치가 멈춰 있다면

| 표시된 상황 | 다음 동작 |
| --- | --- |
| Docker가 없거나 꺼져 있음 | 공식 설치를 완료하거나 엔진을 시작한 뒤 같은 setup 요청으로 이어가세요. |
| 약관·OS 권한·Windows WSL 또는 재부팅 안내 | 직접 내용을 확인하세요. DocPin은 약관을 대신 수락하거나 권한을 우회하지 않습니다. |
| 포트를 이미 사용 중임 | 사용하지 않는 포트를 선택하세요. 다른 프로그램을 강제 종료하지 마세요. |
| 설치 폴더에 다른 파일이 있음 | 해당 파일을 보존하고 별도 앱 폴더를 선택하세요. |
| 플러그인은 설치됐지만 앱이 열리지 않음 | DocPin setup을 요청하세요. 플러그인 등록과 앱 실행은 별도입니다. |

Setup은 공유 Docker를 임의 갱신하거나 다른 앱의 컨테이너를 종료하지 않습니다.
계정·문서 로딩·모델 관련 문제는 [문제 해결 안내](TROUBLESHOOTING.md)를 참고하세요.

## 설치 세부 사항

<details>
<summary>런타임 버전, 설치 위치와 포트</summary>

기본 런타임은 Python **3.14.10**, Node **24.22.2**, Pi **0.87.1**입니다.
이미 승인된 호환 Pi **0.87.x** 선택은 보존합니다. 전용 런타임은 선택한 앱 폴더 옆에 둡니다.

| 설정 | 기본값 |
| --- | --- |
| macOS 앱 폴더 | `~/Library/Application Support/DocPin` |
| Windows 앱 폴더 | `%LOCALAPPDATA%\DocPin` |
| 앱 / 파서 / 검색 포트 | `8765` / `5001` / `8888` |

선택한 위치와 포트를 기록하므로 다음 대화에서도 같은 앱을 찾을 수 있습니다.
위치가 사라졌거나 여러 설치가 발견되면 선택을 요청하며 새 설치를 임의 생성하지 않습니다.

</details>

<details>
<summary>문제 해결용 직접 실행 명령</summary>

Setup 스킬은 설치된 플러그인의 실제 경로에서 아래 진입점을 실행합니다.

```sh
# macOS
/bin/sh "<PLUGIN_ROOT>/docpin.sh" setup
```

```powershell
# Windows
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -Action setup
```

`<PLUGIN_ROOT>`를 그대로 붙여넣거나 캐시 버전을 추측하지 마세요. Codex가 설치된
setup 스킬의 실제 경로를 사용하도록 요청하세요. PowerShell 실행 정책 변경은 해당
프로세스에만 적용됩니다.

</details>

<details>
<summary>릴리스 ZIP을 직접 내려받았다면</summary>

일반 설치는 GitHub 플러그인 소스를 사용합니다.
[릴리스 페이지](https://github.com/jlee-ax/docpin/releases/tag/v0.1.21)의 ZIP은 플러그인
패키지이지 서명된 네이티브 OS 설치 프로그램이 아닙니다. SHA256 파일과 파일 목록이 함께 제공됩니다.

```sh
# macOS
shasum -a 256 docpin-0.1.21.zip
```

```powershell
# Windows
Get-FileHash .\docpin-0.1.21.zip -Algorithm SHA256
```

같은 공식 릴리스의 SHA256 값과 대조하세요. 체크섬은 파일 무결성 검사이지 배포자 서명은
아닙니다. 다른 미러 사이트의 값을 기준으로 삼지 마세요.

</details>

**설치 이후:** [업데이트·종료·제거·재설치](MANAGEMENT.md).
앱 코드 제거는 연구 데이터 삭제가 아닙니다.
