# Windows 재구성 기록

## Phase 0
원본 태그 e927745, 공통 기반 4ddb9ab, 개발본 보존 브랜치 codex/windows-before-reconstruction (9a7f8fd). build/backup-before-reconstruction에 source.zip, unstaged.patch, settings.json, windows-patched 전체 복사본이 있다. MSI 및 Codex 설정은 건드리지 않는다.

## Phase 1
4ddb9ab의 server/session.py, dispatch.py, config.py를 복원했다. macOS AppState.openSession, ClientSession.sendText, Executor.open, OpenTarget.resolve가 기준이다. Launcher의 라우터, 검색기, 명령별 CLI와 문맥 복제를 제거했다. Windows Settings가 chatgpt:모델ID와 effort를 공급한다. 기존 네이티브 ACL, account/read, 모델 검증, 제한된 재시도, 마이크 전사, Brain/소유자 인증과 동적 포트를 유지한다. 다른 플랫폼의 기본 모델 선택은 원본을 따른다. 이 중간 커밋은 아직 UI가 연결되지 않은 단계다.

## Phase 2
macOS ClientSession.start/sendText/userStop과 동일하게 하나의 인증된 연결에서 입력과 이벤트를 교환한다. Swift를 Windows에서 실행할 수 없으므로 기존 Rust Client, WGC, UIA, SendInput, 사용자 입력 훅을 재사용한다. 입력 시와 활동 중에만 화면을 보낸다. 대기 중에는 새 프레임을 보내지 않는다. 원본 input.nack으로 중단하고 새 요청에서 입력을 재개한다. task.outcome 지원 클라이언트에만 원본 RunResult.status를 보낸다. FullScreen은 명시적 승인과 인증된 Drive를 확인하고 Private은 바인딩 재활성화까지 검사한다.
NSWorkspace 대체는 Rust win/open.rs에서 App Paths, 시스템 앱, 시작 메뉴, 사용자 폴더를 제한적으로 해석해 ShellExecuteW에 전달한다. 인자 실행과 문서 검색은 없다. 전면 프로세스를 확인하지 못하면 실패를 반환한다. 기존 명령 및 게이트를 거치며 open.app 지원 시에만 Planner에 알린다.

## Phase 3
Tk 상단 입력창은 Enter 및 전사 확인 후 동일한 텍스트를 JSON 파이프로 전달한다. 프롬프트 결합, 독립 작업 이력, 검색 엔진은 없다. 입력창은 task.updated, say, label, command 응답을 표시한다. Ctrl+Space는 현재 작업 도중에도 입력창을 호출한다. 첫 Drive 승인 후 모드, 공개 범위나 설정이 바뀌면 연결을 닫고 다음 요청에 새 동의를 받는다. 종료 시 해당 클라이언트와 Brain만 정리한다. 기본 화면 모드는 dry-run이다.

## Phase 4

- Windows에서 raw-dylib 이름의 중복 dll 확장자를 수정했다. 원본 macOS open 안내와 같은 위치에 인증된 Windows 전체 화면 Drive가 open.app을 지원할 때만 앱 열기 안내를 넣었다. 기존 Linux, macOS, Guide 및 일반 터미널 프롬프트 불변 검사를 별도로 실행했다.
- 중단 뒤 Paused 수신까지 새 요청을 보류하고 취소 상태를 구분했다. 입력창은 도구 모음을 피하도록 오른쪽 아래에 배치했다. Windows의 전면 창 정책 때문에 포커스 전환은 보장되지 않는다. 새 창에 한해 PID와 앱을 확인해 전면화를 요청한다. 주 모니터 밖에서 열린 새 창은 캡처 범위로 옮긴다. 기존 창이 범위 밖에 있으면 오류를 반환한다.
- 실제 Windows GUI의 mainloop에 테스트 입력을 넣어 Enter, 화면 캡처, 실제 Codex 구독과 Rust 입력을 검증했다. Drive 초기 동의는 테스트가 승인 또는 거부를 선택했다. 모델 로그에서 requested_model과 reported_model 모두 gpt-6.1-terra, effort low, account chatgpt, images 1을 확인했다.
- s_6930d7523ccf4ef8a4c657fad8ee07b9에서 화면 설명과 색상 질문 후 답변 기억 확인. Excel 기존 창 활성화, PEGASUS 새 로그인 창 확인. s_7cc5b760e4624b70a831c9ca16ae73ae에서 그림판을 열고 웃는 얼굴을 그린 화면 확인. 보조 화면에 메모장 창만 반복 생성되던 문제 수정 후 s_906820b57f4346aa8cb1024542146626에서 Ctrl+N을 명시한 지시로 2026년 12월 18일 및 한글 인사말 확인. 저장하지 않았다.
- Ctrl+Space 포커스, Drive 거부 및 중지 버튼 확인. s_c0f1271950e04bfc9903a3af60c9815a에서 dry-run 중 Esc 두 번 후 같은 연결로 다음 질문에 메모장이라고 답했다.
- s_4058414d98dd4a91ae4fcd21f040c79f에서 그림판 실행, 졸라맨, 밤하늘, 달, 화면 설명까지 동일한 연결이었다. 졸라맨의 선이 분리됐으며 달은 원으로 표현됐다. 밤하늘은 unsupported Windows key del로 중단되어 원본 forwarddelete와 같은 Windows 확장 키 매핑을 추가했다. 전체 장면 재완성은 미확인이다. done은 Planner의 판단이며 그림 품질이나 목표 달성을 보증하지 않는다.
- macOS는 소스 비교만 했다. 음성 실녹음, 개별 위험 작업 승인·거부, Drive 입력 중 전역 비상 중지, Private 및 Background는 최종 실기 검증하지 않았다. MSI 클라이언트 및 chatgpt.py 해시가 기준과 일치했다.

## 복구
Launcher를 닫고 현재 변경 사항을 먼저 보존한다. git switch codex/windows-before-reconstruction 으로 9a7f8fd를 선택한다. build/windows-patched 폴더 이름을 바꿔 보관한 뒤 build/backup-before-reconstruction/windows-patched를 build/windows-patched로 복사한다. 필요할 때만 백업의 settings.json을 사용자 홈의 .freefall/windows-patched/settings.json으로 복원한다. git switch만으로 빌드 파일은 변경되지 않는다. 재구성 브랜치는 codex/windows-reconstruction이다.

최종 release 빌드 후 named_letters_function_and_layout_keys 통과. Freefall-Windows.cmd에서 Freefall for Windows 창과 8767 수신을 확인했다.
