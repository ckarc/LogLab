// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

//! `loglab-agent launch PROGRAM [ARGUMENTS...]`: starts a station program
//! (from the FieldLab panel's buttons) once the Agent is ready for it.
//!
//! brian, 2026-11-28: "when i open apps from here... and use flex is
//! checked... it should start flex... and then start the app". A program
//! started before the FlexRadio is ready finds no rig control on its port
//! and its settings not yet pointed at LabLog Radio, so while Use
//! FlexRadio is ticked, `launch` waits for the Agent to say the FlexRadio
//! is ready, then starts the program. With it unticked (or no Agent), the
//! program starts at once, as the panel always did.
//!
//! The Agent says where the FlexRadio stands in a small file beside its
//! records ([`path`]): absent when it isn't wanted, `armed` while it is
//! ticked and no radio program is open (brian, 2026-11-28 17:28Z: "just
//! because i checked use flex... does not mean i want it to start. i want
//! it to start flex when i start one of the radio apps"), `wanted` while
//! it is starting (SmartSDR starting, the slice being found), `ready` once
//! rig control listens and the programs are set up. `launch` asks an
//! armed Agent to start by leaving a request file ([`request`]).

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

/// The longest `launch` waits for the FlexRadio before starting the
/// program anyway (the Agent's tray says why the FlexRadio isn't ready).
pub const MOST_WAIT: Duration = Duration::from_mins(3);
/// How often `launch` looks again.
const LOOK_EVERY: Duration = Duration::from_millis(500);

/// Where the FlexRadio stands, as the Agent last said.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Flex {
    /// Not wanted: Use FlexRadio unticked, or no Agent running.
    Off,
    /// Ticked, waiting for a radio program to start.
    Armed,
    /// Starting for a radio program, not ready yet.
    Wanted,
    /// Rig control listens and the programs are set up for it.
    Ready,
}

impl Flex {
    /// The file's text for it (none for `Off`: the file is removed).
    fn text(self) -> Option<&'static str> {
        match self {
            Self::Off => None,
            Self::Armed => Some("armed"),
            Self::Wanted => Some("wanted"),
            Self::Ready => Some("ready"),
        }
    }

    /// What the file's `text` says; anything unknown is `Off`, so a
    /// damaged file never holds a program back.
    #[must_use]
    pub fn from_text(text: &str) -> Self {
        match text.trim() {
            "armed" => Self::Armed,
            "wanted" => Self::Wanted,
            "ready" => Self::Ready,
            _ => Self::Off,
        }
    }
}

/// The file in the Agent's `records` folder.
#[must_use]
pub fn path(records: &Path) -> PathBuf {
    records.join("flex-state.txt")
}

/// The request file `launch` leaves for an armed Agent.
#[must_use]
pub fn request_path(records: &Path) -> PathBuf {
    records.join("flex-start.txt")
}

/// Asks an armed Agent to start the FlexRadio for a program. Failing to
/// is only logged: the program then starts after [`MOST_WAIT`].
pub fn request(records: &Path) {
    let file = request_path(records);
    if let Err(error) =
        std::fs::create_dir_all(records).and_then(|()| std::fs::write(&file, "start"))
    {
        println!(
            "FlexRadio: couldn't ask the Agent to start it in {} ({error}).",
            file.display()
        );
    }
}

/// Whether a program asked for the FlexRadio since last taken, taking
/// the request.
#[must_use]
pub fn take_request(records: &Path) -> bool {
    std::fs::remove_file(request_path(records)).is_ok()
}

/// Says `flex` in the file under `records`. Failing to is only logged:
/// the panel then starts programs at once, as before.
pub fn say(records: &Path, flex: Flex) {
    let file = path(records);
    let done = match flex.text() {
        Some(text) => std::fs::create_dir_all(records).and_then(|()| std::fs::write(&file, text)),
        None => match std::fs::remove_file(&file) {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
            other => other,
        },
    };
    if let Err(error) = done {
        println!(
            "FlexRadio: couldn't note its state in {} ({error}).",
            file.display()
        );
    }
}

/// What the file under `records` says now.
#[must_use]
pub fn read(records: &Path) -> Flex {
    std::fs::read_to_string(path(records)).map_or(Flex::Off, |text| Flex::from_text(&text))
}

/// Whether to start the program now, given where the FlexRadio stands and
/// how long `launch` has waited.
#[must_use]
pub fn go(flex: Flex, waited: Duration) -> bool {
    !matches!(flex, Flex::Armed | Flex::Wanted) || waited >= MOST_WAIT
}

/// Waits (see [`go`]) and starts `program` with `arguments`, in its own
/// folder.
///
/// # Errors
///
/// The program couldn't be started.
pub fn run(records: &Path, program: &str, arguments: &[String]) -> Result<(), String> {
    let began = Instant::now();
    if matches!(read(records), Flex::Armed | Flex::Wanted) {
        request(records);
    }
    while !go(read(records), began.elapsed()) {
        std::thread::sleep(LOOK_EVERY);
    }
    let program = Path::new(program);
    let mut command = std::process::Command::new(program);
    command.args(arguments);
    if let Some(folder) = program
        .parent()
        .filter(|folder| !folder.as_os_str().is_empty())
    {
        command.current_dir(folder);
    }
    command
        .spawn()
        .map(drop)
        .map_err(|error| format!("couldn't start {}: {error}", program.display()))
}

#[cfg(test)]
mod tests {
    use super::{Flex, MOST_WAIT, go, path, read, request, say, take_request};
    use std::time::Duration;

    #[test]
    fn a_program_waits_only_while_the_flexradio_is_wanted_and_not_ready() {
        assert!(go(Flex::Off, Duration::ZERO));
        assert!(go(Flex::Ready, Duration::ZERO));
        assert!(!go(Flex::Wanted, Duration::from_secs(30)));
        assert!(go(Flex::Wanted, MOST_WAIT));
        assert!(!go(Flex::Armed, Duration::from_secs(30)));
        assert!(go(Flex::Armed, MOST_WAIT));
    }

    #[test]
    fn the_agent_says_where_the_flexradio_stands_in_a_file() {
        let records = std::env::temp_dir().join(format!("lablog-launch-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&records);
        assert_eq!(read(&records), Flex::Off);
        say(&records, Flex::Armed);
        assert_eq!(read(&records), Flex::Armed);
        say(&records, Flex::Wanted);
        assert_eq!(read(&records), Flex::Wanted);
        // A program's request is taken once.
        assert!(!take_request(&records));
        request(&records);
        assert!(take_request(&records));
        assert!(!take_request(&records));
        say(&records, Flex::Ready);
        assert_eq!(read(&records), Flex::Ready);
        say(&records, Flex::Off);
        assert!(!path(&records).exists());
        assert_eq!(read(&records), Flex::Off);
        // Saying off again with no file is fine.
        say(&records, Flex::Off);
        assert_eq!(Flex::from_text("garbled"), Flex::Off);
        let _ = std::fs::remove_dir_all(&records);
    }
}
