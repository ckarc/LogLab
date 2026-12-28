// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

//! `loglab-agent tray`: `station` in the background, with an icon by the
//! clock instead of a console window.
//!
//! The tray runs `station` as its own process, with no window, and talks to
//! it exactly as an operator at its console does: it reads what `station`
//! says and types what the operator chooses from the tray's menu. So the
//! tray changes nothing about what the Agent does to a radio; every change
//! still goes through `station`'s console, and a change that needs the
//! operator's yes gets a Yes/No box, answered by its question number so a
//! yes is never taken for a newer question (Principle X).
//!
//! This module holds what the tray reads from `station`'s output and the
//! tray's icons, and is tested on every platform; `tray_windows` is the
//! Windows side.

// Only the tray's Windows side uses most of this; elsewhere it is built
// for its tests.
#![cfg_attr(not(windows), allow(dead_code))]

// Where `station`'s output is kept, beside the program, and the file
// "Open log" shows it in, newest first, in Windows' temp folder: each
// program's own (`crate::product`).

/// How long a line stays in the log: older lines are dropped each time the
/// tray starts `station`.
pub const LOG_KEEP: std::time::Duration = std::time::Duration::from_hours(14 * 24);

/// The lines of `log` written since `since` (UTC text, as each line starts
/// with): older ones are dropped. A line that doesn't start with a time
/// goes with the line before it.
#[must_use]
pub fn log_since(log: &str, since: &str) -> String {
    let mut keep = true;
    let mut kept = String::new();
    for line in log.lines() {
        if let Some(time) = line
            .get(..20)
            .filter(|time| time.ends_with('Z') && time.as_bytes()[10] == b'T')
        {
            keep = time >= since;
        }
        if keep {
            kept.push_str(line);
            kept.push('\n');
        }
    }
    kept
}

/// The newest lines of `log` that fit in half of `most` bytes, if `log` is
/// longer than `most`; otherwise all of it.
#[must_use]
pub fn log_tail(log: &str, most: usize) -> &str {
    if log.len() <= most {
        return log;
    }
    let mut from = log.len() - most / 2;
    while !log.is_char_boundary(from) {
        from += 1;
    }
    log[from..]
        .find('\n')
        .map_or("", |end| &log[from + end + 1..])
}

/// `log` with its newest line first.
#[must_use]
pub fn newest_first(log: &str) -> String {
    let mut lines: Vec<&str> = log.lines().collect();
    lines.reverse();
    let mut text = lines.join("\r\n");
    text.push_str("\r\n");
    text
}

/// How long the tray waits for `station` to stop after quit before it
/// ends it.
pub const QUIT_WAIT: std::time::Duration = std::time::Duration::from_secs(10);

/// Runs the tray, with `options` for its `station`.
///
/// # Errors
///
/// This isn't Windows, the tray is already running, or it couldn't start.
pub fn run(options: &[String]) -> Result<(), String> {
    #[cfg(windows)]
    {
        crate::tray_windows::run(options)
    }
    #[cfg(not(windows))]
    {
        let _ = options;
        Err("the tray is for Windows; elsewhere, run station".to_owned())
    }
}

/// Starts the tray with no window, with `options` for its `station`, and
/// returns at once.
///
/// # Errors
///
/// Windows wouldn't start it.
#[cfg(windows)]
pub fn start_hidden(exe: &std::path::Path, options: &[String]) -> Result<(), String> {
    crate::tray_windows::start_hidden(exe, options)
}

/// One thing `station` said: a line, with any lines under it that explain
/// it.
#[derive(Debug, Default)]
pub struct Grouper {
    lines: Vec<String>,
}

/// The width of the time `station` puts before each event: `04:31:02Z  `.
const CLOCK: usize = 11;

/// `line` without the time `station` puts before an event, if it has one.
fn without_clock(line: &str) -> &str {
    let bytes = line.as_bytes();
    let clocked = bytes.len() >= CLOCK
        && bytes[2] == b':'
        && bytes[5] == b':'
        && bytes[8] == b'Z'
        && &bytes[9..CLOCK] == b"  "
        && [0, 1, 3, 4, 6, 7]
            .iter()
            .all(|&i| bytes[i].is_ascii_digit());
    if clocked { &line[CLOCK..] } else { line }
}

impl Grouper {
    /// Takes one line `station` printed. Returns what it said before, once
    /// this line starts something new.
    pub fn push(&mut self, line: &str) -> Option<String> {
        let explains = line.starts_with(char::is_whitespace) || line.starts_with("->");
        if explains && !self.lines.is_empty() {
            // Lines under an event are indented to line up under it.
            let line = line.strip_prefix(&" ".repeat(CLOCK)).unwrap_or(line);
            self.lines.push(line.to_owned());
            return None;
        }
        let done = self.flush();
        self.lines.push(without_clock(line).to_owned());
        done
    }

    /// What it has been told since the last thing it returned, if anything.
    pub fn flush(&mut self) -> Option<String> {
        if self.lines.is_empty() {
            return None;
        }
        Some(std::mem::take(&mut self.lines).join("\n"))
    }
}

/// What the radio is doing, for the tray's icon.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Light {
    /// Waiting for the radio, or it can't be read: grey.
    Waiting,
    /// Receiving: green.
    Receiving,
    /// Transmitting: red.
    Transmitting,
    /// A change waits for the operator's yes: amber.
    Asking,
}

impl Light {
    /// Every light, for making their icons.
    pub const ALL: [Self; 4] = [
        Self::Waiting,
        Self::Receiving,
        Self::Transmitting,
        Self::Asking,
    ];

    /// The icon's colour, as red, green and blue.
    #[must_use]
    pub fn colour(self) -> [u8; 3] {
        match self {
            Self::Waiting => [0x8a, 0x8a, 0x8a],
            Self::Receiving => [0x2e, 0xa0, 0x43],
            Self::Transmitting => [0xd7, 0x26, 0x26],
            Self::Asking => [0xe8, 0xa3, 0x17],
        }
    }

    /// A short name, for the icon's file.
    #[must_use]
    pub fn name(self) -> &'static str {
        match self {
            Self::Waiting => "waiting",
            Self::Receiving => "receiving",
            Self::Transmitting => "transmitting",
            Self::Asking => "asking",
        }
    }
}

/// What one thing `station` said means to the tray.
#[derive(Debug, PartialEq, Eq)]
pub enum Said {
    /// The radio's state, and how to say it.
    Radio(Light, String),
    /// The radio was found: what it is and where.
    Found(String),
    /// It is looking for the radio, and why it hasn't found it.
    Waiting(String),
    /// A change waits for a yes: its question number, what it is, and what
    /// a yes does ("set them").
    Question {
        /// The number to answer it by.
        number: u32,
        /// What the change is and why.
        about: String,
        /// What yes does.
        yes_does: String,
    },
    /// A program's use of the radio: connected, keyed, unkeyed. Not an
    /// answer to anything the operator chose.
    Program(String),
    /// Anything else: an answer, a warning, a note.
    Other(String),
}

impl Said {
    /// What a balloon by the clock says about it when nobody asked, if
    /// anything: only a program starting to use the radio and the radio
    /// being lost (brian, 2026-10-30: which radio and which program is all
    /// he needs to see). The rest is in the log; questions get a Yes/No box.
    #[must_use]
    pub fn balloon(&self) -> Option<String> {
        match self {
            Self::Program(text) => text
                .lines()
                .next()?
                .strip_prefix("a program connected (")?
                .split_once("): ")
                .map(|(_, name)| format!("{} is using the radio.", name.trim())),
            Self::Other(text) if text.starts_with("Radio lost") => {
                text.lines().next().map(str::to_owned)
            }
            _ => None,
        }
    }
}

/// Whether `station`'s `event` says it is now using this computer's
/// FlexRadio (`Some(true)`), has stopped (`Some(false)`), or neither.
#[must_use]
pub fn flex_state(event: &str) -> Option<bool> {
    let first = event.lines().next()?;
    // Ticked: armed ("ready to use") until a radio program starts it.
    if first.starts_with("FlexRadio: on") || first.starts_with("FlexRadio: ready to use") {
        Some(true)
    } else if first.starts_with("FlexRadio: off") {
        Some(false)
    } else {
        None
    }
}

/// What a balloon by the clock says about a `FlexRadio: ` event, if
/// anything: only what needs the operator (it couldn't be used, it was lost
/// with a program open, VOX keys the radio, a program kept other sound
/// devices). Routine changes (ready, starting, on, let go, asked to stop)
/// pop up nothing: the menu's tick and the log show them (brian,
/// 2026-11-29: the pop-ups stacked over the tray so he couldn't use it).
#[must_use]
pub fn flex_balloon(event: &str) -> Option<String> {
    let first = event.lines().next()?;
    let needs_operator = first.starts_with("FlexRadio: off, lost")
        || first.starts_with("FlexRadio: off, it couldn't be used")
        || first.starts_with("FlexRadio: couldn't")
        || first.starts_with("FlexRadio: VOX is on")
        || first.starts_with("FlexRadio: Windows doesn't show")
        || first.contains(" is open with other sound devices");
    needs_operator.then(|| first.to_owned())
}

/// The question number at the end of `station`'s ask: `(question 3)`.
fn question_number(line: &str) -> Option<u32> {
    let start = line.rfind("(question ")? + "(question ".len();
    let rest = &line[start..];
    let end = rest.find(')')?;
    rest[..end].parse().ok()
}

/// What one thing `station` said means.
#[must_use]
pub fn classify(event: &str) -> Said {
    let first = event.lines().next().unwrap_or_default();
    if let Some(state) = first.strip_prefix("radio: ") {
        let light = if state.contains("transmitting") {
            Light::Transmitting
        } else if state.starts_with("can't be read") {
            Light::Waiting
        } else {
            Light::Receiving
        };
        return Said::Radio(light, state.to_owned());
    }
    if let Some(why) = first.strip_prefix("waiting for the radio: ") {
        return Said::Waiting(why.to_owned());
    }
    if let Some(what) = first.strip_prefix("Found: ") {
        return Said::Found(what.trim_end_matches('.').to_owned());
    }
    let ask = event.lines().find(|line| {
        line.trim_start().starts_with("-> Type yes") && question_number(line).is_some()
    });
    if let Some(ask) = ask
        && let Some(number) = question_number(ask)
    {
        let about = event
            .lines()
            .filter(|line| !std::ptr::eq(*line, ask))
            .collect::<Vec<&str>>()
            .join("\n");
        let yes_does = ask
            .trim_start()
            .trim_start_matches("-> Type yes to ")
            .split(';')
            .next()
            .unwrap_or_default()
            .split(", then ")
            .next()
            .unwrap_or_default()
            .trim()
            .to_owned();
        return Said::Question {
            number,
            about,
            yes_does,
        };
    }
    let program = [
        "a program ",
        "asked to ",
        "transmit audio:",
        "receive audio:",
    ];
    if program.iter().any(|start| first.starts_with(start)) {
        return Said::Program(event.to_owned());
    }
    Said::Other(event.to_owned())
}

/// Keeps `programs`, the programs connected to the radio as (where from,
/// name), up to date with one thing `station` said: `a program connected
/// (127.0.0.1:61551): VarAC.exe` adds one, `a program disconnected (...)`
/// takes it away. A program the Agent couldn't name is kept as "a program".
/// Returns the name of a named program that went, for its balloon.
pub fn track_programs(event: &str, programs: &mut Vec<(String, String)>) -> Option<String> {
    let first = event.lines().next().unwrap_or_default();
    let peer = |rest: &str| rest.split(')').next().unwrap_or_default().to_owned();
    if let Some(rest) = first.strip_prefix("a program connected (") {
        let name = rest
            .split_once("): ")
            .map_or(UNNAMED, |(_, name)| name.trim());
        programs.push((peer(rest), name.to_owned()));
    } else if let Some(rest) = first.strip_prefix("a program disconnected (") {
        let gone = peer(rest);
        let at = programs.iter().position(|(from, _)| *from == gone)?;
        let (_, name) = programs.remove(at);
        return (name != UNNAMED).then_some(name);
    }
    None
}

/// How a program the Agent couldn't name is called.
const UNNAMED: &str = "a program";

/// The least time between two balloons about the same program.
pub const PROGRAM_BALLOON_GAP: std::time::Duration = std::time::Duration::from_secs(30);

/// Keeps program balloons to one per program at a time: RFCHAT opens
/// three quick connections as Data2G closes (one per tune or mode
/// command), and each popped "RFCHAT is using the radio" (FL-1, 17:37,
/// 17:59 and 18:44Z 2026-12-19; brian: "it gave me multiple
/// notifications").
#[derive(Debug, Default)]
pub struct ProgramBalloons {
    /// When each program last had a balloon.
    shown: Vec<(String, std::time::Instant)>,
}

impl ProgramBalloons {
    /// The balloon for `event`, at `now`, if any, with `programs` already
    /// brought up to date by [`track_programs`] (`gone` is what it
    /// returned): a program's first connection says it is using the
    /// radio, its last one going says it no longer is, and neither again
    /// within [`PROGRAM_BALLOON_GAP`] of its last balloon.
    pub fn balloon(
        &mut self,
        event: &str,
        gone: Option<&str>,
        programs: &[(String, String)],
        now: std::time::Instant,
    ) -> Option<String> {
        let open = |name: &str| programs.iter().filter(|(_, n)| n == name).count();
        let (name, text) = if let Some(name) = gone {
            if open(name) > 0 {
                return None;
            }
            (
                name.to_owned(),
                format!("{name} is no longer using the radio."),
            )
        } else {
            let text = classify(event).balloon()?;
            let name = text.strip_suffix(" is using the radio.")?.to_owned();
            if open(&name) > 1 {
                return None;
            }
            (name, text)
        };
        if let Some((_, at)) = self.shown.iter_mut().find(|(n, _)| *n == name) {
            if now.saturating_duration_since(*at) < PROGRAM_BALLOON_GAP {
                return None;
            }
            *at = now;
        } else {
            self.shown.push((name, now));
        }
        Some(text)
    }
}

/// What the tray's light says when clicked: the radio, then which
/// programs are using it, or that none is.
#[must_use]
pub fn status(model: &str, radio: &str, programs: &[(String, String)]) -> String {
    let mut names: Vec<&str> = programs.iter().map(|(_, name)| name.as_str()).collect();
    names.dedup();
    let using = if names.is_empty() {
        "No program is connected.".to_owned()
    } else {
        format!("Connected: {}.", names.join(", "))
    };
    format!("{model}{radio}\n{using}")
}

/// The text of a Yes/No box for a question.
#[must_use]
pub fn question_box(about: &str, yes_does: &str) -> String {
    format!("{about}\n\nYes: {yes_does}.\nNo: leave the radio as it is.")
}

/// The version's number alone, as `0.2.290`, for the icon's short hover
/// text (the menu's top line has all of [`crate::VERSION`]).
#[must_use]
pub fn short_version() -> &'static str {
    crate::VERSION
        .split_once(' ')
        .map_or(crate::VERSION, |(number, _)| number)
}

/// What the tray's menu can ask `station` to do, as typed at its console.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Choice {
    /// Fix what stops a job working.
    Fix,
    /// Keep the radio's settings as this setup.
    Keep(&'static str),
    /// Put this setup back (after a yes).
    Restore(&'static str),
    /// Compare the radio with each kept setup.
    Compare,
    /// Turn auto mode on or off.
    Auto(bool),
    /// Enroll the radio in lab settings control, or leave it out.
    Enroll(bool),
    /// Put the model's Lab Stock on (after a yes), or (`true`) send the
    /// radio's settings as a Lab Stock proposal.
    Stock {
        /// Send a proposal instead.
        save: bool,
    },
    /// Standing alone: save the radio's settings as this program's lab
    /// profile (after a yes).
    ProfileSave(&'static str),
    /// Use this computer's FlexRadio, or stop using it.
    Flex(bool),
    /// VARA's receive audio louder (`true`) or quieter, one step.
    VaraReceive(bool),
    /// Answer question `number`.
    Answer {
        /// The question's number.
        number: u32,
        /// Yes or no.
        yes: bool,
    },
    /// Stop.
    Quit,
}

/// The lab's profiles the tray offers to put back, named for what the
/// radio is set up for. Locked: only a new build of the Agent changes them.
pub const SETUPS: [&str; 6] = ["VARA", "FT8", "JS8", "fldigi", "SSTV", "Data2G"];

/// The operator's own setups the tray offers to keep and put back, one
/// beside each of the lab's.
pub const MY_SETUPS: [&str; 6] = [
    "My VARA",
    "My FT8",
    "My JS8",
    "My fldigi",
    "My SSTV",
    "My Data2G",
];

/// Every setup the tray's Restore menu offers, in its order, with the name
/// shown and the name typed: the lab's profiles, then the operator's own.
#[must_use]
pub fn restore_menu() -> Vec<(String, &'static str)> {
    SETUPS
        .iter()
        .map(|name| (format!("{name} (lab profile)"), *name))
        .chain(MY_SETUPS.iter().map(|name| ((*name).to_owned(), *name)))
        .collect()
}

impl Choice {
    /// The line typed at `station`'s console.
    #[must_use]
    pub fn typed(&self) -> String {
        match self {
            Self::Fix => "fix".to_owned(),
            Self::Keep(name) => format!("keep {name}"),
            Self::Restore(name) => format!("restore {name}"),
            Self::Compare => "compare".to_owned(),
            Self::Auto(on) => format!("auto {}", if *on { "on" } else { "off" }),
            Self::Enroll(on) => format!("enroll {}", if *on { "on" } else { "off" }),
            Self::Flex(on) => format!("flex {}", if *on { "on" } else { "off" }),
            Self::VaraReceive(louder) => {
                format!("vara {}", if *louder { "louder" } else { "quieter" })
            }
            Self::Stock { save: false } => "stock".to_owned(),
            Self::Stock { save: true } => "stock save".to_owned(),
            Self::ProfileSave(program) => format!("profile save {program}"),
            Self::Answer { number, yes: true } => format!("yes {number}"),
            Self::Answer { yes: false, .. } => "no".to_owned(),
            Self::Quit => "quit".to_owned(),
        }
    }
}

/// The side of the tray's icon, in pixels.
const ICON_SIDE: usize = 32;

/// A Windows icon file (`.ico`), 32 by 32 pixels, of what `pixel` gives for
/// each column and row, from the top left: red, green, blue and alpha.
fn icon_of(pixel: impl Fn(usize, usize) -> [u8; 4]) -> Vec<u8> {
    let side = ICON_SIDE;
    let pixels = side * side * 4;
    // The mask: 1 bit a pixel, rows padded to 4 bytes. All clear: the
    // pixels' own alpha says what shows.
    let mask = side.div_ceil(32) * 4 * side;
    let image = 40 + pixels + mask;
    let mut file = Vec::with_capacity(22 + image);
    // ICONDIR: reserved, type 1 (icon), one image.
    file.extend_from_slice(&[0, 0, 1, 0, 1, 0]);
    // ICONDIRENTRY: width, height, no palette, reserved, 1 plane, 32 bits,
    // the image's size and where it starts.
    let side_byte = u8::try_from(side).unwrap_or(0);
    file.extend_from_slice(&[side_byte, side_byte, 0, 0, 1, 0, 32, 0]);
    file.extend_from_slice(&u32::try_from(image).unwrap_or(0).to_le_bytes());
    file.extend_from_slice(&22u32.to_le_bytes());
    // BITMAPINFOHEADER: its size, width, twice the height (colour then
    // mask), 1 plane, 32 bits, no compression, the image data's size.
    file.extend_from_slice(&40u32.to_le_bytes());
    file.extend_from_slice(&u32::try_from(side).unwrap_or(0).to_le_bytes());
    file.extend_from_slice(&u32::try_from(side * 2).unwrap_or(0).to_le_bytes());
    file.extend_from_slice(&[1, 0, 32, 0]);
    file.extend_from_slice(&0u32.to_le_bytes());
    file.extend_from_slice(&u32::try_from(pixels + mask).unwrap_or(0).to_le_bytes());
    file.extend_from_slice(&[0; 16]);
    // Rows go from the bottom up, each pixel blue, green, red, alpha.
    for row in (0..side).rev() {
        for column in 0..side {
            let [r, g, b, alpha] = pixel(column, row);
            file.extend_from_slice(&[b, g, r, alpha]);
        }
    }
    file.extend(std::iter::repeat_n(0, mask));
    file
}

/// `value` as a byte, rounded, held between 0 and 255.
fn byte(value: f64) -> u8 {
    // Between 0 and 255 after the clamp, so the cast keeps it whole.
    #[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)]
    let byte = value.round().clamp(0.0, 255.0) as u8;
    byte
}

/// A pixel's number as a position.
fn position(pixel: usize) -> f64 {
    u32::try_from(pixel).map_or(0.0, f64::from)
}

/// A Windows icon file (`.ico`) of one round light in `colour` (red, green,
/// blue), its edge smoothed through transparency.
#[must_use]
pub fn icon_file(colour: [u8; 3]) -> Vec<u8> {
    let centre = 15.5_f64;
    icon_of(|column, row| {
        let distance = (position(column) - centre).hypot(position(row) - centre);
        let alpha = byte((14.5 - distance).clamp(0.0, 1.0) * 255.0);
        // A darker ring round the edge, so the light shows on any taskbar.
        let [r, g, b] = if distance > 11.5 {
            colour.map(|c| c / 2)
        } else {
            colour
        };
        [r, g, b, alpha]
    })
}

/// How far `(x, y)` is from the line between `from` and `to`.
fn from_line((x, y): (f64, f64), from: (f64, f64), to: (f64, f64)) -> f64 {
    let (along_x, along_y) = (to.0 - from.0, to.1 - from.1);
    let along =
        ((x - from.0) * along_x + (y - from.1) * along_y) / (along_x * along_x + along_y * along_y);
    let along = along.clamp(0.0, 1.0);
    (x - from.0 - along * along_x).hypot(y - from.1 - along * along_y)
}

/// The colour of `LabLog`'s logo at `(x, y)` on its 64 by 64 drawing, with a
/// light in `light` at its lower right; nothing where it is clear. It is the
/// browser tab's drawing (`engine/src/loglab_engine/web/icons/favicon.svg`):
/// heavier lines and one arc, to read at 16 pixels.
fn logo_at(x: f64, y: f64, light: [u8; 3]) -> Option<[f64; 3]> {
    let from_light = (x - 51.0).hypot(y - 51.0);
    if from_light <= 12.0 {
        return Some(light.map(f64::from));
    }
    // A clear ring parts the light from the tile on any taskbar.
    if from_light <= 15.0 {
        return None;
    }
    // The tile: 4 to 60 each way, its corners rounded by 15.
    let past_x = ((x - 32.0).abs() - 13.0).max(0.0);
    let past_y = ((y - 32.0).abs() - 13.0).max(0.0);
    if past_x.hypot(past_y) > 15.0 {
        return None;
    }
    let at = (x, y);
    let letters = [
        ((15.0, 13.0), (15.0, 49.0)),
        ((15.0, 49.0), (31.0, 49.0)),
        ((29.0, 27.0), (29.0, 39.0)),
        ((29.0, 39.0), (49.0, 39.0)),
    ]
    .iter()
    .any(|&(from, to)| from_line(at, from, to) <= 4.0);
    // The arc: a quarter circle of 11 round (37, 27), with round ends.
    let arc = if x >= 37.0 && y <= 27.0 {
        ((x - 37.0).hypot(y - 27.0) - 11.0).abs() <= 3.0
    } else {
        (x - 37.0).hypot(y - 16.0) <= 3.0 || (x - 48.0).hypot(y - 27.0) <= 3.0
    };
    if letters || arc {
        return Some([255.0; 3]);
    }
    // Blue at the top left to violet at the bottom right.
    let along = ((x + y - 8.0) / 112.0).clamp(0.0, 1.0);
    let blend = |from: f64, to: f64| from + (to - from) * along;
    Some([blend(59.0, 138.0), blend(108.0, 77.0), blend(255.0, 255.0)])
}

/// A Windows icon file (`.ico`) of `LabLog`'s logo with a light in `colour`
/// (red, green, blue) at its lower right, its edges smoothed.
#[must_use]
pub fn logo_icon_file(colour: [u8; 3]) -> Vec<u8> {
    // Each pixel is the average of 8 by 8 points on the drawing, which is
    // two units to a pixel.
    const POINTS: usize = 8;
    icon_of(|column, row| {
        let mut sum = [0.0; 3];
        let mut shown = 0.0;
        for point in 0..POINTS * POINTS {
            let across = |pixel: usize, point: usize| {
                (position(pixel) + (position(point) + 0.5) / position(POINTS)) * 2.0
            };
            let x = across(column, point % POINTS);
            let y = across(row, point / POINTS);
            if let Some(colour) = logo_at(x, y, colour) {
                shown += 1.0;
                for (sum, part) in sum.iter_mut().zip(colour) {
                    *sum += part;
                }
            }
        }
        if shown == 0.0 {
            return [0; 4];
        }
        let [r, g, b] = sum.map(|part| byte(part / shown));
        [r, g, b, byte(shown / position(POINTS * POINTS) * 255.0)]
    })
}

/// Quotes `option` for a Windows command line, if it needs it, following
/// Microsoft's rules for how programs split their command line
/// (`CommandLineToArgvW`): backslashes before the closing quote are
/// doubled.
///
/// # Errors
///
/// The option holds a quotation mark.
pub fn quoted(option: &str) -> Result<String, String> {
    if option.contains('"') {
        return Err(format!("an option can't hold a quotation mark: {option}"));
    }
    if !option.is_empty() && !option.contains(char::is_whitespace) {
        return Ok(option.to_owned());
    }
    let trailing = option.len() - option.trim_end_matches('\\').len();
    Ok(format!("\"{option}{}\"", "\\".repeat(trailing)))
}

#[cfg(test)]
mod tests {
    use super::{
        Choice, Grouper, Light, MY_SETUPS, Said, classify, flex_balloon, flex_state, icon_file,
        log_since, log_tail, logo_icon_file, newest_first, question_box, quoted, restore_menu,
        status, track_programs,
    };

    /// Every event `lines` make, in order.
    fn grouped(lines: &[&str]) -> Vec<String> {
        let mut grouper = Grouper::default();
        let mut events: Vec<String> = lines.iter().filter_map(|l| grouper.push(l)).collect();
        events.extend(grouper.flush());
        events
    }

    #[test]
    fn groups_each_event_with_the_lines_under_it() {
        let events = grouped(&[
            "Found: Icom IC-7300 on COM5 (USB serial IC-7300_02065962), at 115200 baud.",
            "Radio settings: DATA MOD is MIC. VARA transmits silence.",
            "  -> The Agent can set it to USB: it asks below.",
            "Radio settings: the Agent can fix what stops a job working.",
            "  DATA MOD: MIC -> USB",
            "-> Type yes to set it; anything else leaves the radio as it is. (question 1)",
            "04:31:02Z  radio: 14.105000 MHz DATA-USB, receiving",
            "04:31:09Z  asked to stop transmitting: unkeyed after 5.3 s; peak Po 100%",
            "           -> ALC went over a third of its scale.",
        ]);
        assert_eq!(events.len(), 5, "{events:#?}");
        assert_eq!(
            events[1],
            "Radio settings: DATA MOD is MIC. VARA transmits silence.\n  -> The Agent can set it to USB: it asks below."
        );
        assert_eq!(events[3], "radio: 14.105000 MHz DATA-USB, receiving");
        assert_eq!(
            events[4],
            "asked to stop transmitting: unkeyed after 5.3 s; peak Po 100%\n-> ALC went over a third of its scale."
        );
    }

    #[test]
    fn reads_the_radio_and_questions() {
        assert_eq!(
            classify("radio: 14.105000 MHz DATA-USB, transmitting"),
            Said::Radio(
                Light::Transmitting,
                "14.105000 MHz DATA-USB, transmitting".to_owned()
            )
        );
        assert!(matches!(
            classify("radio: 14.105000 MHz DATA-USB, receiving"),
            Said::Radio(Light::Receiving, _)
        ));
        assert!(matches!(
            classify("radio: can't be read (no answer to 03 within 300 ms)"),
            Said::Radio(Light::Waiting, _)
        ));
        assert!(matches!(
            classify(
                "waiting for the radio: no radio's USB serial port is on this computer.\n-> ..."
            ),
            Said::Waiting(_)
        ));
        assert_eq!(
            classify("Found: Icom IC-7300 on COM5, at 115200 baud."),
            Said::Found("Icom IC-7300 on COM5, at 115200 baud".to_owned())
        );
        let asked = classify(
            "ALC peaked at 70% of its scale: lower USB MOD Level from 128 of 255 (50%) to 102 of 255 (40%).\n\
             -> Type yes to set it, then transmit again to see the new ALC; anything else leaves the radio as it is. (question 4)",
        );
        let Said::Question {
            number,
            about,
            yes_does,
        } = asked
        else {
            unreachable!("a question: {asked:?}")
        };
        assert_eq!(number, 4);
        assert!(about.starts_with("ALC peaked at 70%"), "{about}");
        assert!(!about.contains("Type yes"), "{about}");
        assert_eq!(yes_does, "set it");
        assert_eq!(
            question_box(&about, &yes_does).lines().last(),
            Some("No: leave the radio as it is.")
        );
        let restore = classify(
            "putting back setup VARA changes 2 settings:\n  DATA MOD: MIC -> USB\n\
             -> Type yes to put them back on the radio; anything else leaves it as it is. (question 7)",
        );
        assert!(matches!(
            restore,
            Said::Question { number: 7, ref yes_does, .. } if yes_does == "put them back on the radio"
        ));
        // A line that only mentions yes, with no number, isn't a question.
        assert!(matches!(
            classify("nothing is waiting for a yes."),
            Said::Other(_)
        ));
    }

    #[test]
    fn keeps_two_weeks_of_log_newest_first() {
        let log = "2026-10-01T00:00:00Z  old\n2026-10-01T00:00:00Z  old too\n\
                   2026-10-29T22:48:12Z  Found: Icom IC-7300\n  continued\n\
                   2026-10-30T00:17:11Z  radio: receiving\n";
        let kept = log_since(log, "2026-10-16T00:31:00Z");
        assert_eq!(
            kept,
            "2026-10-29T22:48:12Z  Found: Icom IC-7300\n  continued\n\
             2026-10-30T00:17:11Z  radio: receiving\n"
        );
        assert_eq!(log_since(log, "2026-09-01T00:00:00Z"), log);
        assert_eq!(log_tail(log, 1000), log);
        assert_eq!(
            log_tail(log, 80),
            "2026-10-30T00:17:11Z  radio: receiving\n"
        );
        assert_eq!(
            newest_first(&kept),
            "2026-10-30T00:17:11Z  radio: receiving\r\n  continued\r\n\
             2026-10-29T22:48:12Z  Found: Icom IC-7300\r\n"
        );
    }

    #[test]
    fn says_which_programs_use_the_radio() {
        let mut programs = Vec::new();
        assert_eq!(
            status(
                "Icom IC-7300: ",
                "14.265000 MHz DATA-USB, receiving",
                &programs
            ),
            "Icom IC-7300: 14.265000 MHz DATA-USB, receiving\nNo program is connected."
        );
        track_programs(
            "a program connected (127.0.0.1:61551): VarAC.exe",
            &mut programs,
        );
        track_programs("a program connected (127.0.0.1:61560)", &mut programs);
        assert_eq!(
            status("", "receiving", &programs),
            "receiving\nConnected: VarAC.exe, a program."
        );
        assert_eq!(
            track_programs("a program disconnected (127.0.0.1:61551)", &mut programs),
            Some("VarAC.exe".to_owned())
        );
        track_programs("asked to tune to 14.074000 MHz: done", &mut programs);
        assert_eq!(
            programs,
            vec![("127.0.0.1:61560".to_owned(), "a program".to_owned())]
        );
        track_programs("a program disconnected (127.0.0.1:61560)", &mut programs);
        assert!(programs.is_empty());
    }

    #[test]
    fn the_flexradio_is_on_or_off_as_station_says() {
        assert_eq!(
            flex_state("FlexRadio: on. Programs record \"Line (LabLog Radio)\"..."),
            Some(true)
        );
        assert_eq!(
            flex_state("FlexRadio: off, lost: its audio stopped.\n-> Open SmartSDR."),
            Some(false)
        );
        assert_eq!(
            flex_state("FlexRadio: off; its slice is put back as it was."),
            Some(false)
        );
        assert_eq!(
            flex_state("FlexRadio: looking for the one SmartSDR uses"),
            None
        );
        assert_eq!(
            flex_state("FlexRadio: ready to use: it starts when a radio program does."),
            Some(true)
        );
        assert_eq!(
            flex_state("FlexRadio: let go, no radio program has been open for 20 s."),
            None
        );
        assert_eq!(flex_state("radio: 14.074000 MHz USB"), None);
    }

    #[test]
    fn flex_balloons_only_when_the_operator_is_needed() {
        for quiet in [
            "FlexRadio: asked to stop using it.",
            "FlexRadio: ready to use: opening a radio program starts it.",
            "FlexRadio: starting it: VarAC.exe opened.",
            "FlexRadio: on. Programs record LabLog Radio's Line, play to its Speakers.",
            "FlexRadio: let go: SmartSDR closed and no radio program is open.",
            "FlexRadio: off; its slice is put back as it was.",
            "FlexRadio: waiting: SmartSDR isn't connected yet",
            "FlexRadio: looking for the one SmartSDR uses on this computer...",
        ] {
            assert_eq!(flex_balloon(quiet), None, "{quiet}");
        }
        assert_eq!(
            flex_balloon(
                "FlexRadio: off, it couldn't be used: is SmartSDR connected? (waited 120 s)\n\
                 -> Open SmartSDR on this computer with one slice, then use the FlexRadio again."
            ),
            Some(
                "FlexRadio: off, it couldn't be used: is SmartSDR connected? (waited 120 s)"
                    .to_owned()
            )
        );
        assert!(
            flex_balloon("FlexRadio: off, lost: its audio stopped.\n-> Open SmartSDR.").is_some()
        );
        assert!(flex_balloon("FlexRadio: VOX is on in SmartSDR, so any sound keys it.").is_some());
        assert!(
            flex_balloon("FlexRadio: WSJT-X is open with other sound devices, and keeps them.")
                .is_some()
        );
    }

    #[test]
    fn balloons_only_for_a_program_or_a_lost_radio() {
        assert_eq!(
            classify("a program connected (127.0.0.1:57447): VarAC.exe").balloon(),
            Some("VarAC.exe is using the radio.".to_owned())
        );
        assert_eq!(
            classify("a program connected (127.0.0.1:57447)").balloon(),
            None
        );
        assert_eq!(
            classify(
                "asked to stop transmitting: unkeyed after 5.3 s; peak Po 100%, ALC 92%\n\
                 -> ALC went over a third of its scale."
            )
            .balloon(),
            None
        );
        assert_eq!(
            classify("ALC peaked at 70%.\nAuto mode: fixed 1 of 1 setting.").balloon(),
            None
        );
        assert_eq!(
            classify("Lab profile: VarAC.exe started, so the VARA profile goes on.").balloon(),
            None
        );
        assert_eq!(
            classify("Radio lost: it hasn't answered for 15 s (unplugged).\n-> Plug it in.")
                .balloon(),
            Some("Radio lost: it hasn't answered for 15 s (unplugged).".to_owned())
        );
    }

    /// RFCHAT's three quick connections as Data2G closes pop one balloon,
    /// and its going a moment later none; later, it says so again.
    #[test]
    fn one_balloon_per_program_however_many_connections() {
        use super::{PROGRAM_BALLOON_GAP, ProgramBalloons, track_programs};
        let start = std::time::Instant::now();
        let mut programs = Vec::new();
        let mut balloons = ProgramBalloons::default();
        let mut said = Vec::new();
        let mut step = |event: &str, seconds: u64, programs: &mut Vec<(String, String)>| {
            let gone = track_programs(event, programs);
            let now = start + std::time::Duration::from_secs(seconds);
            if let Some(text) = balloons.balloon(event, gone.as_deref(), programs, now) {
                said.push(text);
            }
        };
        step(
            "a program connected (127.0.0.1:1): rfchat.exe",
            0,
            &mut programs,
        );
        step(
            "a program connected (127.0.0.1:2): rfchat.exe",
            0,
            &mut programs,
        );
        step("a program disconnected (127.0.0.1:2)", 1, &mut programs);
        step(
            "a program connected (127.0.0.1:3): rfchat.exe",
            1,
            &mut programs,
        );
        step("a program disconnected (127.0.0.1:3)", 1, &mut programs);
        step("a program disconnected (127.0.0.1:1)", 2, &mut programs);
        let later = PROGRAM_BALLOON_GAP.as_secs() + 5;
        step(
            "a program connected (127.0.0.1:4): rfchat.exe",
            later,
            &mut programs,
        );
        step(
            "a program disconnected (127.0.0.1:4)",
            later * 2 + 1,
            &mut programs,
        );
        assert_eq!(
            said,
            [
                "rfchat.exe is using the radio.",
                "rfchat.exe is using the radio.",
                "rfchat.exe is no longer using the radio.",
            ]
        );
    }

    #[test]
    fn the_hover_text_has_the_version_number_alone() {
        let short = super::short_version();
        assert!(short.starts_with("0.2."), "{short}");
        assert!(!short.contains(' '), "{short}");
        assert!(crate::VERSION.starts_with(short));
    }

    #[test]
    fn types_what_the_menu_chose() {
        assert_eq!(Choice::Keep("My VARA").typed(), "keep My VARA");
        let menu = restore_menu();
        assert_eq!(menu.len(), 12);
        assert_eq!(menu[0], ("VARA (lab profile)".to_owned(), "VARA"));
        assert_eq!(menu[5], ("Data2G (lab profile)".to_owned(), "Data2G"));
        assert_eq!(menu[6], ("My VARA".to_owned(), "My VARA"));
        for name in MY_SETUPS {
            assert!(crate::engine::check_setup_name(name).is_ok(), "{name}");
        }
        assert_eq!(Choice::Restore("FT8").typed(), "restore FT8");
        assert_eq!(Choice::Auto(true).typed(), "auto on");
        assert_eq!(Choice::Enroll(false).typed(), "enroll off");
        assert_eq!(Choice::Flex(true).typed(), "flex on");
        assert_eq!(Choice::Flex(false).typed(), "flex off");
        assert_eq!(Choice::VaraReceive(true).typed(), "vara louder");
        assert_eq!(Choice::VaraReceive(false).typed(), "vara quieter");
        assert_eq!(Choice::Stock { save: false }.typed(), "stock");
        assert_eq!(Choice::Stock { save: true }.typed(), "stock save");
        assert_eq!(Choice::ProfileSave("VARA").typed(), "profile save VARA");
        assert_eq!(
            Choice::Answer {
                number: 3,
                yes: true
            }
            .typed(),
            "yes 3"
        );
        assert_eq!(
            Choice::Answer {
                number: 3,
                yes: false
            }
            .typed(),
            "no"
        );
        assert_eq!(Choice::Quit.typed(), "quit");
    }

    #[test]
    fn makes_a_round_icon() {
        let file = icon_file(Light::Receiving.colour());
        assert_eq!(
            &file[..6],
            &[0, 0, 1, 0, 1, 0],
            "an icon file with one image"
        );
        assert_eq!(file[6], 32);
        let size = u32::from_le_bytes([file[14], file[15], file[16], file[17]]);
        assert_eq!(file.len(), 22 + size as usize);
        assert_eq!(file.len(), 22 + 40 + 32 * 32 * 4 + 32 * 4);
        let pixel = |row: usize, column: usize| {
            // Rows are stored bottom up.
            let at = 22 + 40 + ((31 - row) * 32 + column) * 4;
            [file[at], file[at + 1], file[at + 2], file[at + 3]]
        };
        assert_eq!(pixel(0, 0)[3], 0, "a corner is clear");
        assert_eq!(
            pixel(16, 16),
            [0x43, 0xa0, 0x2e, 255],
            "the middle is green"
        );
    }

    #[test]
    fn makes_the_logo_with_each_light_in_its_corner() {
        for light in Light::ALL {
            let [red, green, blue] = light.colour();
            let file = logo_icon_file(light.colour());
            assert_eq!(file.len(), 22 + 40 + 32 * 32 * 4 + 32 * 4);
            let pixel = |column: usize, row: usize| {
                let at = 22 + 40 + ((31 - row) * 32 + column) * 4;
                [file[at], file[at + 1], file[at + 2], file[at + 3]]
            };
            assert_eq!(pixel(0, 0)[3], 0, "a corner is clear");
            assert_eq!(pixel(25, 25), [blue, green, red, 255], "{light:?}");
            assert_eq!(pixel(7, 15), [255; 4], "the first L is white");
            assert_eq!(pixel(18, 19), [255; 4], "the second L is white");
            let [b, _, r, alpha] = pixel(11, 10);
            assert_eq!((b, alpha), (255, 255), "the tile is blue");
            assert!(r < 138, "the tile is blue, not white: {r}");
        }
    }

    #[test]
    fn quotes_options_for_the_command_line() {
        assert_eq!(quoted("--civ").as_deref(), Ok("--civ"));
        assert_eq!(
            quoted(r"C:\LabLog\FL 1.key").as_deref(),
            Ok(r#""C:\LabLog\FL 1.key""#)
        );
        assert_eq!(quoted(r"C:\My Keys\").as_deref(), Ok(r#""C:\My Keys\\""#));
        assert_eq!(quoted("").as_deref(), Ok(r#""""#));
        assert!(quoted("say \"hi\"").is_err());
    }
}
