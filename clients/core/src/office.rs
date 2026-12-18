use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{Receiver, TryRecvError, channel};
use std::time::{Duration, Instant};

pub(crate) struct Office {
    child: Child,
    replies: Receiver<String>,
    deadline: Option<Instant>,
}

impl Drop for Office {
    fn drop(&mut self) {
        self.child.stdin.take();
        if self.deadline.is_none() {
            for _ in 0..10 {
                if matches!(self.child.try_wait(), Ok(Some(_))) {
                    return;
                }
                std::thread::sleep(Duration::from_millis(5));
            }
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Office {
    pub fn spawn(hwnd: u64, pid: u64) -> Option<Self> {
        let mut cmd = Command::new(std::env::var_os("FREEFALL_OFFICE_PY")?);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x08000000);
        }
        let mut child = cmd
            .args(["-X", "utf8", "-B", "-m", "freefall.office.worker"])
            .arg(hwnd.to_string())
            .arg(pid.to_string())
            .env_remove("FREEFALL_APP_HANDSHAKE")
            .env_remove("FREEFALL_SESSION_CONSENT")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .ok()?;
        let out = child.stdout.take()?;
        let (tx, replies) = channel();
        std::thread::spawn(move || {
            for line in BufReader::new(out).lines().map_while(Result::ok) {
                if tx.send(line).is_err() {
                    break;
                }
            }
        });
        Some(Self {
            child,
            replies,
            deadline: Some(Instant::now() + Duration::from_secs(6)),
        })
    }

    pub fn poll(&mut self, line: &str) -> Option<Result<Value, String>> {
        if self.deadline.is_none() {
            let input = self.child.stdin.as_mut()?;
            if writeln!(input, "{line}").and_then(|_| input.flush()).is_err() {
                return Some(Err("PowerPoint worker stopped".into()));
            }
            self.deadline = Some(Instant::now() + Duration::from_secs(12));
        }
        match self.replies.try_recv() {
            Ok(line) => {
                self.deadline = None;
                Some(match serde_json::from_str::<Value>(&line) {
                    Ok(v) if v.get("error").is_none() => Ok(v),
                    Ok(v) => Err(v["error"].as_str().unwrap_or("Office error").to_string()),
                    Err(_) => Err("invalid Office response".into()),
                })
            }
            Err(TryRecvError::Empty) if Some(Instant::now()) < self.deadline => None,
            _ => Some(Err("PowerPoint worker unavailable or timed out".into())),
        }
    }
}
