// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

//! What the Agent sets on the FlexRadio's slice and transmitter when a
//! program that needs a clean digital path takes the radio, and how it puts
//! them back when the program lets go.
//!
//! Today that program is Data2G, whether started by itself or by RFCHAT
//! (brian, 2026-12-19 18:25Z: "agent is not properly setting up the flex
//! for use with RFCHAT"). Before this, the Agent set only the slice's DAX
//! channel and DAX as the transmit source; everything else was whatever
//! SmartSDR had, and an NB left on at FL-1 kept FL-1 from decoding FL-2.
//!
//! brian's list, 2026-12-19:
//!
//! - Receive: mode DIGU, a filter no narrower than about 200 to 2800 Hz
//!   (3.0 kHz), NB, WNB, NR, ANF and APF off, AGC slow, RIT, XIT and
//!   squelch off, DAX on the Agent's channel (done by `flex_rx`).
//! - Transmit: DAX as the audio source (done by `flex_rx`), RF power never
//!   0, tune power low, PROC, DEXP, VOX and the SB monitor off (MON is
//!   left alone, see below), TX filter
//!   about 100 to 2900 Hz, split off (this slice transmits).
//!
//! Names and values come from FlexRadio's API wiki: TCPIP-slice
//! (`rit_on`, `xit_on`, `squelch`, `agc_mode`, `nb`, `wnb`, `nr`, `anf`,
//! `apf`, `tx`, and the newer noise filters `lms_nr`, `speex_nr`,
//! `rnnoise`, `nrf`, `lms_anf`, `anft`), TCPIP-filt (`filt <slice> <low>
//! <high>`) and TCPIP-transmit (`rfpower`, `tunepower`,
//! `speech_processor_enable`, `compander`, `vox`, `filter_low`,
//! `filter_high`). The SB monitor (MON) is left alone: the radio reports
//! it as `sb_monitor` (FlexRadio staff, community forum discussion
//! 6648792), but refused `transmit set sb_monitor=0` at FL-1, and no set
//! name is documented. The transmitter reports VOX as `vox_enable`
//! (seen at FL-1, `flex_rx`) and its filter as `lo` and `hi`
//! (`flex_settings`). None of these writes had been tried on a real radio
//! when this was written: each is a request, the radio's status afterward
//! is the truth, and what didn't take is said (Principle X).
//!
//! The setup goes on once, as the program takes the radio (Principle X,
//! second exception); the operator's changes in SmartSDR stand while it
//! runs. Only what the radio reports and differs is changed, and each
//! change is put back as it was when the program lets go.

use std::collections::BTreeMap;
use std::path::Path;

/// The program whose setup this is, as `station` names it.
pub const DATA2G: &str = "Data2G";

/// The receive filter the program gets: 3.0 kHz, wider than Data2G's
/// widest mode (about 2.4 kHz around 1500 Hz).
pub const RX_FILTER: (i32, i32) = (100, 3100);
/// The transmit filter it gets.
pub const TX_FILTER: (i32, i32) = (100, 2900);
/// The highest tune power it leaves alone, in percent.
pub const TUNE_POWER: u8 = 10;
/// The RF power used when the radio says 0 and none was ever seen on this
/// computer, in percent.
pub const DEFAULT_POWER: u8 = 10;

/// Where a setting lives.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum At {
    Slice,
    Transmit,
}

/// One setting set to one value.
struct Want {
    at: At,
    /// Its name in the radio's status lines.
    status: &'static str,
    /// Its name when set.
    set: &'static str,
    value: &'static str,
    /// Its name in SmartSDR's words, for the log.
    label: &'static str,
    /// Whether it is put back when the program lets go.
    put_back: bool,
}

const fn slice(status: &'static str, value: &'static str, label: &'static str) -> Want {
    Want {
        at: At::Slice,
        status,
        set: status,
        value,
        label,
        put_back: true,
    }
}

const fn transmit(
    status: &'static str,
    set: &'static str,
    value: &'static str,
    label: &'static str,
) -> Want {
    Want {
        at: At::Transmit,
        status,
        set,
        value,
        label,
        put_back: true,
    }
}

/// Data2G's switches, in the order they are set. The mode comes first:
/// the filter belongs to it.
const DATA2G_WANTS: &[Want] = &[
    slice("mode", "DIGU", "Mode"),
    slice("agc_mode", "slow", "AGC"),
    slice("nb", "0", "NB"),
    slice("wnb", "0", "WNB"),
    slice("nr", "0", "NR"),
    slice("lms_nr", "0", "NRL"),
    slice("speex_nr", "0", "NRS"),
    slice("rnnoise", "0", "RNN"),
    slice("nrf", "0", "NRF"),
    slice("anf", "0", "ANF"),
    slice("lms_anf", "0", "ANFL"),
    slice("anft", "0", "ANFT"),
    slice("apf", "0", "APF"),
    slice("rit_on", "0", "RIT"),
    slice("xit_on", "0", "XIT"),
    slice("squelch", "0", "Squelch"),
    // Split off: this slice transmits. Not put back by itself: turning it
    // off would leave no slice transmitting; SmartSDR's own TX button
    // moves it back.
    Want {
        at: At::Slice,
        status: "tx",
        set: "tx",
        value: "1",
        label: "TX on this slice (split off)",
        put_back: false,
    },
    transmit(
        "speech_processor_enable",
        "speech_processor_enable",
        "0",
        "PROC",
    ),
    transmit("compander", "compander", "0", "DEXP"),
    transmit("vox_enable", "vox", "0", "VOX"),
    // MON: the radio reports `sb_monitor`, but refused `transmit set
    // sb_monitor=0` (error 5000002D, FL-1 2026-12-19 19:04Z) and no set
    // name is documented, so it is left alone.
];

/// What to send to set a program's setup up, and to put it back.
#[derive(Debug, Default, PartialEq, Eq)]
pub struct Plan {
    /// The commands that set it, in order.
    pub commands: Vec<String>,
    /// The command that puts each of [`Plan::commands`] back, if it is
    /// put back, in the same order.
    pub put_back: Vec<Option<String>>,
    /// What each change is, for the log: `NB on -> off`.
    pub changes: Vec<String>,
    /// What to check afterward: where, status name, wanted value, label.
    pub checks: Vec<Check>,
    /// What was left alone because the radio doesn't report it.
    pub unknown: Vec<&'static str>,
}

/// One value to read back after the setup.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Check {
    /// `true` for the slice, `false` for the transmitter.
    pub on_slice: bool,
    pub status: &'static str,
    pub value: String,
    pub label: &'static str,
}

/// The program `name` has a FlexRadio setup, as the Agent spells it.
#[must_use]
pub fn has_setup(name: &str) -> bool {
    name == DATA2G
}

/// How a switch's value reads in the log.
fn shown(value: &str) -> &str {
    match value {
        "0" => "off",
        "1" => "on",
        other => other,
    }
}

/// The plan for `program` on slice `number`, whose latest values are
/// `slice_now`, with the transmitter's `transmit_now`; `power` is the RF
/// power to use if the radio says 0. A program with no setup gets an empty
/// plan.
#[must_use]
pub fn plan(
    program: &str,
    number: u8,
    slice_now: &BTreeMap<String, String>,
    transmit_now: &BTreeMap<String, String>,
    power: u8,
) -> Plan {
    let mut plan = Plan::default();
    if !has_setup(program) {
        return plan;
    }
    for (index, want) in DATA2G_WANTS.iter().enumerate() {
        let (now, object) = match want.at {
            At::Slice => (slice_now, format!("slice set {number}")),
            At::Transmit => (transmit_now, "transmit set".to_owned()),
        };
        let Some(before) = now.get(want.status) else {
            plan.unknown.push(want.label);
            continue;
        };
        plan.checks.push(Check {
            on_slice: want.at == At::Slice,
            status: want.status,
            value: want.value.to_owned(),
            label: want.label,
        });
        if before.eq_ignore_ascii_case(want.value) {
            continue;
        }
        plan.commands
            .push(format!("{object} {}={}", want.set, want.value));
        plan.put_back.push(
            want.put_back
                .then(|| format!("{object} {}={before}", want.set)),
        );
        plan.changes.push(format!(
            "{} {} -> {}",
            want.label,
            shown(before),
            shown(want.value)
        ));
        // The filter belongs to the mode: set right after it.
        // A new mode brings its own filter, so it is always set.
        if index == 0 {
            filter(&mut plan, number, slice_now, true);
        }
    }
    if plan
        .commands
        .first()
        .is_none_or(|c| !c.ends_with("mode=DIGU"))
    {
        // Mode already right (or unknown): the filter still gets checked.
        filter(&mut plan, number, slice_now, false);
    }
    power_and_tx_filter(&mut plan, transmit_now, power);
    plan
}

/// The receive filter: set to [`RX_FILTER`] if it isn't, or if `always`
/// (the mode just changed).
fn filter(plan: &mut Plan, number: u8, slice_now: &BTreeMap<String, String>, always: bool) {
    let edge = |key: &str| slice_now.get(key).and_then(|v| v.parse::<i32>().ok());
    let (Some(low), Some(high)) = (edge("filter_lo"), edge("filter_hi")) else {
        plan.unknown.push("Receive filter");
        return;
    };
    let (want_low, want_high) = RX_FILTER;
    plan.checks.push(Check {
        on_slice: true,
        status: "filter_lo",
        value: want_low.to_string(),
        label: "Receive filter low",
    });
    plan.checks.push(Check {
        on_slice: true,
        status: "filter_hi",
        value: want_high.to_string(),
        label: "Receive filter high",
    });
    if (low, high) == RX_FILTER && !always {
        return;
    }
    plan.commands
        .push(format!("filt {number} {want_low} {want_high}"));
    plan.put_back
        .push(Some(format!("filt {number} {low} {high}")));
    plan.changes.push(format!(
        "Receive filter {low}-{high} Hz -> {want_low}-{want_high} Hz"
    ));
}

/// RF power (only if 0), tune power (only if above [`TUNE_POWER`]) and
/// the transmit filter.
fn power_and_tx_filter(plan: &mut Plan, transmit_now: &BTreeMap<String, String>, power: u8) {
    let level = |key: &str| transmit_now.get(key).and_then(|v| v.parse::<u8>().ok());
    match level("rfpower") {
        Some(0) => {
            plan.commands.push(format!("transmit set rfpower={power}"));
            // Never put back to 0 W (brian, 2026-12-19: "never 0").
            plan.put_back.push(None);
            plan.changes
                .push(format!("RF power 0 -> {power} (this computer's level)"));
            plan.checks.push(Check {
                on_slice: false,
                status: "rfpower",
                value: power.to_string(),
                label: "RF power",
            });
        }
        Some(_) => {}
        None => plan.unknown.push("RF power"),
    }
    match level("tunepower") {
        Some(tune) if tune > TUNE_POWER => {
            plan.commands
                .push(format!("transmit set tunepower={TUNE_POWER}"));
            plan.put_back
                .push(Some(format!("transmit set tunepower={tune}")));
            plan.changes
                .push(format!("Tune power {tune} -> {TUNE_POWER}"));
            plan.checks.push(Check {
                on_slice: false,
                status: "tunepower",
                value: TUNE_POWER.to_string(),
                label: "Tune power",
            });
        }
        Some(_) => {}
        None => plan.unknown.push("Tune power"),
    }
    let edge = |key: &str| transmit_now.get(key).and_then(|v| v.parse::<i32>().ok());
    let (Some(low), Some(high)) = (edge("lo"), edge("hi")) else {
        plan.unknown.push("TX filter");
        return;
    };
    let (want_low, want_high) = TX_FILTER;
    plan.checks.push(Check {
        on_slice: false,
        status: "lo",
        value: want_low.to_string(),
        label: "TX filter low",
    });
    plan.checks.push(Check {
        on_slice: false,
        status: "hi",
        value: want_high.to_string(),
        label: "TX filter high",
    });
    if (low, high) != TX_FILTER {
        plan.commands.push(format!(
            "transmit set filter_low={want_low} filter_high={want_high}"
        ));
        plan.put_back.push(Some(format!(
            "transmit set filter_low={low} filter_high={high}"
        )));
        plan.changes.push(format!(
            "TX filter {low}-{high} Hz -> {want_low}-{want_high} Hz"
        ));
    }
}

/// Which of `checks` the radio's latest values don't show: `label (radio
/// says X)`.
#[must_use]
pub fn not_taken(
    checks: &[Check],
    slice_now: &BTreeMap<String, String>,
    transmit_now: &BTreeMap<String, String>,
) -> Vec<String> {
    checks
        .iter()
        .filter_map(|check| {
            let now = if check.on_slice {
                slice_now
            } else {
                transmit_now
            };
            match now.get(check.status) {
                Some(value) if value.eq_ignore_ascii_case(&check.value) => None,
                Some(value) if matches!(check.value.as_str(), "0" | "1") => {
                    Some(format!("{} (radio says {})", check.label, shown(value)))
                }
                Some(value) => Some(format!("{} (radio says {value})", check.label)),
                None => Some(format!("{} (radio no longer reports it)", check.label)),
            }
        })
        .collect()
}

/// The file this computer's RF power level is kept in, in `records`.
const POWER_FILE: &str = "flex-rf-power.txt";

/// This computer's RF power level for the FlexRadio, in percent: the last
/// non-zero level the radio had when a program took it here, kept in
/// `records`, or [`DEFAULT_POWER`]. `now` is what the radio says now; a
/// non-zero one is kept for next time.
#[must_use]
pub fn station_power(records: &Path, now: Option<&str>) -> u8 {
    let path = records.join(POWER_FILE);
    if let Some(level) = now.and_then(|v| v.parse::<u8>().ok())
        && (1..=100).contains(&level)
    {
        let _ = std::fs::create_dir_all(records);
        let _ = std::fs::write(&path, format!("{level}\n"));
        return level;
    }
    std::fs::read_to_string(&path)
        .ok()
        .and_then(|text| text.trim().parse::<u8>().ok())
        .filter(|level| (1..=100).contains(level))
        .unwrap_or(DEFAULT_POWER)
}

#[cfg(test)]
mod tests {
    use super::{DATA2G, DEFAULT_POWER, not_taken, plan, station_power};
    use std::collections::BTreeMap;

    fn values(text: &str) -> BTreeMap<String, String> {
        text.split(' ')
            .filter_map(|word| word.split_once('='))
            .map(|(k, v)| (k.to_owned(), v.to_owned()))
            .collect()
    }

    /// FL-1's slice as SmartSDR left it for SSB, with NB on (brian,
    /// 2026-12-19: the NB kept FL-1 from decoding FL-2), and the
    /// transmitter at 0 W with DEXP and PROC lit.
    fn fl1_ssb() -> (BTreeMap<String, String>, BTreeMap<String, String>) {
        (
            values(
                "mode=USB filter_lo=100 filter_hi=2800 agc_mode=med nb=1 wnb=0 nr=1 \
                 lms_nr=0 speex_nr=0 rnnoise=0 nrf=0 anf=0 lms_anf=0 anft=0 apf=0 \
                 rit_on=1 xit_on=0 squelch=1 tx=1 dax=1",
            ),
            values(
                "rfpower=0 tunepower=50 speech_processor_enable=1 compander=1 \
                 vox_enable=0 sb_monitor=1 lo=100 hi=2900 dax=1",
            ),
        )
    }

    #[test]
    fn sets_only_what_differs_and_puts_each_back() {
        let (slice, transmit) = fl1_ssb();
        let plan = plan(DATA2G, 0, &slice, &transmit, 25);
        assert_eq!(
            plan.commands,
            [
                "slice set 0 mode=DIGU",
                "filt 0 100 3100",
                "slice set 0 agc_mode=slow",
                "slice set 0 nb=0",
                "slice set 0 nr=0",
                "slice set 0 rit_on=0",
                "slice set 0 squelch=0",
                "transmit set speech_processor_enable=0",
                "transmit set compander=0",
                "transmit set rfpower=25",
                "transmit set tunepower=10",
            ]
        );
        assert_eq!(
            plan.put_back.iter().flatten().collect::<Vec<_>>(),
            [
                "slice set 0 mode=USB",
                "filt 0 100 2800",
                "slice set 0 agc_mode=med",
                "slice set 0 nb=1",
                "slice set 0 nr=1",
                "slice set 0 rit_on=1",
                "slice set 0 squelch=1",
                "transmit set speech_processor_enable=1",
                "transmit set compander=1",
                "transmit set tunepower=50",
            ]
        );
        assert!(plan.changes.contains(&"NB on -> off".to_owned()));
        assert!(plan.changes.contains(&"DEXP on -> off".to_owned()));
        assert!(plan.unknown.is_empty(), "{:?}", plan.unknown);
    }

    #[test]
    fn a_radio_already_set_up_gets_nothing() {
        let (mut slice, mut transmit) = fl1_ssb();
        for (key, value) in [
            ("mode", "DIGU"),
            ("filter_lo", "100"),
            ("filter_hi", "3100"),
            ("agc_mode", "slow"),
            ("nb", "0"),
            ("nr", "0"),
            ("rit_on", "0"),
            ("squelch", "0"),
        ] {
            slice.insert(key.to_owned(), value.to_owned());
        }
        for (key, value) in [
            ("rfpower", "40"),
            ("tunepower", "10"),
            ("speech_processor_enable", "0"),
            ("compander", "0"),
        ] {
            transmit.insert(key.to_owned(), value.to_owned());
        }
        let plan = plan(DATA2G, 0, &slice, &transmit, 25);
        assert!(plan.commands.is_empty(), "{:?}", plan.commands);
        assert!(not_taken(&plan.checks, &slice, &transmit).is_empty());
    }

    #[test]
    fn split_and_tx_filter_are_fixed_and_split_is_not_put_back() {
        let (mut slice, mut transmit) = fl1_ssb();
        slice.insert("tx".to_owned(), "0".to_owned());
        transmit.insert("lo".to_owned(), "50".to_owned());
        transmit.insert("hi".to_owned(), "3500".to_owned());
        let plan = plan(DATA2G, 1, &slice, &transmit, 25);
        assert!(plan.commands.contains(&"slice set 1 tx=1".to_owned()));
        assert_eq!(plan.put_back.len(), plan.commands.len());
        assert!(!plan.put_back.iter().flatten().any(|c| c.contains("tx=")));
        assert!(
            plan.commands
                .contains(&"transmit set filter_low=100 filter_high=2900".to_owned())
        );
        assert!(plan.put_back.contains(&Some(
            "transmit set filter_low=50 filter_high=3500".to_owned()
        )));
    }

    #[test]
    fn what_the_radio_doesnt_report_is_left_alone() {
        let slice = values("mode=DIGU filter_lo=100 filter_hi=3100 nb=1");
        let transmit = values("rfpower=50");
        let plan = plan(DATA2G, 0, &slice, &transmit, 25);
        assert_eq!(plan.commands, ["slice set 0 nb=0"]);
        assert!(plan.unknown.contains(&"RNN"));
        assert!(plan.unknown.contains(&"TX filter"));
    }

    #[test]
    fn other_programs_get_nothing() {
        let (slice, transmit) = fl1_ssb();
        assert_eq!(
            plan("WSJT-X", 0, &slice, &transmit, 25),
            super::Plan::default()
        );
    }

    #[test]
    fn says_what_the_radio_didnt_take() {
        let (slice, transmit) = fl1_ssb();
        let plan = plan(DATA2G, 0, &slice, &transmit, 25);
        let left = not_taken(&plan.checks, &slice, &transmit);
        assert!(left.contains(&"NB (radio says on)".to_owned()));
        assert!(left.contains(&"RF power (radio says 0)".to_owned()));
    }

    #[test]
    fn keeps_this_computers_last_power() {
        let dir = std::env::temp_dir().join(format!("flex-power-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        assert_eq!(station_power(&dir, Some("0")), DEFAULT_POWER);
        assert_eq!(station_power(&dir, Some("35")), 35);
        assert_eq!(station_power(&dir, Some("0")), 35);
        assert_eq!(station_power(&dir, None), 35);
        let _ = std::fs::remove_dir_all(&dir);
    }
}
