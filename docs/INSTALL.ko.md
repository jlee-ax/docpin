# DocPin 설치

[소개](../README.ko.md) · [English](INSTALL.md) · [업데이트·관리](MANAGEMENT.md)

## 준비 조건

- Apple Silicon Mac 또는 Windows x64, 플러그인을 지원하는 Codex 데스크톱.
- 실행 중인 로컬 Linux Docker 엔진. Windows는 Docker Desktop의 WSL2/Linux 모드.
- 권장 RAM 16 GiB, Docker 사용 가능 약 8 GiB, Docker 설치 후 여유 공간 10 GiB.
- DocPin에서 연결 가능한 OpenAI 계정. 제공자의 이용 조건과 한도가 적용됩니다.
- GitHub·공식 런타임 배포처·npm·컨테이너 저장소에 대한 인터넷 연결.

시스템 Python·Node를 별도로 설치할 필요는 없습니다. Intel Mac, Windows ARM,
원격 Docker, 다중 사용자·공개 서버 운용은 지원 범위가 아닙니다.

## 1. Codex에서 설치 요청

> https://github.com/jlee-ax/docpin 의 v0.1.21 태그에서 DocPin 플러그인 소스를 등록하고 설치한 뒤 setup을 진행해 주세요. 기존 설치·연구·계정은 보존하세요.

CLI를 이용할 경우:

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.21
codex plugin add docpin@docpin
```

소스·플러그인 이름은 **DocPin**입니다. 공식 디렉터리가 아닌 GitHub 소스입니다.
목록이 갱신되지 않으면 진행 중인 작업을 마친 뒤 Codex를 다시 열어 확인하세요.

이전 비공개 시험의 `DocPin Local`은 별도 소스입니다. 공개 소스로 전환할 때는 필요에 따라
이전 플러그인 항목만 제거하세요. 앱·연구 폴더를 지우거나 setup을 동시에 두 번 실행하지
마세요. 관리기가 기존 설치 ID와 위치를 확인해 재사용합니다.

## 2. Setup 진행

플러그인의 **setup**을 실행하거나 Codex에 DocPin 준비·실행을 요청하세요.
설치본·다운로드 해시 확인, 전용 Python 3.14.10·Node 24.22.2·Pi 0.87.1 준비,
Docker 확인, 고정 파서·검색 이미지 준비, 앱 설치·실행으로 이어집니다.
기존에 승인한 호환 Pi 0.87.x와 사용자 설정은 유지합니다.

Docker가 없거나 꺼져 있으면 공식 설치·기동을 먼저 완료해야 합니다.
약관·OS 권한·WSL 준비·재부팅은 사용자의 확인이 필요합니다. 공유 Docker의 임의 갱신이나
다른 컨테이너 종료는 하지 않습니다. 준비 후 같은 setup 요청으로 이어가세요.

관리기가 반환한 실제 로컬 주소를 엽니다. 기본은 `http://127.0.0.1:8765`이지만,
포트 충돌 시 사용자가 선택한 다른 포트를 사용합니다. 다른 프로그램을 강제 종료하지 마세요.

## 3. 인증하고 문서 열기

DocPin에서 Pi/OpenAI 인증이 필요하면 공식 OpenAI 페이지에서 완료합니다.
**Codex 로그인과 별개이며 암호·토큰을 채팅에 입력하지 않습니다.** 신규 기본값은
밝은 화면과 GPT-6 Luna입니다. 저장된 설정은 업데이트로 덮어쓰지 않습니다.
계정에서 모델을 사용할 수 없다면 Model settings에서 이용 가능한 모델을 선택하고 연결
검사 후 저장하세요. 자동으로 다른 모델을 선택하지 않습니다.

PDF URL 또는 업로드로 문서를 엽니다. 파서가 Evidence를 준비하는 동안 Quick을 사용할 수
있습니다. History는 검토된 지식이 누적된 뒤 활성화됩니다.
[데이터 처리 범위](../PRIVACY.md)를 읽은 후 문서를 사용하세요.

## 위치와 보존

기본 위치는 Mac의 `~/Library/Application Support/DocPin`, Windows의
`%LOCALAPPDATA%\DocPin`입니다. 전용 런타임은 앱 폴더 옆에 둡니다.
설치 위치·포트는 기록하며 다음 대화에서도 같은 설치를 확인해 재사용합니다.
설치가 여러 개이거나 위치가 사라졌으면 선택이 필요하며 새 설치를 임의 생성하지 않습니다.

릴리스에는 ZIP·SHA256·파일 목록이 함께 있습니다. ZIP은 플러그인 패키지이지 서명된
네이티브 설치 프로그램이 아닙니다. 일반 설치는 GitHub 등록 경로를 권장합니다.
직접 다운로드한 파일은 공식 릴리스의 SHA256과 대조하세요.

앱 제거는 연구 삭제가 아닙니다. [관리·보존](MANAGEMENT.md),
[문제 해결](TROUBLESHOOTING.md)을 참고하세요.
