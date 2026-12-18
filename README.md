# Freefall for Windows — Your Desktop Jarvis

**Community Preview (Experimental)**

Freefall for Windows brings a native floating AI interface and desktop automation to Windows. This preview combines persistent text conversations with a ChatGPT account through the Codex CLI, and can automate selected PowerPoint tasks through Microsoft Office COM.

This repository is a Windows-focused fork of [Freefall](https://github.com/walidboulanouar/freefall), created by Walid Boulanouar and the upstream contributors. Thank you to Walid and everyone who built and shared the original project. The existing MIT license and copyright notices are retained.

## Implemented in this preview

- A native floating Windows GUI for ongoing, text-based AI interaction.
- ChatGPT account access through an installed and signed-in Codex CLI, with model and reasoning-effort selection.
- Session-scoped Autopilot with risk checks and an emergency stop.
- Microsoft PowerPoint COM automation for inspecting and editing the active slide.
- PowerPoint 2016 compatibility for the implemented COM automation features.

## Experimental status

This is an early development preview, not a finished product. Reliability, recovery, and usability still need substantial improvement. Running Windows programs, controlling the screen, handling long inputs, recovering from errors, and improving the GUI are active areas for contributors. Excel and Word integration are not implemented in this preview.

Use the project as experimental software and review actions before relying on them. The PowerPoint automation requires desktop PowerPoint and applies only to the features described above.

## Contributing

Fork the repository, open an issue, or submit a pull request. Contributions that improve reliability, Windows application control, long-input handling, error recovery, GUI design, documentation, or future Excel and Word integration are welcome. Please keep changes focused and describe how they were reviewed.

## Acknowledgments and license

Freefall for Windows builds on the open-source work in [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall). Thanks to Walid Boulanouar and all Freefall contributors for the original project and for making it available under the MIT License. See [LICENSE](LICENSE) for the retained license and copyright notice.

---

**Built with AI. Improved by the community.**

I'm a steel engineer, not a professional software developer. I just wanted Jarvis on Windows.

The GUI may look like a government office application from the 1990s, but that's exactly why your contributions are welcome!

Feel free to fork, improve, and submit pull requests.
