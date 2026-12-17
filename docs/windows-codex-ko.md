# Windows에서 Freefall의 ChatGPT 구독 연결

## 확인한 버전과 원인

- MSI 제품 버전은 `0.2.0`, 번들 Python은 `3.12.16`입니다. 설치본의 `brain\python\Lib\site-packages\freefall\providers\chatgpt.py`는 릴리스 커밋 `e927745`의 파일과 Git blob `261eb5b`가 일치했습니다. [Freefall v0.2.0 릴리스](https://github.com/walidboulanouar/freefall/releases/tag/v0.2.0)
- 비교한 GitHub `main`의 커밋은 `4ddb9ab`으로, 릴리스보다 16커밋 앞서며 프로젝트 버전 표기는 `0.2.0`입니다. 양쪽 소스 모두 `os.getuid()`가 없는 Windows에서 Codex 탐색을 중단했습니다. `main`에는 Provider 예열·취소·재시도 관련 변경이 추가되어 있습니다. [비교한 main 커밋](https://github.com/walidboulanouar/freefall/commit/4ddb9ab5ba59b7576f63ae4d8a7423344bd25bee)
- 일반 사용자 PowerShell에서 `Get-Command codex -All`로 확인한 첫 실행 파일은 `%LOCALAPPDATA%\Programs\OpenAI\Codex\bin\codex.exe`였습니다. `bin` 정션의 실제 대상은 `%USERPROFILE%\.codex\packages\standalone\releases\0.174.0-x86_64-pc-windows-msvc\bin\codex.exe`입니다. 해당 실행 파일의 Authenticode 상태는 `Valid`, 서명자는 `OpenAI OpCo, LLC`였습니다. 그 외 후보는 npm의 `codex.ps1`, `codex.cmd`, 확장자 없는 `codex`, WindowsApps의 별도 `codex.exe`였습니다.

## 실행 경로와 보안 검사

`chatgpt:`와 `codex:`는 같은 Provider를 생성합니다. 명시한 `codex_bin` 또는 `FREEFALL_CODEX_BIN`을 먼저 평가합니다. 자동 탐색은 사용자 설치 위치와 절대 경로 `PATH` 항목에서 `codex.exe`를 찾습니다. Windows에서는 `GetBinaryTypeW`로 네이티브 Win32/Win64 이미지를 식별하며 실행 파일과 상위 디렉터리의 소유자 및 DACL을 검사합니다. 신뢰 기준은 현재 프로세스 사용자와 지정된 Windows 시스템·서비스 관리자 SID입니다. 다른 SID가 파일 내용을 바꾸거나 권한·소유권을 변경하고, 상위 폴더에서 파일을 삭제·교체하거나 실행 파일 옆에 DLL을 생성할 수 있으면 후보를 거부합니다. 조건부 허용 ACE도 쓰기 권한으로 평가하고, `INHERIT_ONLY` ACE는 해당 자식 객체의 실제 DACL에서 검사합니다. [Windows 파일 접근 권한](https://learn.microsoft.com/en-us/windows/win32/fileio/file-security-and-access-rights) · [ACE 상속](https://learn.microsoft.com/en-us/windows/win32/secauthz/ace-inheritance-rules)

NTFS의 디렉터리 정션은 링크 자체와 대상 경로를 각각 검사합니다. 통과하면 대상의 실제 경로로 실행합니다. 다른 리파스 포인트, 네트워크 및 장치 경로, `SUBST` 별칭, 대체 데이터 스트림, NULL DACL, 읽을 수 없는 보안 설명자, npm 래퍼는 실행 후보에서 제외됩니다. Authenticode 서명 상태는 설치 조사에 사용할 수 있으며, 런타임의 판정 기준은 네이티브 이미지와 경로 ACL입니다. [GetBinaryTypeW](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-getbinarytypew) · [QueryDosDeviceW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-querydosdevicew)

Provider는 선택한 실행 파일에 `features list`와 `mcp list --json`을 호출한 뒤 `app-server`의 표준 입출력으로 JSON-RPC를 교환합니다. Windows에서 기존 프로필·임시 디렉터리 변수와 ACL을 통과한 검색 경로만 전달하며, Codex의 `account/read`가 `chatgpt`를 반환해야 추론을 시작합니다. 쉘·플러그인 등 기능을 비활성화하고 앱 서버의 MCP 상태를 확인합니다. 모델은 읽기 전용·승인 금지·임시 스레드에서 `freefall_commands`로 응답하며, 명령은 Freefall의 파서와 안전 게이트를 통과합니다. 인자는 셸 없이 전달하고 입출력은 UTF-8로 처리합니다. 화면 JPEG는 `turn/start`에 데이터 URL로 들어가므로 스크린샷 임시 파일은 필요하지 않습니다. 정상 종료는 stdin을 닫고 대기하며, 응답하지 않는 프로세스는 핸들로 종료합니다. [Codex App Server](https://learn.chatgpt.com/docs/app-server)

## 관리자 권한 없이 실행 및 복구

아래 명령은 이 체크아웃의 패치된 Brain에 MSI 번들 Python과 라이브러리를 사용합니다. `Program Files`에 파일을 복사할 필요가 없습니다. Codex에 로그인한 일반 사용자 PowerShell에서 저장소 루트를 열고 실행합니다.

```powershell
$brainPython = 'C:\Program Files\Freefall\brain\python\python.exe'
$previousPythonPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = (Resolve-Path .\src).Path
    & $brainPython -X utf8 -B -m freefall.cli serve --host 127.0.0.1 --port 8767 --provider chatgpt: --decider local --stt-language ko
} finally {
    $env:PYTHONPATH = $previousPythonPath
}
```

다른 PowerShell에서 화면을 공유할 테스트 창을 열고, 아래의 `notepad`를 해당 프로그램의 실행 파일 이름으로 바꿉니다. `--stt-language ko`는 음성 인식 언어를 지정합니다. 텍스트 검증에서는 요청에도 한국어를 지정합니다.

```powershell
& 'C:\Program Files\Freefall\bin\freefall-windows.exe' --brain ws://127.0.0.1:8767/v1/session --mode dry-run --private notepad --seconds 95 --text '테스트 창의 확인 문구를 읽고 한국어로 알려 주세요.'
```

복구하려면 패치된 Brain을 `Ctrl+C`로 종료하고 기존 설치본의 `C:\Program Files\Freefall\freefall-brain.cmd`로 다시 시작합니다. 설치된 Python 모듈과 클라이언트는 이번 작업에서 수정하지 않았습니다. 검증용으로 복사한 설치본 Provider의 SHA-256은 `C0A21AF671D91E91F2E490F162A725277894E009C57CF2C59ED238CCBCBE296C`입니다. MSI 소스에 반영할 때 필요한 런타임 파일은 `providers/chatgpt.py`에 대한 패치와 새 `providers/_windows_executable.py`입니다. 설치본에는 `pywin32`가 포함되어 있습니다. 직접 교체할 경우 관리자 승인 후 원본 `chatgpt.py`를 먼저 외부에 백업하세요. 복구 시 백업 파일을 돌려놓고 추가한 `_windows_executable.py`를 제거합니다. `main`의 Provider 파일 전체를 0.2.0 설치본에 복사하면 후속 `Delta` 구현에 의존하므로, 릴리스 파일에는 호환성 패치만 적용해야 합니다.

## 테스트

Windows 자동 테스트는 `tests/test_chatgpt_windows.py`에 있습니다. 실제 NTFS ACL과 정션, 쓰기 권한에 따른 거부, 래퍼 및 비정상 경로 거부, 한국어 경로·UTF-8 텍스트, JPEG 전달, API 키 제외, app-server 프로세스 종료를 검증합니다. Python으로 실행한 app-server 스텁을 사용하므로 이 테스트에는 ChatGPT 로그인이 필요하지 않습니다. 최종 패치의 Codex Provider·계정·MSI 관련 테스트 결과는 **73개 통과, 31개 건너뜀**입니다.

전체 Python 회귀 테스트 실행에서는 **4,317개 통과, 90개 건너뜀, 6개 실패**였습니다. 동일한 6개가 수정 전 `main`에서도 실패했습니다. Git의 `sh.exe`를 테스트용 `PATH`에 추가하고 자식 Python의 출력 인코딩을 UTF-8로 지정한 재실행에서는 6개 모두 통과했습니다. macOS와 Linux의 소유권 검사 경로는 기존 구현을 사용합니다. 이번 실행 검증은 Windows에서 진행했습니다.

별도의 실화면 검증에서는 설치본과 해시가 일치하는 원본 사본에 Windows 패치만 적용했습니다. 설치된 0.2.0 Brain의 나머지 모듈과 MSI 클라이언트는 그대로 사용했습니다. `127.0.0.1:8767`, `chatgpt:`, `local`, `ko`, `dry-run` 구성에서 전용 테스트 창의 JPEG 한 장(`698×488`, `16,772`바이트)이 Codex CLI `0.174.0`에 전달됐습니다. CLI 자식 환경에 API 키가 없었고 `account/read`는 `chatgpt`를 반환했습니다. 모델은 화면에서 `ORBIT 8316`을 읽어 한국어로 완료를 보고했고, Windows 클라이언트와 app-server가 종료 코드 `0`으로 끝났습니다. 앞선 실화면 검증에서는 간헐적으로 90초 추론 시간 초과가 발생했습니다.
