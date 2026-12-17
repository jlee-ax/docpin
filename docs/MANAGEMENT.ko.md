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

## GitHub 안정 채널로 업데이트

Git과 Git 마켓플레이스를 지원하는 최신 Codex CLI가 필요합니다. 기존 플러그인에 `channel`이 없다면 처음 한 번만 [설치 안내](INSTALL.ko.md)에 따라 공식 ZIP을 검증하고 새 폴더에 푸세요. 그 폴더가 아래의 `<PLUGIN_ROOT>`입니다. 앱 설치 위치나 Codex 캐시에 덮어쓰지 마세요.

1. 기존 설치를 `stable`로 전환해 달라고 요청하세요(`channel`). DocPin의 Git 등록만 변경하며 실행 앱은 그대로 둡니다. 공개 채널이 준비되지 않았다면 기존 등록을 유지합니다. 사용자 지정·비활성·관리자 지정 등록은 자동 변경하지 않습니다.
2. 업데이트 확인을 요청하세요(`check-update`). Codex 시작 시 플러그인이 먼저 갱신될 수도 있습니다. 설치된 앱과 실제 실행 버전, 대상 릴리스, 라이선스와 ZIP 해시를 확인합니다. 별도 상주 프로그램은 필요 없습니다.
3. 제시된 버전을 승인하면 앱을 전환합니다(`update`). 승인은 15분 동안 한 번만 유효합니다. 대상이 바뀌거나 시간이 지났다면 다시 확인하세요. 진행 중인 연구는 완료한 뒤 다시 요청합니다. 실행 중인 앱은 재시작하고, 중지 상태라면 다음에 열 때 확인합니다.

`stable`에 연결된 0.1.50 이상 앱에서 테마 버튼 옆 **DocPin updates**를 여세요. 기본값은 수동 확인입니다. 알림을 선택하면 새 버전을 자동으로 확인하고 설치 시점은 직접 정합니다. **Automatically update**를 선택해 저장하면 작업이 끝난 뒤 추가 승인 없이 설치합니다. 종료된 앱은 다음 실행 때 확인합니다.

| macOS | Windows PowerShell |
| --- | --- |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" channel` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action channel` |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" check-update` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action check-update` |
| `/bin/sh "<PLUGIN_ROOT>/docpin.sh" update --approve <approval>` | `& "<PLUGIN_ROOT>\docpin.ps1" -Action update -Approve <approval>` |

전환 중 끊겼다면 평소처럼 DocPin을 여세요. 새 앱과 답변 작업자의 기동을 확인하며, 실패하면 이전 호환 버전으로 복구합니다. `status`에서 `activation_pending`이 참이면 아직 전환 완료가 아닙니다. 연구 폴더를 덮어쓰거나, 답변을 강제 취소하거나, 다른 설치를 만들지 마세요. Pi 업데이트는 별도입니다. 이 방식은 공식 마켓 등록 없이 GitHub 공개 릴리스와 기존 Codex 등록을 사용합니다.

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
