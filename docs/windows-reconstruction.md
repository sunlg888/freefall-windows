# Windows 재구성 기록

## Phase 0
원본 태그 e927745, 공통 기반 4ddb9ab, 개발본 보존 브랜치 codex/windows-before-reconstruction (9a7f8fd). build/backup-before-reconstruction에 source.zip, unstaged.patch, settings.json, windows-patched 전체 복사본이 있다. MSI 및 Codex 설정은 건드리지 않는다.

## Phase 1
4ddb9ab의 server/session.py, dispatch.py, config.py를 복원했다. macOS AppState.openSession, ClientSession.sendText, Executor.open, OpenTarget.resolve가 기준이다. Launcher의 라우터, 검색기, 명령별 CLI와 문맥 복제를 제거했다. Windows Settings가 chatgpt:모델ID와 effort를 공급한다. 기존 네이티브 ACL, account/read, 모델 검증, 제한된 재시도, 마이크 전사, Brain/소유자 인증과 동적 포트를 유지한다. 다른 플랫폼의 기본 모델 선택은 원본을 따른다. 이 중간 커밋은 아직 UI가 연결되지 않은 단계다.
