//! Like OpenTarget.swift, only resolve installed apps and ordinary folders.
//! Never pass a free-form command line to a shell.
use super::probe;
use std::os::windows::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::ptr::null;
use windows::Win32::Foundation::RECT;
use windows::Win32::UI::WindowsAndMessaging::{
    GetForegroundWindow, GetSystemMetrics, GetWindowRect, SetForegroundWindow, SetWindowPos,
    SM_CXSCREEN, SM_CYSCREEN, SWP_NOACTIVATE, SWP_NOSIZE, SWP_NOZORDER,
};

#[link(name = "shell32", kind = "raw-dylib")]
unsafe extern "system" {
    fn ShellExecuteW(
        parent: isize,
        verb: *const u16,
        path: *const u16,
        args: *const u16,
        dir: *const u16,
        show: i32,
    ) -> isize;
}
#[link(name = "advapi32", kind = "raw-dylib")]
unsafe extern "system" {
    fn RegGetValueW(
        key: isize,
        subkey: *const u16,
        value: *const u16,
        flags: u32,
        ty: *mut u32,
        data: *mut u16,
        size: *mut u32,
    ) -> i32;
}

fn wide(p: &Path) -> Vec<u16> {
    p.as_os_str().encode_wide().chain(Some(0)).collect()
}

fn app_path(name: &str) -> Option<PathBuf> {
    let key = wide(Path::new(&format!(
        r"Software\Microsoft\Windows\CurrentVersion\App Paths\{name}.exe"
    )));
    for hive in [0x80000002u32, 0x80000001u32] {
        let mut data = vec![0u16; 32768];
        let mut size = (data.len() * 2) as u32;
        // SAFETY: buffer length is in bytes, key is terminated, default string value only.
        let err = unsafe {
            RegGetValueW(
                hive as i32 as isize,
                key.as_ptr(),
                null(),
                6,
                std::ptr::null_mut(),
                data.as_mut_ptr(),
                &mut size,
            )
        };
        if err == 0 {
            let value = String::from_utf16_lossy(&data[..size as usize / 2]);
            let path = PathBuf::from(value.trim_matches('\0').trim_matches('"'));
            if path.is_absolute() && path.is_file() && path.extension().is_some_and(|x| x.eq_ignore_ascii_case("exe")) {
                return Some(path);
            }
        }
    }
    None
}

fn resolve(raw: &str) -> Option<PathBuf> {
    let lower = raw.trim().to_lowercase();
    let name = lower.strip_suffix(".exe").unwrap_or(&lower);
    if name.is_empty() || name.starts_with('.') || !name.chars().all(|c| c.is_alphanumeric() || " _-.()+".contains(c)) {
        return None;
    }
    let folder = match name {
        "documents" | "문서" => Some("Documents"),
        "downloads" | "다운로드" => Some("Downloads"),
        "desktop" | "바탕화면" => Some("Desktop"),
        "pictures" | "사진" => Some("Pictures"),
        "music" | "음악" => Some("Music"),
        "videos" | "동영상" => Some("Videos"),
        "home" | "홈" => Some(""),
        _ => None,
    };
    if let Some(folder) = folder {
        let path = PathBuf::from(std::env::var_os("USERPROFILE")?).join(folder);
        return path.is_dir().then_some(path);
    }
    let stem = match name {
        "메모장" => "notepad",
        "그림판" | "paint" | "microsoft paint" => "mspaint",
        "엑셀" | "microsoft excel" => "excel",
        "계산기" => "calc",
        "파일 탐색기" | "file explorer" => "explorer",
        other => other,
    };
    if let Some(p) = app_path(stem) {
        return Some(p);
    }
    let windows = PathBuf::from(std::env::var_os("SystemRoot")?);
    let sys = if stem == "explorer" {
        windows
    } else {
        windows.join("System32")
    };
    let exe = sys.join(format!("{stem}.exe"));
    if exe.is_file() {
        return Some(exe);
    }
    for root in ["ProgramData", "APPDATA"] {
        if let Some(dir) = std::env::var_os(root) {
            let base = PathBuf::from(dir).join(r"Microsoft\Windows\Start Menu\Programs");
            for path in [base.clone(), base.join(stem)] {
                let link = path.join(format!("{stem}.lnk"));
                if link.is_file() {
                    return Some(link);
                }
            }
        }
    }
    None
}

pub fn launch(name: &str) -> Result<String, String> {
    let path = resolve(name).ok_or("open_not_found")?;
    let folder = path.is_dir();
    let target = if folder {
        "explorer".to_string()
    } else {
        path.file_stem()
            .ok_or("open_not_found")?
            .to_string_lossy()
            .to_lowercase()
    };
    let before = probe::windows();
    let file = wide(&path);
    // SAFETY: local resolved filename, no arguments. The default verb is open.
    let result = unsafe { ShellExecuteW(0, null(), file.as_ptr(), null(), null(), 1) };
    if result <= 32 {
        return Err(format!("open failed: Windows {result}"));
    }
    let mut moved = false;
    let mut tried = None;
    for _ in 0..40 {
        // SAFETY: read-only foreground lookup.
        let h = unsafe { GetForegroundWindow() };
        if let Some(image) = probe::image_path(probe::owner_of(h).0) {
            let stem = Path::new(&image)
                .file_stem()
                .unwrap_or_default()
                .to_string_lossy()
                .to_lowercase();
            if stem == target || (target == "calc" && stem == "calculatorapp") {
                // FullScreen captures display 1 (primary). An app may remember a
                // different monitor. Never move an existing user's window.
                let pid = probe::pid_of(h);
                let mut rect = RECT::default();
                // SAFETY: query the foreground window and primary display dimensions.
                let visible = unsafe {
                    GetWindowRect(h, &mut rect).map_err(|_| "open: unknown window bounds")?;
                    rect.right > rect.left
                        && rect.right > 0 && rect.bottom > 0
                        && rect.left < GetSystemMetrics(SM_CXSCREEN)
                        && rect.top < GetSystemMetrics(SM_CYSCREEN)
                };
                if !visible {
                    if before.iter().any(|(raw, _)| *raw == h.0 as isize)
                        || probe::owner_of(h).0 != pid || moved {
                        return Err("open: application outside the captured display".into());
                    }
                    // SAFETY: newly created matching foreground app only. Keep size and Z order.
                    unsafe {
                        if GetForegroundWindow() != h || probe::pid_of(h) != pid {
                            return Err("open: foreground changed".into());
                        }
                        SetWindowPos(h, None, 48, 48, 0, 0, SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOZORDER)
                            .map_err(|_| "open: could not move new window to captured display")?;
                    }
                    moved = true;
                    std::thread::sleep(std::time::Duration::from_millis(150));
                    continue;
                }
                return Ok(stem);
            }
        }
        for (raw, window) in probe::windows() {
            if !window.on_screen || tried == Some(raw)
                || before.iter().any(|(id, old)| *id == raw && old.owner == window.owner) {
                continue;
            }
            if probe::image_path(window.owner.pid).is_some_and(|p| crate::winlist::exe_matches(&p, &target))
                && probe::start_time(window.owner.pid) == Some(window.owner.start_time)
                && probe::pid_of(probe::hwnd(raw)) == window.owner.pid {
                // SAFETY: only request focus for a newly observed window of the resolved app.
                // Windows applies the foreground policy. Verify on the next poll.
                unsafe { let _ = SetForegroundWindow(probe::hwnd(raw)); }
                tried = Some(raw);
                break;
            }
        }
        std::thread::sleep(std::time::Duration::from_millis(100));
    }
    Err("open: Windows did not activate the requested application".into())
}
