# Security Policy

Freefall for Windows can capture desktop content, interact with applications, use Windows accessibility APIs, automate selected Office operations, and invoke a locally authenticated Codex CLI. Treat the software as experimental and review its scope and actions.

## Reporting a vulnerability

Do not open a public issue for an unpatched vulnerability or include secrets, private documents, screenshots, customer data, or internal company information. Use GitHub's private vulnerability reporting for this repository if it is enabled. If private reporting is unavailable, contact the repository owner through GitHub and provide only the minimum information needed to establish secure contact. Do not publish exploit details until a fix or coordinated disclosure plan is agreed.

Include the affected version or commit, Windows and Office versions, a concise impact description, and safe reproduction steps. Redact personal paths, usernames, tokens, document content, and organization details.

## Maintainer review

External pull request code is untrusted. Review changes before running them. Never automatically execute or merge external contribution code. If execution is necessary, use an isolated disposable environment without credentials, personal files, production access, or signing secrets.

Review network behavior, authentication and process environments, filesystem access, screen capture and frame mapping, process launching, keyboard and mouse input, COM document access, dependency and workflow changes, and every change to authorization or safety controls.

## Supported security surface

The repository includes CI, CodeQL analysis, dependency auditing, pinned workflow actions, and Dependabot update configuration. Their presence does not guarantee that every alerting feature or repository-level protection is enabled. Report a security concern privately and avoid including sensitive data in public reports.
