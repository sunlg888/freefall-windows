# Windows 재구성 기록

## Phase 0
원본 태그 e927745, 공통 기반 4ddb9ab, 개발본 보존 브랜치 codex/windows-before-reconstruction (9a7f8fd). build/backup-before-reconstruction에 source.zip, unstaged.patch, settings.json, windows-patched 전체 복사본이 있다. MSI 및 Codex 설정은 건드리지 않는다.

## Phase 1
4ddb9ab의 server/session.py, dispatch.py, config.py를 복원했다. macOS AppState.openSession, ClientSession.sendText, Executor.open, OpenTarget.resolve가 기준이다. Launcher의 라우터, 검색기, 명령별 CLI와 문맥 복제를 제거했다. Windows Settings가 chatgpt:모델ID와 effort를 공급한다. 기존 네이티브 ACL, account/read, 모델 검증, 제한된 재시도, 마이크 전사, Brain/소유자 인증과 동적 포트를 유지한다. 다른 플랫폼의 기본 모델 선택은 원본을 따른다. 이 중간 커밋은 아직 UI가 연결되지 않은 단계다.

## Phase 2
macOS ClientSession.start/sendText/userStop과 동일하게 하나의 인증된 연결에서 입력과 이벤트를 교환한다. Swift를 Windows에서 실행할 수 없으므로 기존 Rust Client, WGC, UIA, SendInput, 사용자 입력 훅을 재사용한다. 입력 시와 활동 중에만 화면을 보낸다. 대기 중에는 새 프레임을 보내지 않는다. 원본 input.nack으로 중단하고 새 요청에서 입력을 재개한다. task.outcome 지원 클라이언트에만 원본 RunResult.status를 보낸다. FullScreen은 명시적 승인과 인증된 Drive를 확인하고 Private은 바인딩 재활성화까지 검사한다.
NSWorkspace 대체는 Rust win/open.rs에서 App Paths, 시스템 앱, 시작 메뉴, 사용자 폴더를 제한적으로 해석해 ShellExecuteW에 전달한다. 인자 실행과 문서 검색은 없다. 전면 프로세스를 확인하지 못하면 실패를 반환한다. 기존 명령 및 게이트를 거치며 open.app 지원 시에만 Planner에 알린다.
