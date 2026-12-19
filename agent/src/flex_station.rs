// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

//! `station` with this computer's FlexRadio instead of a radio on a port,
//! while the operator wants it (`flex on`, the tray's "Use FlexRadio").
//! Ticking it only arms it: the FlexRadio (SmartSDR first, if it isn't
//! open) is started when a radio program starts, and let go once none
//! has been open for a while ([`run`]). In use, as `FlexTest` proved it:
//!
//! - The Agent's own sound card, "LabLog Radio" ([`Plugged`]), plugged in
//!   when the station starts and kept until it stops, so a program opened
//!   before the FlexRadio is used already sees it.
//! - The slice SmartSDR on this computer owns, its receive audio into the
//!   card's input and what programs play to the card's output out to the
//!   radio when it transmits, with the Agent's automatic levels
//!   (`flex_rx`, `flex_levels`).
//! - Programs' rig control of that slice on the station's `rigctld`
//!   address, with the Agent's PTT rules (`rigctld_server::Shared`), over
//!   a second connection bound to SmartSDR and kept to its slice
//!   (`flex::FlexRadio::bind_to`).
//! - WSJT-X, `JS8Call`, fldigi, MMSSTV and VARA set up to the card, as
//!   each is closed (`programs`); one that is open is told about.
//! - Data2G's setup on the slice and transmitter (`flex_program`), once
//!   as Data2G takes the radio, put back when it lets go.
//!
//! `flex off`, quit, or losing the radio stops it: rig control first
//! (unkeying the radio if a program has it keyed), then the audio, and the
//! slice's DAX settings are put back as they were (Principle X).

use std::net::SocketAddr;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, mpsc};
use std::time::{Duration, Instant};

use crate::flex::FlexRadio;
use crate::flex_find::{LISTEN, discover, here_toward};
use crate::flex_rx::{FlexRx, Wait, pick};
use crate::programs::Sound;
use crate::rigctld_server::{Server, Shared, Source};
use crate::sound_card::{Feed, NAME as CARD, RX, TX, card_side};
use crate::sound_card_windows::Card;

/// The card's input and output as Windows names them now (see
/// `sound_card::card_side`), if Windows shows both.
fn card_names() -> Option<(String, String)> {
    let (recording, playing) = crate::audio_windows::device_names();
    Some((card_side(&recording, RX)?, card_side(&playing, TX)?))
}

/// How often the log hears how the FlexRadio's audio is doing.
const STATUS_EVERY: Duration = Duration::from_mins(1);

/// "LabLog Radio", plugged in or not, and what feeds it.
pub struct Plugged {
    feed: Arc<Feed>,
    card: Option<Card>,
}

impl Plugged {
    /// Plugs in the card, saying how that went; standing alone
    /// (`RadioAgent`), it isn't, and the FlexRadio isn't offered.
    pub fn plug_in() -> Self {
        let feed = Arc::new(Feed::default());
        if crate::product::current().standalone {
            return Self { feed, card: None };
        }
        let card = match Card::plug_in(Arc::clone(&feed)) {
            Ok(card) => {
                println!(
                    "{CARD}: plugged in (usbip port {}), for the FlexRadio: programs record \
                     its {RX} side and play to its {TX} side.",
                    card.port().unwrap_or_default()
                );
                Some(card)
            }
            Err(why) => {
                println!("{CARD}: not plugged in ({why}), so the FlexRadio can't be used.");
                None
            }
        };
        Self { feed, card }
    }
}

impl Plugged {
    /// Whether the card is plugged in.
    pub fn is_plugged_in(&self) -> bool {
        self.card.is_some()
    }
}

impl Drop for Plugged {
    fn drop(&mut self) {
        self.feed.disconnect();
        if let Some(mut card) = self.card.take() {
            match card.unplug() {
                Ok(()) => println!("{CARD}: unplugged."),
                Err(why) => println!("{CARD}: couldn't unplug it ({why})."),
            }
        }
    }
}

/// While `flex` is ticked (and `running`): armed, the FlexRadio is
/// started only when a radio program starts (the panel's `launch` asks,
/// or one is seen open), and let go again once no radio program has been
/// open for [`LET_GO_AFTER`] (brian, 2026-11-28 17:28Z: "just because i
/// checked use flex... does not mean i want it to start. i want it to
/// start flex when i start one of the radio apps"). Turns `flex` false
/// itself if the radio can't be used or is lost, so the tray unticks it.
pub fn run(
    plugged: &Plugged,
    listen: SocketAddr,
    limit: Duration,
    running: &AtomicBool,
    flex: &AtomicBool,
    vara_db: &AtomicU64,
) {
    let still = || flex.load(Ordering::SeqCst) && running.load(Ordering::SeqCst);
    while still() {
        crate::launch::say(&records(), crate::launch::Flex::Armed);
        let mut looked: Option<Instant> = None;
        let wanted = loop {
            if !still() {
                break None;
            }
            if crate::launch::take_request(&records()) {
                break Some("a radio program is starting".to_owned());
            }
            if looked.is_none_or(|at| at.elapsed() >= LOOK_FOR_PROGRAMS) {
                looked = Some(Instant::now());
                if crate::station::ProgramsOpen::now().any_open() {
                    break Some("a radio program is open".to_owned());
                }
            }
            std::thread::sleep(LOOK_EVERY);
        };
        let Some(why) = wanted else { break };
        crate::print_event(&format!("FlexRadio: starting it: {why}."));
        crate::launch::say(&records(), crate::launch::Flex::Wanted);
        session(plugged, listen, limit, running, flex, vara_db);
    }
    if !flex.load(Ordering::SeqCst) || !running.load(Ordering::SeqCst) {
        crate::launch::say(&records(), crate::launch::Flex::Off);
    }
}

/// How long no radio program may be open, and no program connected to rig
/// control, before the FlexRadio is let go.
const LET_GO_AFTER: Duration = Duration::from_secs(20);
/// How often an armed Agent looks for an open radio program.
const LOOK_FOR_PROGRAMS: Duration = Duration::from_secs(2);
/// How often an armed Agent looks for a request.
const LOOK_EVERY: Duration = Duration::from_millis(250);

/// Uses this computer's FlexRadio until `flex` or `running` turns false,
/// the radio is lost, or no radio program has been open (nor any program
/// connected to rig control) for [`LET_GO_AFTER`], then lets go of it.
fn session(
    plugged: &Plugged,
    listen: SocketAddr,
    limit: Duration,
    running: &AtomicBool,
    flex: &AtomicBool,
    vara_db: &AtomicU64,
) {
    let Some(rig) = start_waiting(plugged, listen, limit, running, flex) else {
        flex.store(false, Ordering::SeqCst);
        crate::launch::say(&records(), crate::launch::Flex::Off);
        return;
    };
    let Rig {
        rx,
        server,
        shared,
        heard,
    } = rig;
    let names = card_names();
    let sound = names
        .as_ref()
        .map(|(input, output)| Sound { input, output });
    match sound {
        Some(sound) => {
            println!(
                "FlexRadio: programs record \"{}\" and play to \"{}\".",
                sound.input, sound.output
            );
            tell_open_programs(sound);
            set_up(sound, server.address());
        }
        None => crate::print_event(&format!(
            "FlexRadio: Windows doesn't show {CARD}'s input and output, so programs were \
             left as they are."
        )),
    }
    // Rig control listens and the programs are set up: the panel's
    // programs may start.
    crate::launch::say(&records(), crate::launch::Flex::Ready);
    let on_air = shared.on_air();
    let mut open = crate::station::ProgramsOpen::now();
    let mut told = Instant::now();
    let serving = AtomicBool::new(true);
    let mut lost = false;
    let mut idle = false;
    let mut in_use = Instant::now();
    // Whether Data2G's setup is on the radio (see `flex_program`).
    let mut set_up_for_data2g = false;
    crate::show_until_stopped(shared.as_ref(), &heard, &serving, || {
        if let Some(closed) = open.closed_since() {
            crate::print_event(&format!(
                "{closed} closed, so the Agent sets up the programs that are closed now."
            ));
            if let Some(sound) = sound {
                set_up(sound, server.address());
            }
        } else if crate::sends_as::take_changed()
            && let Some(sound) = sound
        {
            crate::programs::set_up_for(sound, server.address(), crate::winlink::Tuning::Agent);
        }
        // Data2G (by itself or started by RFCHAT) gets its setup once as it
        // takes the radio, and it is put back once Data2G has closed and
        // no program is connected to rig control (RFCHAT keeps its
        // connection while it starts Data2G again).
        let data2g = open.is_open(crate::flex_program::DATA2G);
        if data2g && !set_up_for_data2g {
            set_up_for_data2g = true;
            rx.set_up_for(crate::flex_program::DATA2G, records());
        } else if set_up_for_data2g && !data2g && server.clients() == 0 {
            set_up_for_data2g = false;
            crate::print_event(
                "FlexRadio: Data2G let go, so its setup is put back as the slice was.",
            );
            rx.put_back_setup();
        }
        for note in rx.setup_notes() {
            crate::print_event(&note);
        }
        aim_receive(
            &rx,
            open.vara_open(),
            f64::from_bits(vara_db.load(Ordering::SeqCst)),
        );
        if told.elapsed() >= STATUS_EVERY {
            told = Instant::now();
            println!("Flex audio: {}", status(&rx, &plugged.feed));
            println!("Flex levels: {}", rx.levels.describe());
        }
        lost = !rx.connected();
        // In use while a radio program is open, the radio is on the air,
        // or a program is connected to rig control: RFCHAT keeps its
        // connection while it closes and starts Data2G again, and the
        // FlexRadio was let go under it 20 s after Data2G closed (FL-1,
        // 2026-12-16, 20:39:48Z Data2G closed, 20:40:08Z let go, RFCHAT
        // connected since 20:26:08Z).
        if open.any_open() || on_air.load(Ordering::SeqCst) || server.clients() > 0 {
            in_use = Instant::now();
        }
        idle = in_use.elapsed() >= LET_GO_AFTER;
        let off = !flex.load(Ordering::SeqCst) && !on_air.load(Ordering::SeqCst);
        if lost || off || idle || !running.load(Ordering::SeqCst) {
            serving.store(false, Ordering::SeqCst);
        }
    });
    // Rig control first, unkeying the radio if a program has it keyed.
    drop(server);
    for note in heard.try_iter() {
        crate::print_event(&note);
    }
    plugged.feed.disconnect();
    for done in rx.stop() {
        println!("FlexRadio: {done}");
    }
    // SmartSDR closed with no radio program open: the operator is done,
    // so the Agent stays armed. With one still open, it unticks rather
    // than start SmartSDR again behind the operator's back.
    let lost_in_use = lost && crate::station::ProgramsOpen::now().any_open();
    ended(lost, lost_in_use, idle, flex);
}

/// Says how a session ended, for the panel's `launch` and the tray. When
/// the radio was `lost` while a radio program was open (`lost_in_use`),
/// unticks `flex`; lost with none open, it stays armed.
fn ended(lost: bool, lost_in_use: bool, idle: bool, flex: &AtomicBool) {
    if lost_in_use {
        flex.store(false, Ordering::SeqCst);
    }
    crate::launch::say(
        &records(),
        if flex.load(Ordering::SeqCst) {
            crate::launch::Flex::Armed
        } else {
            crate::launch::Flex::Off
        },
    );
    if lost_in_use {
        crate::print_event(
            "FlexRadio: off, lost: its audio stopped (SmartSDR closed, or the radio went) \
             while a radio program was open.\n\
             -> Open SmartSDR, then use the FlexRadio again.",
        );
    } else if lost && flex.load(Ordering::SeqCst) {
        crate::print_event(
            "FlexRadio: let go: SmartSDR closed and no radio program is open; its slice is \
             put back as it was. Opening a radio program starts it again.",
        );
    } else if idle && flex.load(Ordering::SeqCst) {
        crate::print_event(&format!(
            "FlexRadio: let go, no radio program has been open or connected for {} s; its \
             slice is put back as it was. Opening a radio program starts it again.",
            LET_GO_AFTER.as_secs()
        ));
    } else {
        crate::print_event("FlexRadio: off; its slice is put back as it was.");
    }
}

/// Aims the receive audio for the programs open: VARA's louder target
/// while a burst modem is open (VARA, for `VarAC` or Winlink Express, or
/// Data2G), else WSJT-X's.
/// Logged when it moves.
fn aim_receive(rx: &FlexRx, vara: bool, vara_db: f64) {
    let target = if vara {
        vara_db
    } else {
        crate::flex_levels::WSJTX_NOISE_DB
    };
    let look_back = if vara {
        crate::flex_levels::VARA_LOOK_BACK_S
    } else {
        crate::flex_levels::RX_LOOK_BACK_S
    };
    let Ok(mut level) = rx.levels.rx.lock() else {
        return;
    };
    if (level.look_back_s() - look_back).abs() > f64::EPSILON {
        level.set_look_back_s(look_back);
    }
    if (level.target_db() - target).abs() > f64::EPSILON {
        level.set_target_db(target);
        let why = if vara {
            "VARA or Data2G is open"
        } else {
            "neither VARA nor Data2G is open"
        };
        println!(
            "Flex levels: band noise now aimed at {target:.0} dB on WSJT-X's scale, from the quietest moment of the last {look_back:.0} s ({why})."
        );
    }
}

/// Sets up the closed programs, VARA among them, for `sound` and rig
/// control at `radio`.
fn set_up(sound: Sound<'_>, radio: SocketAddr) {
    crate::station::vara_for(sound);
    crate::programs::set_up_for(sound, radio, crate::winlink::Tuning::Agent);
}

/// The FlexRadio in use: its audio, and programs' rig control of it.
struct Rig {
    rx: FlexRx,
    server: Server,
    shared: Arc<Shared>,
    heard: mpsc::Receiver<String>,
}

/// How long the Agent waits for SmartSDR to connect with a slice (having
/// started it if it wasn't open) before giving up on the FlexRadio.
const SMARTSDR_WAIT: Duration = Duration::from_mins(2);
/// How often it looks again meanwhile.
const LOOK_AGAIN: Duration = Duration::from_secs(2);

/// The Agent's records folder, where the panel's `launch` reads how the
/// FlexRadio stands.
fn records() -> std::path::PathBuf {
    crate::station::records_folder()
}

/// [`start`], first starting SmartSDR if it isn't open, and trying again
/// while SmartSDR connects and opens its slice, for up to
/// [`SMARTSDR_WAIT`] while the FlexRadio is still wanted; says why if it
/// gives up.
fn start_waiting(
    plugged: &Plugged,
    listen: SocketAddr,
    limit: Duration,
    running: &AtomicBool,
    flex: &AtomicBool,
) -> Option<Rig> {
    let failed = |why: &str| {
        crate::print_event(&format!(
            "FlexRadio: off, it couldn't be used: {why}\n\
             -> Open SmartSDR on this computer with one slice, then use the FlexRadio again."
        ));
    };
    if plugged.card.is_none() {
        failed(&format!("{CARD} isn't plugged in (Open log says why)"));
        return None;
    }
    crate::print_event("FlexRadio: looking for the one SmartSDR uses on this computer...");
    let began = Instant::now();
    let mut started_smartsdr = false;
    let said = std::cell::RefCell::new(String::new());
    let say = |why: &str| {
        if *said.borrow() != why {
            crate::print_event(&format!("FlexRadio: waiting: {why}"));
            why.clone_into(&mut said.borrow_mut());
        }
    };
    loop {
        let wanted = || flex.load(Ordering::SeqCst) && running.load(Ordering::SeqCst);
        let wait = Wait {
            until: began + SMARTSDR_WAIT,
            wanted: &wanted,
            say: &say,
        };
        let why = match start(plugged, listen, limit, &wait) {
            Ok(rig) => return Some(rig),
            Err(why) => why,
        };
        if !started_smartsdr && crate::settings_file::running("SmartSDR.exe") == Ok(false) {
            started_smartsdr = true;
            match crate::smartsdr::start() {
                Ok(exe) => crate::print_event(&format!(
                    "FlexRadio: SmartSDR wasn't open, so the Agent started it ({}); waiting for \
                     it to connect with a slice...",
                    exe.display()
                )),
                Err(error) => {
                    failed(&format!(
                        "{why}; SmartSDR isn't open and couldn't be started: {error}"
                    ));
                    return None;
                }
            }
        } else {
            say(&why);
        }
        let gave_up = began.elapsed() >= SMARTSDR_WAIT;
        if gave_up || !flex.load(Ordering::SeqCst) || !running.load(Ordering::SeqCst) {
            if gave_up {
                failed(&format!("{why} (waited {} s)", SMARTSDR_WAIT.as_secs()));
            }
            return None;
        }
        std::thread::sleep(LOOK_AGAIN);
    }
}

/// Finds this computer's FlexRadio, starts its audio into the card and
/// serves its rig control on `listen`, or says why it couldn't.
fn start(
    plugged: &Plugged,
    listen: SocketAddr,
    limit: Duration,
    wait: &Wait,
) -> Result<Rig, String> {
    let (radio, owner, model) = discover(LISTEN).and_then(|heard| pick(&heard, here_toward))?;
    let rx = FlexRx::start_waiting(radio, owner, wait)?;
    let (notes, heard) = mpsc::channel();
    let control = FlexRadio::open(&radio.to_string())
        .map_err(|error| error.0)
        .and_then(|mut control| {
            control
                .bind_to(&rx.client_id, rx.slice.number)
                .map_err(|error| error.0)?;
            Ok(control)
        });
    let control = match control {
        Ok(control) => control,
        Err(why) => {
            let _ = rx.stop();
            return Err(format!("its rig control: {why}"));
        }
    };
    let shared = Arc::new(Shared::with_transmit(Box::new(control), limit).with_notes(notes));
    let server = match Server::start(listen, Arc::clone(&shared) as Arc<dyn Source>) {
        Ok(server) => server,
        Err(why) => {
            let _ = rx.stop();
            return Err(format!("rig control can't listen on {listen}: {why}"));
        }
    };
    plugged
        .feed
        .connect(Arc::clone(&rx.buffer), Arc::clone(&rx.transmit));
    println!(
        "Found: FlexRadio {model}, slice {} at {}.",
        rx.slice.letter,
        radio.ip()
    );
    if rx.vox {
        crate::print_event(
            "FlexRadio: VOX is on in SmartSDR, so any sound played to LabLog Radio keys the \
             radio. Turn VOX off in SmartSDR for digital programs.",
        );
    }
    if rx.slice.of > 1 {
        crate::print_event(&format!(
            "FlexRadio: SmartSDR here has {} slices open; the Agent uses slice {} (the \
             transmit slice, else the active one).",
            rx.slice.of, rx.slice.letter
        ));
    }
    println!(
        "FlexRadio: on. Programs record {CARD}'s {RX}, play to its {TX}, and tune and key \
         slice {} at {} (WSJT-X: Rig Hamlib NET rigctl, PTT Method CAT): one at a time, for at \
         most {} s at once. Audio streams: receive 0x{:08X}, transmit 0x{:08X} (the slice was \
         on DAX channel {}; transmit DAX was {}).",
        rx.slice.letter,
        server.address(),
        limit.as_secs(),
        rx.streams.rx,
        rx.streams.tx,
        rx.slice.dax_before,
        rx.slice.tx_dax_before,
    );
    Ok(Rig {
        rx,
        server,
        shared,
        heard,
    })
}

/// How the FlexRadio's audio is doing, for the log.
fn status(rx: &FlexRx, feed: &Feed) -> String {
    let peak = rx
        .buffer
        .take_peak_dbfs()
        .map_or_else(|| "silent".to_owned(), |db| format!("peak {db:.1} dBFS"));
    let tx_peak = rx.transmit.take_peak_dbfs().map_or_else(
        || "programs played silence".to_owned(),
        |db| format!("programs' peak {db:.1} dBFS"),
    );
    let listening = if feed.recording() {
        "a program is recording"
    } else {
        "no program recording"
    };
    format!(
        "{listening}; {} packets in, {peak}, {} ms waiting, {} dropouts, {} dropped, {} refused; \
         {} packets out, {tx_peak}, {} ms waiting to go",
        rx.counts.packets.load(Ordering::Relaxed),
        rx.buffer.level().as_millis(),
        rx.buffer.gaps(),
        rx.buffer.dropped(),
        rx.counts.refused.load(Ordering::Relaxed),
        rx.counts.sent.load(Ordering::Relaxed),
        rx.transmit.level().as_millis(),
    )
}

/// Tells the operator about each of WSJT-X and `JS8Call` that is open with
/// other sound devices than `sound`: it keeps them until it closes.
fn tell_open_programs(sound: Sound<'_>) {
    for (app, image) in [("WSJT-X", "wsjtx.exe"), ("JS8Call", "js8call.exe")] {
        let Some(path) = crate::qt_settings::find(app) else {
            continue;
        };
        if crate::settings_file::running(image) != Ok(true) {
            continue;
        }
        let text = std::fs::read_to_string(&path).unwrap_or_default();
        let (input, output) = crate::qt_settings::sound_devices(&text);
        if input.as_deref() != Some(sound.input) || output.as_deref() != Some(sound.output) {
            crate::print_event(&format!(
                "FlexRadio: {app} is open with other sound devices, and keeps them until it \
                 closes.\n-> Close {app}: the Agent sets it up for the FlexRadio as it closes; \
                 then open it again."
            ));
        }
    }
}
