// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

//! Pointing Data2G at the Agent: its sound devices at the radio's sound
//! card (LabLog Radio, or the cables on a USB radio) and its radio at the
//! Agent's rig control, keyed by CAT.
//!
//! brian, 2026-12-13: "build it", after the plan in the thread "Get RFCHAT
//! and data2G working through the Agent", which asked for his OK to write
//! Data2G's settings file the way the Agent writes `VARA.ini`, WSJT-X's,
//! fldigi's and MMSSTV's: only while Data2G isn't running, the file as
//! first found kept beside it, every other line left as it was (see
//! `settings_file`).
//!
//! Data2G is open source (Artistic 2.0, github.com/arodland/Data2G). Where
//! everything is was read from its user guide (`docs/user-guide.md`,
//! sections 3 to 5) and source (`native/app/settings.cpp`,
//! `native/app/options.hpp`, `native/core/audio/audio.hpp`,
//! `native/core/rig/hamlib/hamlib.cpp`), release v1.0.0-beta3:
//!
//! - Its three programs, `data2g-gui.exe`, `data2g-web.exe` and
//!   `data2g-host.exe`, read one settings file, `data2g.conf`, in Qt's INI
//!   format (`QSettings::IniFormat`). It is `%LOCALAPPDATA%\Data2G`'s,
//!   unless a `data2g.conf` sits beside the program, which then wins
//!   (`open_config`, `beside_program`). The Windows installer puts the
//!   programs in `C:\Program Files\Data2G`.
//! - Keys are saved without a group, so Qt writes them in the file's
//!   `[General]` section (Qt's `QSettings` documentation: a top-level
//!   setting "will appear in the INI file's General section").
//! - `input_device` and `output_device` pick a sound device by "the first
//!   device ... whose name contains" the text, ignoring case; left empty,
//!   Data2G uses Windows' default device (`select_device`). LabLog Radio is
//!   never Windows' default (brian, 2026-11-28), so an empty one would put
//!   Data2G on the computer's own speakers and microphone. On Windows Data2G
//!   lists devices through `WASAPI` (miniaudio's first backend), by the
//!   names Windows shows, so the Agent writes the whole name.
//! - `rig=true`, `rig_model=2` (Hamlib NET rigctl) and `rig_device`
//!   `host:port` reach a rigctl server; `ptt_method=cat` keys through it
//!   (Hamlib's `T 1`, which the Agent's rigctld takes as transmit). These
//!   are Data2G's own defaults; the Agent writes them anyway, so a station
//!   set up by hand for another radio comes back to the Agent's.
//! - `tci=false`: TCI would put audio and keying on another server.
//! - `mycall`: the station's call, where the Agent knows it.
//!
//! Data2G's other settings (ports, modes, transmit level, PTT delays) are
//! left as they are.

use std::net::SocketAddr;
use std::path::Path;
#[cfg(windows)]
use std::path::PathBuf;

use crate::ini;
use crate::settings_file::{self, Change, Outcome};

/// The section Qt writes Data2G's settings in.
const SECTION: &str = "General";

/// Hamlib's NET rigctl model, as Data2G stores it.
const NET_RIGCTL: &str = "2";

/// The settings file's name.
#[cfg(windows)]
pub const FILE: &str = "data2g.conf";

/// Where Data2G's Windows installer puts its programs.
#[cfg(windows)]
const INSTALLED: &str = r"C:\Program Files\Data2G";

/// Data2G's programs, as Windows lists them running. Each reads the same
/// settings file, and only one runs at a time (they want the same sound
/// card and ports).
#[cfg(windows)]
pub const IMAGES: [&str; 3] = ["data2g-gui.exe", "data2g-web.exe", "data2g-host.exe"];

/// What the Agent wants in Data2G's settings.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Wanted {
    /// The device Data2G records the radio from, as Windows names it.
    pub input: String,
    /// The device Data2G plays the radio's transmit audio into.
    pub output: String,
    /// The Agent's rig control.
    pub radio: SocketAddr,
    /// The station's call, or `None` to leave it alone.
    pub call: Option<String>,
}

/// `value` as Data2G's file holds it, if it can be written there as it is:
/// the characters Qt's INI format quotes or escapes are refused rather
/// than written in a form Qt might read back differently.
fn plain(what: &str, value: &str) -> Result<String, String> {
    if value.trim() != value || value.contains(['"', '\\', ';', ',', '=', '\r', '\n']) {
        return Err(format!(
            "the {what} {value:?} can't be written for Data2G as it is"
        ));
    }
    Ok(value.to_owned())
}

/// A value read from the file, without the quotes Qt may put around it.
fn unquoted(value: &str) -> &str {
    value
        .strip_prefix('"')
        .and_then(|inner| inner.strip_suffix('"'))
        .unwrap_or(value)
}

/// `text` (a `data2g.conf`) set up for `wanted`, and what changed.
///
/// # Errors
///
/// A device name or call can't be written in Data2G's file.
pub fn with_station(text: &str, wanted: &Wanted) -> Result<(String, Vec<Change>), String> {
    let mut lines: Vec<(&str, String)> = vec![
        ("input_device", plain("sound device", &wanted.input)?),
        ("output_device", plain("sound device", &wanted.output)?),
        ("tci", "false".to_owned()),
        ("rig", "true".to_owned()),
        ("rig_model", NET_RIGCTL.to_owned()),
        ("rig_device", wanted.radio.to_string()),
        ("ptt_method", "cat".to_owned()),
    ];
    if let Some(call) = &wanted.call {
        lines.push(("mycall", plain("call", call)?));
    }
    let mut changes = Vec::new();
    let mut set: Vec<(&str, String)> = Vec::new();
    for (key, after) in lines {
        let before = ini::value(text, SECTION, key);
        if before.as_deref().map(unquoted) == Some(after.as_str()) {
            continue;
        }
        changes.push(Change {
            key: key.to_owned(),
            before: before.map(|before| unquoted(&before).to_owned()),
            after: after.clone(),
        });
        set.push((key, after));
    }
    if set.is_empty() {
        return Ok((text.to_owned(), changes));
    }
    Ok((ini::with_keys(text, SECTION, &set), changes))
}

/// Sets up Data2G's settings file at `path` for `wanted`, making the file
/// if Data2G hasn't yet (a new install that hasn't saved its settings).
/// Data2G must not be running: it reads the file only when it starts.
///
/// # Errors
///
/// The file can't be read or written, or a value can't be written in it.
pub fn set(path: &Path, wanted: &Wanted) -> Result<Outcome, String> {
    if path.exists() {
        return settings_file::update(path, |text| with_station(text, wanted));
    }
    let (text, changes) = with_station("", wanted)?;
    if let Some(folder) = path.parent() {
        std::fs::create_dir_all(folder)
            .map_err(|error| format!("can't make {}: {error}", folder.display()))?;
    }
    std::fs::write(path, text).map_err(|error| settings_file::write_failed(path, &error))?;
    Ok(Outcome::Changed(changes))
}

/// The settings file Data2G reads, if Data2G is on this computer: the one
/// beside its installed programs, if there is one, else the one in
/// `%LOCALAPPDATA%\Data2G` (which needn't exist yet). `None` if neither
/// that file nor Data2G's installed programs are found.
#[cfg(windows)]
#[must_use]
pub fn find() -> Option<PathBuf> {
    if let Some(beside) = settings_file::in_place(INSTALLED, FILE) {
        return Some(beside);
    }
    let own = PathBuf::from(std::env::var_os("LOCALAPPDATA")?)
        .join("Data2G")
        .join(FILE);
    let installed = Path::new(INSTALLED).join(IMAGES[0]).is_file();
    (own.is_file() || installed).then_some(own)
}

/// Whether any of Data2G's programs is running.
///
/// # Errors
///
/// Windows' list of running programs couldn't be read.
#[cfg(windows)]
pub fn running() -> Result<bool, String> {
    for image in IMAGES {
        if settings_file::running(image)? {
            return Ok(true);
        }
    }
    Ok(false)
}

#[cfg(test)]
mod tests {
    use super::{Wanted, set, with_station};
    use crate::settings_file::Outcome;

    /// Part of a `data2g.conf`, as Qt writes it.
    const CONF: &str = "[General]\r\nmycall=K9KSU\r\ninput_device=\r\noutput_device=\r\nrig=true\r\nrig_model=3073\r\nrig_device=COM5\r\nptt_method=cat\r\ncommand_port=8300\r\n\r\n[gui]\r\nmonitoring=true\r\n";

    fn wanted() -> Wanted {
        Wanted {
            input: "Line In (LabLog Radio)".to_owned(),
            output: "Speakers (LabLog Radio)".to_owned(),
            radio: "127.0.0.1:4532".parse().unwrap_or_else(|_| unreachable!()),
            call: Some("W0CY".to_owned()),
        }
    }

    #[test]
    fn points_data2g_at_lablog_radio_and_the_agents_rig_control() {
        let (text, changes) =
            with_station(CONF, &wanted()).unwrap_or_else(|why| unreachable!("{why}"));
        assert_eq!(
            text,
            "[General]\r\nmycall=W0CY\r\ninput_device=Line In (LabLog Radio)\r\noutput_device=Speakers (LabLog Radio)\r\nrig=true\r\nrig_model=2\r\nrig_device=127.0.0.1:4532\r\nptt_method=cat\r\ncommand_port=8300\r\ntci=false\r\n\r\n[gui]\r\nmonitoring=true\r\n"
        );
        let keys: Vec<&str> = changes.iter().map(|change| change.key.as_str()).collect();
        assert_eq!(
            keys,
            [
                "input_device",
                "output_device",
                "tci",
                "rig_model",
                "rig_device",
                "mycall"
            ]
        );
        assert_eq!(changes[3].before.as_deref(), Some("3073"));
        // Set up once, it says nothing changed.
        let (again, changes) =
            with_station(&text, &wanted()).unwrap_or_else(|why| unreachable!("{why}"));
        assert_eq!(again, text);
        assert!(changes.is_empty());
    }

    #[test]
    fn reads_a_value_qt_quoted_as_the_same() {
        let quoted = "[General]\ninput_device=\"Line In (LabLog Radio)\"\n";
        let (_, changes) =
            with_station(quoted, &wanted()).unwrap_or_else(|why| unreachable!("{why}"));
        assert!(changes.iter().all(|change| change.key != "input_device"));
    }

    #[test]
    fn leaves_the_call_alone_when_the_agent_has_none() {
        let mut no_call = wanted();
        no_call.call = None;
        let (text, _) = with_station(CONF, &no_call).unwrap_or_else(|why| unreachable!("{why}"));
        assert!(text.contains("mycall=K9KSU"));
    }

    #[test]
    fn refuses_a_name_qt_would_quote() {
        let mut odd = wanted();
        odd.input = "Line In, LabLog".to_owned();
        assert!(with_station(CONF, &odd).is_err());
        odd.input = " Line In".to_owned();
        assert!(with_station(CONF, &odd).is_err());
    }

    #[test]
    fn makes_the_file_for_a_new_install_and_keeps_an_existing_one() {
        let folder = std::env::temp_dir().join(format!("lablog-data2g-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        let path = folder.join("Data2G").join("data2g.conf");
        assert!(matches!(set(&path, &wanted()), Ok(Outcome::Changed(_))));
        let made = std::fs::read_to_string(&path).unwrap_or_default();
        assert!(made.starts_with("[General]\n"), "{made}");
        assert!(made.contains("output_device=Speakers (LabLog Radio)\n"));
        assert_eq!(set(&path, &wanted()), Ok(Outcome::AlreadySet));

        std::fs::write(&path, CONF).unwrap_or_else(|error| unreachable!("{error}"));
        assert!(matches!(set(&path, &wanted()), Ok(Outcome::Changed(_))));
        let kept =
            std::fs::read_to_string(folder.join("Data2G").join("data2g.conf.lablog-original"))
                .unwrap_or_default();
        assert_eq!(kept, CONF);
        let _ = std::fs::remove_dir_all(&folder);
    }
}
