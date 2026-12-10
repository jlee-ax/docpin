# 관리·업데이트·제거

<p align="center"><a href="../README.ko.md">DocPin</a> · <a href="MANAGEMENT.md" lang="en">English</a> · <strong>한국어</strong> · <a href="MANAGEMENT.zh-CN.md" lang="zh-CN">简体中文</a> · <a href="MANAGEMENT.ja.md" lang="ja">日本語</a></p>

Codex에 **DocPin manage**로 원하는 작업을 요청하고 기존 설치를 먼저 확인하세요. 관리 오류를 개발 스크립트나 수동 Docker·npm 명령으로 우회하지 마세요.

| 요청 | 동작 |
| --- | --- |
| Status / doctor | 설치·호환성을 확인합니다. 모델 질의 없음. |
| Open DocPin | 저장한 포트와 기존 설치를 사용해 열거나 재사용합니다. |
| Stop | 진행 중인 연구·계정 작업이 끝나면 안전하게 종료합니다. 그 전에 취소하려면 명시적으로 승인해야 합니다. |
| Update | 새 릴리스로 전환하고 실행 중이었다면 재시작합니다. 시작 실패 시 보존된 호환 릴리스로 복구합니다. |
| Remove app | 코드만 제거하고 연구·계정·설정·전용 런타임·독립 제어기를 보존합니다. |
| Reinstall | 원래 홈과 데이터를 재사용합니다. |

## 태그를 지정해 업데이트하기

변경 이력과 지원 범위를 확인하고 필요하면 Research Vault에서 백업하세요. 내보낸 파일은 비공개 자료입니다. 검증한 새 태그로 GitHub 마켓플레이스 등록과 플러그인을 갱신한 뒤 Codex가 사용할 버전을 확인하세요. 새 플러그인에 **기존 앱을 업데이트**하도록 요청하면 홈·포트·데이터를 보존합니다. 플러그인 등록 갱신만으로 앱이 바뀌지는 않습니다. 반환된 버전과 상태를 확인하고, 경로 미확인·작업 중 오류를 피해 두 번째 설치를 만들지 마세요.

다음은 0.1.43 태그를 지정한 예입니다. 설치할 버전의 태그는 해당 [설치 안내](INSTALL.ko.md)를 확인하세요.

```sh
codex plugin marketplace add https://github.com/jlee-ax/docpin --ref v0.1.43
codex plugin add docpin@docpin
```

태그는 후속 버전을 자동으로 추적하지 않습니다. 같은 버전의 공개 태그나 패키지 파일을 교체하지 마세요. 앱 업데이트 때 일시 중단될 수 있습니다. Pi의 앱 내 승인형 업데이트는 별도입니다.

## 사용자 지정 경로

설치·관리 시 설치 ID를 확인하며 명시한 홈이 우선입니다. 기존 홈의 실제 경로를 사용하세요.

```sh
/bin/sh "<PLUGIN_ROOT>/docpin.sh" --home "<EXISTING_APP_HOME>" status
```

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<PLUGIN_ROOT>\docpin.ps1" -DocPinHome "<EXISTING_APP_HOME>" -Action status
```

독립된 홈은 별도 연구 공간입니다. 폴더를 합치거나 계정 파일을 복사하지 말고 Research Vault 내보내기·가져오기로 연구를 옮기세요.

## 제거와 재설치

플러그인을 지우기 전에 앱을 종료·제거하세요. 반환된 `controller_python`과 `controller` 경로를 보관하면 플러그인 캐시 없이도 상태를 확인하거나 종료할 수 있습니다. 플러그인만 제거해도 앱 프로세스는 계속 실행됩니다. 재설치할 때는 원래 홈을 지정하세요. 공유 Docker, 다른 컨테이너, 계정, 전역 패키지 캐시는 제거되지 않으며 자동 OS 서비스나 훅을 설치하지 않습니다.

## 연구·계정 데이터 삭제

현재 연구는 앱에서 명시적으로 삭제하며 충돌하는 작업 중에는 삭제할 수 없습니다. 저장한 캡슐은 Vault에서 개별 삭제하고, 내보내기·백업은 보유한 사본을 따로 지우세요. Pi/OpenAI 승인은 제공자 계정에서 철회합니다. 일반 제거 후 남는 전용 런타임·제어기는 필요한 동안 보존하세요. 공개 이슈에는 연구 내보내기·계정 정보·앱 홈 전체를 첨부하지 마세요. [개인정보](../PRIVACY.ko.md) · [문제 해결](TROUBLESHOOTING.ko.md)
