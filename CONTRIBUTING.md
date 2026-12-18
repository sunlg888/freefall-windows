# Contributing

Thank you for considering a contribution to Freefall for Windows. The project is an experimental Windows desktop assistant with a Python brain, Rust clients, a shared protocol, and a Windows floating launcher. Contributions should improve Windows desktop and Office workflows while preserving the safety model and the upstream architecture.

## Development environment

For Python development, use Python 3.11 or newer and a virtual environment. Install the project development extras with:

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -e ".[dev]"

For Rust client development, install the pinned Rust toolchain and components documented in the project documentation. The Windows launcher staging script also expects a Freefall Python runtime, such as the one installed by the project MSI:

    .\scripts\build-windows-patched.ps1 -PythonRoot "$env:ProgramFiles\Freefall\brain\python"

The launcher script builds the Windows Rust client and stages the runtime. The command above is documentation only; review the script and its pinned inputs before running it.

## Source structure

- src/freefall contains the Python brain, provider integrations, planning, dispatch, and Windows launcher.
- clients/windows contains Windows capture, accessibility, process targeting, and input backends.
- clients/core and clients/protocol contain shared Rust session and protocol logic.
- protocol contains the shared JSON schema and protocol documentation.
- tests and client test directories contain automated checks and fixtures.
- docs contains platform notes and implementation records.

Follow the existing boundaries. Make protocol changes in the schema first, then update each affected client and the brain. Keep operating-system-specific behavior behind the existing client interfaces. Do not introduce a parallel action path that bypasses the shared parser, policy checks, confirmation flow, or emergency stop.

## Build and checks

Build the Windows client with the locked workspace:

    cargo build --locked --manifest-path clients/Cargo.toml --release -p freefall-windows --bin freefall-windows

The repository CI and its targets are described in the existing project documentation. Contributors should run the relevant checks for their change and report what they ran. Never claim a check passed if it was not run.

## Branches and pull requests

1. Fork the repository and create a focused branch from windows-preview.
2. Keep each pull request limited to one coherent change. Explain the user problem, implementation approach, affected platforms, and any safety implications.
3. Include reproduction steps and before/after behavior for user-visible changes. Do not fabricate screenshots, test results, or performance measurements.
4. Open a pull request against windows-preview. Do not push directly to the protected branch.
5. Maintainers review the diff and checks before merge. No contribution is merged automatically.

## Security review for contributions

Treat all external code and data as untrusted. Maintainers review a pull request before running its code. Do not automatically execute pull request code or merge it. When execution is needed, use an isolated environment without personal files, production access, signing keys, GitHub tokens, Codex credentials, or other secrets. Obtain maintainer approval before any manual execution.

Review changes that add or alter:

- Network connections, DNS, local services, downloads, or telemetry.
- Authentication, tokens, environment variables, credential stores, or process environments.
- File reads, writes, deletion, archive extraction, path handling, and document parsing.
- Screen capture, frame transforms, accessibility data, keyboard or mouse input, and process launching.
- Dependencies, lockfiles, build scripts, GitHub Actions, or release workflows.
- Authorization prompts, risk classification, confirmation checks, dry-run behavior, emergency stops, and other safety controls.

Check that tests use synthetic data and local fakes where possible, that logs and errors do not expose secrets or document contents, and that a change cannot silently broaden the capture or action scope. Never submit API keys, access tokens, passwords, private conversation logs, personal paths, internal company information, or real customer documents.

## Contribution areas

- Floating GUI design and accessibility.
- Windows application discovery and focus handling.
- Capture and frame coordinate stability.
- Long text entry and Korean IME support.
- Action verification and safe recovery.
- Autopilot authorization and auditability.
- Native Excel and Word COM support, designed with explicit scope and verification.
- File attachments and document analysis with privacy controls.
- Documentation, reproducible issue reports, and security review.

## License

By submitting a contribution, you agree that it may be distributed under the project's MIT License. Preserve existing upstream copyright notices and license terms.
