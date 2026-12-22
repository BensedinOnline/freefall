//! Windows dialogs for a client started without a console (`--popups`), for
//! example by an agent's MCP server: the consent before the first frame, the
//! Drive consent and the brain's confirmations are asked in a message box
//! instead of the terminal.
//!
//! Every dialog defaults to No: Enter, closing it, and a confirmation's
//! countdown running out all answer no. The dialogs stay on top so they are
//! seen while another app is in front.

use std::time::Duration;

use freefall_client_core::protocol::ConfirmRequest;

/// The terminal wording the consent gate ends its question with; the dialog
/// has buttons instead.
const TERMINAL_TAIL: &str = " Press Enter to accept, or type n and Enter to stop: ";

/// How long a confirmation waits at most, whatever countdown the brain asks.
const CONFIRM_MAX: Duration = Duration::from_secs(120);
const CONFIRM_MIN: Duration = Duration::from_secs(10);

/// The consent gate's question as a Yes/No dialog: Some("y") for Yes,
/// Some("n") for No or closed.
pub fn consent_answer(question: &str) -> Option<String> {
    let text = question.strip_suffix(TERMINAL_TAIL).unwrap_or(question).trim_end();
    let yes = yes_no(
        "Freefall: share the screen?",
        &format!("{text}\n\nAllow Freefall to start?"),
        None,
    );
    Some(if yes { "y" } else { "n" }.to_string())
}

/// Ask before a Drive session: the real mouse and keyboard.
pub fn allow_drive(scope: &str) -> bool {
    yes_no(
        "Freefall: use your mouse and keyboard?",
        &format!(
            "Freefall wants to use your real mouse and keyboard in {scope} until this session ends.\n\n\
             Press Esc twice at any time to stop it. Moving the mouse or typing yourself pauses it.\n\n\
             Allow Drive mode?"
        ),
        None,
    )
}

/// The apps the user let Drive mode use without asking again, one name per
/// line in `~/.freefall/drive-allowed.txt` (beside the screen consent).
/// Only an app a session is bound to (`--private`) can be remembered, never
/// "any app on your screen". The tray's menu forgets them all.
pub const DRIVE_FILE: &str = "drive-allowed.txt";

pub struct DriveMemory {
    path: Option<std::path::PathBuf>,
}

impl DriveMemory {
    pub fn new(path: Option<std::path::PathBuf>) -> Self {
        DriveMemory { path }
    }

    /// `~/.freefall/drive-allowed.txt`, or nothing kept without a home folder.
    pub fn default_place() -> Self {
        DriveMemory::new(freefall_client_core::consent::default_path().map(|p| p.with_file_name(DRIVE_FILE)))
    }

    fn key(app: &str) -> Option<String> {
        let k = app.trim().to_lowercase();
        let ok = !k.is_empty()
            && k.len() <= 64
            && k.chars().all(|c| c.is_alphanumeric() || matches!(c, '.' | '_' | '-' | ' '));
        ok.then_some(k)
    }

    pub fn allows(&self, app: &str) -> bool {
        let (Some(path), Some(key)) = (&self.path, Self::key(app)) else { return false };
        std::fs::read_to_string(path).is_ok_and(|text| text.lines().any(|l| l.trim() == key))
    }

    pub fn remember(&self, app: &str) -> Result<(), String> {
        let (Some(path), Some(key)) = (&self.path, Self::key(app)) else {
            return Err("nothing to remember".into());
        };
        if self.allows(app) {
            return Ok(());
        }
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        }
        let mut text = std::fs::read_to_string(path).unwrap_or_default();
        if !text.is_empty() && !text.ends_with('\n') {
            text.push('\n');
        }
        text.push_str(&key);
        text.push('\n');
        std::fs::write(path, text).map_err(|e| e.to_string())
    }
}

/// The Drive consent with memory: an app the user chose to remember goes
/// ahead without a dialog; otherwise `ask` (Allow Drive mode?) and, after a
/// yes for a bound app, `ask_remember` (Remember this for <app>?).
pub fn allow_drive_for(
    private: Option<&str>,
    memory: &DriveMemory,
    ask: &dyn Fn(&str) -> bool,
    ask_remember: &dyn Fn(&str) -> bool,
) -> bool {
    if let Some(app) = private {
        if memory.allows(app) {
            eprintln!("drive: allowed for {app} on an earlier run (forget it in the Freefall tray menu)");
            return true;
        }
    }
    if !ask(&drive_scope(private)) {
        return false;
    }
    if let Some(app) = private {
        if ask_remember(app) {
            if let Err(e) = memory.remember(app) {
                eprintln!("drive: could not remember it: {e}");
            }
        }
    }
    true
}

/// After a yes: keep it for this app?
pub fn remember_drive(app: &str) -> bool {
    yes_no(
        "Freefall: remember this?",
        &format!(
            "Allow Drive mode in {app} from now on, without asking each time?\n\n\
             Sends, deletes, payments and other risky steps still ask you every time, \
             and Esc twice still stops Freefall. You can forget this in the Freefall tray menu \
             (Forget Drive permissions)."
        ),
        None,
    )
}

/// One confirmation from the brain (a send, a delete, a payment, typing where
/// the focus is unknown). No answer within the countdown is a no.
pub fn confirm(r: &ConfirmRequest) -> bool {
    let countdown = Duration::try_from_secs_f64(r.countdown_s)
        .unwrap_or(CONFIRM_MIN)
        .clamp(CONFIRM_MIN, CONFIRM_MAX);
    yes_no(
        "Freefall: confirm this step",
        &format!(
            "Freefall is about to:\n\n{}\n\nAllow it? This dialog answers No by itself after {} seconds.",
            r.summary,
            countdown.as_secs()
        ),
        Some(countdown),
    )
}

/// The scope a Drive consent names: the bound app, or the whole screen.
pub fn drive_scope(private: Option<&str>) -> String {
    match private {
        Some(app) => format!("{app} (only that app's windows)"),
        None => "any app on your screen".to_string(),
    }
}

#[cfg(windows)]
fn yes_no(title: &str, text: &str, timeout: Option<Duration>) -> bool {
    use std::ffi::c_void;

    // MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | MB_SETFOREGROUND | MB_TOPMOST
    const STYLE: u32 = 0x4 | 0x30 | 0x100 | 0x1_0000 | 0x4_0000;
    const IDYES: i32 = 6;

    #[link(name = "user32")]
    unsafe extern "system" {
        fn MessageBoxW(hwnd: *mut c_void, text: *const u16, caption: *const u16, utype: u32) -> i32;
        // Exported by user32 since Windows XP; MessageBoxW plus a timeout
        // (it returns 32000 when the time is up).
        fn MessageBoxTimeoutW(
            hwnd: *mut c_void,
            text: *const u16,
            caption: *const u16,
            utype: u32,
            language: u16,
            milliseconds: u32,
        ) -> i32;
    }

    let wide = |s: &str| s.encode_utf16().chain(std::iter::once(0)).collect::<Vec<u16>>();
    let (text, title) = (wide(text), wide(title));
    // SAFETY: both strings are NUL-terminated UTF-16 that outlive the call;
    // no owner window.
    let answer = unsafe {
        match timeout {
            None => MessageBoxW(std::ptr::null_mut(), text.as_ptr(), title.as_ptr(), STYLE),
            Some(t) => {
                let ms = t.as_millis().clamp(1, u32::MAX as u128 - 1) as u32;
                MessageBoxTimeoutW(std::ptr::null_mut(), text.as_ptr(), title.as_ptr(), STYLE, 0, ms)
            }
        }
    };
    // 0: the dialog could not be shown (no desktop, for one): a no.
    if answer == 0 {
        eprintln!("dialog: could not show it ({}): answering no", std::io::Error::last_os_error());
    }
    answer == IDYES
}

#[cfg(not(windows))]
fn yes_no(_: &str, _: &str, _: Option<Duration>) -> bool {
    false // no dialog here: every question is a no
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_consent_dialog_drops_the_terminal_instructions() {
        let q = format!("Freefall sends your screen to Anthropic.{TERMINAL_TAIL}");
        let text = q.strip_suffix(TERMINAL_TAIL).unwrap();
        assert_eq!(text, "Freefall sends your screen to Anthropic.");
    }

    #[test]
    fn drive_names_its_scope() {
        assert!(drive_scope(Some("Notepad")).starts_with("Notepad"));
        assert!(drive_scope(None).contains("any app"));
    }

    #[test]
    fn a_remembered_app_skips_the_dialog_and_only_bound_apps_are_kept() {
        let dir = std::env::temp_dir().join(format!("ff-drive-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let memory = DriveMemory::new(Some(dir.join(DRIVE_FILE)));
        let asked = std::cell::Cell::new(0);
        let yes = |_: &str| {
            asked.set(asked.get() + 1);
            true
        };
        let no = |_: &str| false;
        // First time: asked, and the user says remember.
        assert!(allow_drive_for(Some("brave"), &memory, &yes, &yes));
        assert_eq!(asked.get(), 2);
        // Next time: no dialog at all, whatever the case of the name.
        assert!(allow_drive_for(Some("Brave"), &memory, &no, &no));
        assert_eq!(asked.get(), 2);
        // Another app still asks, and a no is a no.
        assert!(!allow_drive_for(Some("notepad"), &memory, &no, &yes));
        // Yes without remembering: asked again next time.
        assert!(allow_drive_for(Some("excel"), &memory, &yes, &no));
        assert!(!memory.allows("excel"));
        // The whole screen is never remembered.
        assert!(allow_drive_for(None, &memory, &yes, &yes));
        assert!(!allow_drive_for(None, &memory, &no, &yes));
        // Names that are not app names are never written.
        assert!(memory.remember("bad\nname").is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(not(windows))]
    #[test]
    fn without_a_dialog_every_answer_is_no() {
        assert_eq!(consent_answer("q?"), Some("n".into()));
        assert!(!allow_drive("Notepad"));
    }
}
