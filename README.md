# Freefall for Windows — Your Desktop Jarvis

**Your Desktop. Your AI. Your Jarvis.**

Freefall for Windows is an experimental, open-source Windows desktop AI assistant built around a native floating interface, persistent text conversations, and direct desktop interaction. It is an engineering-led project exploring how an AI assistant can work inside the Windows applications and Office workflows people already use.

This is more than a Windows port. The project focuses on Windows-native interaction and practical Office automation, beginning with PowerPoint COM. It brings steel and materials engineering experience into the design of a tool for real desktop work, while keeping the implementation open for developers to extend.

> **Community Preview (Experimental)**  
> Reliability, safety review, and usability are still evolving. Review every proposed action before relying on it.

## What works today

- **Native floating Windows GUI** for ongoing interaction from the desktop.
- **Persistent text-based conversations** in the same session.
- **ChatGPT account integration through Codex CLI.** Freefall uses the locally installed, authenticated Codex CLI; it does not ask you to put an API key into the project.
- **Model and reasoning effort selection** through the Windows settings.
- **Autopilot mode** with an explicit initial authorization, existing risk checks, and an emergency stop. Autopilot can perform actions without a confirmation for every routine step; review the scope before enabling it.
- **PowerPoint COM automation** for reading and editing supported text in the active slide, applying supported red emphasis, and saving only when explicitly requested.
- **Microsoft Office 2016 compatibility** for the implemented PowerPoint COM operations. Compatibility beyond those operations is not claimed.

The Windows client also has screen capture, UI Automation, and keyboard and mouse control paths. These features are experimental and do not make every Windows application reliably discoverable or controllable. Excel and Word COM integration, file attachments, and document upload analysis are not implemented.

## How it is put together

The Python brain plans tasks and manages providers. The Rust Windows client handles Windows screen capture, accessibility, process and window targeting, and input. The floating launcher connects those pieces and exposes the Windows-specific conversation and settings. The shared protocol is documented in protocol.

## Requirements

- A supported Windows desktop environment.
- Python 3.11 or newer and Rust for source builds.
- An installed Codex CLI signed in to a ChatGPT account for the ChatGPT provider.
- Desktop PowerPoint 2016 for the currently implemented PowerPoint COM features. Compatibility with other Office versions has not been verified.

This repository is a development preview, not a signed installer or a ready-to-deploy enterprise product.

## Build and launch from source

Open PowerShell at the repository root. The Windows launcher build script expects a Freefall Python runtime, such as the runtime installed by the project MSI:

    .\scripts\build-windows-patched.ps1 -PythonRoot "$env:ProgramFiles\Freefall\brain\python"

The script builds the Windows client and stages the runtime under build\windows-patched. It can retrieve pinned speech assets only when the optional WithSpeech switch is selected. Then start the floating interface:

    .\Freefall-Windows.cmd

Sign in to Codex CLI before choosing the ChatGPT provider. The default interaction mode is dry-run. Review the sharing scope and authorization prompts before selecting a mode that sends input or enables Autopilot. See docs/windows-patched-ko.md for current launcher behavior and docs/windows-reconstruction.md for implementation limits and development notes.

For the Rust Windows client alone, use the pinned workspace:

    cargo build --locked --manifest-path clients/Cargo.toml --release -p freefall-windows --bin freefall-windows

A successful source build does not imply that all apps, displays, or Office documents are supported.

## Current scope and known limitations

This is an early community preview. Screen capture mapping, Windows application discovery, long text entry and Korean IME behavior, focus changes, and recovery after partial failures need further improvement. GUI design and task progress visibility also need work. Autopilot authorization and action verification deserve continued security review.

PowerPoint automation is deliberately narrow: it targets supported text in the current slide and checks edits against the live COM document. It does not currently provide native Excel or Word automation, broad document analysis, or file attachments. It does not guarantee that every visible or unidentified control has the intended effect. Review documents and application state after actions.

## Roadmap

The following are contribution areas, not claims of completed features:

- Improve the native floating interface and expose task progress clearly.
- Make Windows application discovery, capture mapping, long text input, and Korean IME handling more reliable.
- Verify actions and recover safely from application errors or interrupted tasks.
- Make Autopilot authorization and scope easier to understand and audit.
- Add native Excel COM and Word COM workflows after the shared safety and verification model is established.
- Explore controlled file attachment and document analysis.

## Contributing

Issues and pull requests are welcome. Start with the open contribution issues, read CONTRIBUTING.md and SECURITY.md, and describe the Windows version, application, steps to reproduce, expected behavior, and observed result. Changes should preserve the existing Python brain, Rust clients, shared protocol, safety gates, and cross-platform behavior.

External contributions are reviewed before merge. Do not include credentials, private documents, customer data, internal company details, or screenshots containing personal information.

## Acknowledgments

This project builds on [Freefall](https://github.com/walidboulanouar/freefall), created by Walid Boulanouar and the upstream contributors. Thank you to Walid and every contributor whose open-source work made this Windows-focused development possible. The original MIT license and copyright notices are retained in LICENSE.

## License

Freefall for Windows is distributed under the MIT License. See LICENSE.

---

**Built with AI. Driven by engineering. Open to the world.**

