# DocPin 설치

<p align="center"><a href="../README.ko.md">DocPin</a> · <a href="INSTALL.md" lang="en">English</a> · <strong>한국어</strong> · <a href="INSTALL.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="INSTALL.ja.md" lang="ja">日本語</a></p>

Codex에 플러그인을 추가한 뒤 setup을 한 번 요청하면 전용 Python·Node·Pi와 로컬 앱을 준비합니다. 모델 계정은 DocPin이 열린 뒤 연결합니다.

## 시작 전 준비

| 항목 | 필요한 환경 |
| --- | --- |
| 컴퓨터 | Apple Silicon Mac 또는 Windows x64 |
| Codex | 플러그인을 지원하는 데스크톱 앱, 현재 OS 사용자로 로그인 |
| Docker | 로컬 Linux 엔진을 재사용합니다. Docker가 없으면 setup이 공식 Docker Desktop 설치를 제안합니다. Windows에서는 WSL 2를 사용합니다. |
| 자원 | 권장 RAM 16 GiB, Docker 사용 가능 약 8 GiB, Docker 설치 후 여유 공간 10 GiB. 연구 공간은 별도 |
| 모델 계정 | 모델 이용이 가능한 OpenAI 계정. DocPin에서의 연결은 Codex 로그인과 별도 |

첫 설치에서는 런타임과 컨테이너 이미지를 내려받습니다. GitHub, 공식 런타임 배포처,
npm, 컨테이너 저장소에 연결할 수 있어야 합니다. 앱 사용 시에는 모델 제공자와 요청한
자료 사이트에도 연결합니다. 모델 크레딧은 포함되지 않으며 계정의 이용 조건과 한도가 적용됩니다.

Intel Mac, Windows ARM, 원격 Docker, 다중 사용자·공개 서버 호스팅은 이번 버전의
지원 범위가 아닙니다. 비공개 문서를 사용하기 전 [데이터 처리 범위](../PRIVACY.ko.md)를 확인하세요.

## 1. 플러그인 등록과 setup

**이미 설치했다면** 새 태그를 덧붙이지 말고 [안정 채널 전환 안내](MANAGEMENT.ko.md)를 따르세요. 아래 등록 명령은 처음 설치할 때 사용합니다.

아래 명령을 Codex CLI에서 실행해 DocPin [v0.1.50](https://github.com/jlee-ax/docpin/releases/tag/v0.1.50)을 등록하세요.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.50
codex plugin add docpin@docpin
```

Windows에서는 기본 설치 폴더를 사용하거나 경로가 짧은 폴더를 선택하세요.

Codex에 <strong>“DocPin의 setup을 실행해 주세요”</strong>라고 요청하세요. Mac에서는 Codex 대화에서 진행합니다. Windows에서는 Codex가 안내한 폴더를 탐색기에서 열고 **DocPin Setup.cmd**를 실행하세요.

설치기는 기존 Docker Desktop이 정지해 있으면 시작합니다. Docker가 없으면 먼저 설치 여부를 묻고, 승인하면 서명을 확인한 공식 설치 프로그램을 실행합니다. 운영체제 권한과 Docker 약관은 표시된 창에서 확인하세요. Windows에서 WSL 2 활성화를 위해 재부팅하면 설치를 시작한 **같은 Windows 계정**으로 로그인하세요. 승인한 설치가 자동 재개됩니다. Ubuntu 같은 Linux 배포판을 따로 설치할 필요는 없습니다.

로컬 엔진과 Compose가 준비되면 setup이 지정된 버전의 문서 분석·검색 이미지를 내려받습니다. 두 서비스가 준비되고 DocPin이 응답하면 로컬 주소가 열립니다.

**확인할 결과:** 사용한 설치 위치와 검증된 로컬 주소가 안내되고 앱이 열립니다.
기본 주소는 `http://127.0.0.1:8765`이며, 다른 포트를 선택했다면 안내된 주소를 사용하세요.

<details>
<summary>이미 DocPin이나 “DocPin Local” 시험 설치가 있다면</summary>

Setup은 기록된 설치 ID와 위치를 확인해 기존 앱을 재사용합니다. Setup을 동시에 두 번
실행하지 마세요. 이전 비공개 시험의 `DocPin Local`은 공개 소스와 별개입니다.
전환할 때는 이전 Codex 플러그인 항목만 제거하고, 앱이나 연구 폴더는 지우지 마세요.
여러 설치가 발견되면 계속 사용할 설치를 선택합니다. [관리와 데이터 보존](MANAGEMENT.ko.md)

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
| Docker 설치 동의 또는 시작 대기 | 설치하려면 승인하고 Docker 창의 안내를 따르세요. 엔진이 응답하면 진행 중인 setup이 계속됩니다. |
| Windows에서 WSL 2 승인·재부팅 요청 | Windows 기능 변경을 승인하고 재부팅한 뒤 같은 계정으로 로그인하세요. 첫 설치 요청이 이어집니다. |
| Docker 제거 후에도 불완전한 설치로 표시됨 | Windows의 사용자별 Docker 폴더에 제거 파일이 남을 수 있습니다. 설치·제거 상태를 먼저 확인하세요. DocPin은 출처가 불분명한 잔여 파일을 보존합니다. |
| 포트를 이미 사용 중임 | 사용하지 않는 포트를 선택하세요. 다른 프로그램을 강제 종료하지 마세요. |
| 설치 폴더에 다른 파일이 있음 | 해당 파일을 보존하고 별도 앱 폴더를 선택하세요. |
| 플러그인은 설치됐지만 앱이 열리지 않음 | 플러그인의 setup 스킬을 실행하세요. 플러그인 등록과 앱 실행은 별도입니다. |

Setup은 공유 Docker를 임의 갱신하거나 다른 앱의 컨테이너를 종료하지 않습니다.
계정·문서 로딩·모델 관련 문제는 [문제 해결 안내](TROUBLESHOOTING.ko.md)를 참고하세요.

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

`<PLUGIN_ROOT>`를 그대로 붙여넣거나 캐시 버전을 추측하지 마세요. 설치된 setup 스킬의
실제 경로를 사용해야 합니다. PowerShell 실행 정책 변경은 해당 프로세스에만 적용됩니다.

</details>

<details>
<summary>릴리스 ZIP을 직접 내려받았다면</summary>

릴리스의 **Assets**에서 소스 코드 압축 파일이 아닌 [docpin-0.1.50.zip](https://github.com/jlee-ax/docpin/releases/download/v0.1.50/docpin-0.1.50.zip)을 내려받으세요. 운영체제에 맞는 명령을 실행하고 결과를 [v0.1.50의 공식 SHA-256](https://github.com/jlee-ax/docpin/blob/v0.1.50/docs/INSTALL.ko.md?plain=1#L140) 또는 아래 체크섬 파일과 대조하세요.

[체크섬 파일](https://github.com/jlee-ax/docpin/releases/download/v0.1.50/docpin-0.1.50.zip.sha256) · [배포 파일 목록](https://github.com/jlee-ax/docpin/blob/v0.1.50/release-inventory.json) · [DocPin Source-Available License 1.1](https://github.com/jlee-ax/docpin/blob/v0.1.50/LICENSE)

```sh
# macOS
shasum -a 256 docpin-0.1.50.zip
```

```powershell
# Windows
Get-FileHash .\docpin-0.1.50.zip -Algorithm SHA256
```

값이 다르면 설치하지 마세요. 체크섬은 파일의 무결성을 확인하는 값으로, 배포자의 신원을 증명하지는 않습니다.

</details>

<details>
<summary>개발자용 · 로컬 빌드 확인</summary>

아래 SHA-256은 이 소스에서 `tools/build_release.py`로 만든 ZIP에만 해당합니다. GitHub 릴리스는 위의 공식 체크섬으로 확인하세요.

`81244d2d951d060a6cc755703668cbd65a55c7fd70e6b56e6ac100018fb5d3f6`

</details>

**설치 이후:** [업데이트·종료·제거·재설치](MANAGEMENT.ko.md).
앱 코드 제거는 연구 데이터 삭제가 아닙니다.
