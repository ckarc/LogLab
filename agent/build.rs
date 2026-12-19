// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

//! Stamps the build with its version, and asks Windows for version 6 of its
//! common controls library, which the tray's window code needs.
//!
//! The version (brian, 2026-12-19: "we need to start versioning builds") is
//! `Cargo.toml`'s major and minor, then the build number: how many commits
//! lead to the one built, which grows with every merge to main, so no one
//! has to remember to raise it. Beside it go the commit's short id and its
//! date (UTC), as `0.2.290 (bce7446, 2026-12-19)`. A shallow clone can't
//! count its commits, so it says `dev` for the number; a build with changes
//! not yet committed adds `-dirty` to the id.
//!
//! The tray (`native-windows-gui`) calls `SetWindowSubclass` and
//! `DefSubclassProc`, which "ComCtl32.dll version 6 contains" (Microsoft
//! Learn, "Subclassing Controls"); without asking, a program gets version 5
//! and Windows refuses to start it (`STATUS_ENTRYPOINT_NOT_FOUND`). Microsoft
//! Learn ("Enabling Visual Styles") gives this linker directive as the way
//! to ask for version 6 without a separate manifest file.

use std::process::Command;

/// What `git` prints for `args`, trimmed, if it runs and succeeds.
fn git(args: &[&str]) -> Option<String> {
    let output = Command::new("git").args(args).output().ok()?;
    let text = String::from_utf8(output.stdout).ok()?;
    let text = text.trim();
    (output.status.success() && !text.is_empty()).then(|| text.to_owned())
}

/// The UTC date, as 2026-12-19, of `seconds` since 1970 (Howard Hinnant's
/// `civil_from_days`, <https://howardhinnant.github.io/date_algorithms.html>).
fn utc_date(seconds: i64) -> String {
    let days = seconds.div_euclid(86_400) + 719_468;
    let era = days.div_euclid(146_097);
    let day_of_era = days - era * 146_097;
    let year_of_era =
        (day_of_era - day_of_era / 1460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
    let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let month_index = (5 * day_of_year + 2) / 153;
    let day = day_of_year - (153 * month_index + 2) / 5 + 1;
    let month = if month_index < 10 {
        month_index + 3
    } else {
        month_index - 9
    };
    let year = year_of_era + era * 400 + i64::from(month <= 2);
    format!("{year:04}-{month:02}-{day:02}")
}

/// Sets `LABLOG_VERSION` for the code to read, and rebuilds when the commit
/// built changes.
fn stamp() {
    let major = std::env::var("CARGO_PKG_VERSION_MAJOR").unwrap_or_default();
    let minor = std::env::var("CARGO_PKG_VERSION_MINOR").unwrap_or_default();
    let number = match git(&["rev-parse", "--is-shallow-repository"]).as_deref() {
        Some("false") => git(&["rev-list", "--count", "HEAD"]),
        _ => None,
    }
    .unwrap_or_else(|| "dev".to_owned());
    let version = match (
        git(&["rev-parse", "--short=7", "HEAD"]),
        git(&["log", "-1", "--format=%ct"]).and_then(|seconds| seconds.parse::<i64>().ok()),
    ) {
        (Some(commit), Some(seconds)) => {
            let date = utc_date(seconds);
            let dirty = git(&["status", "--porcelain", "--untracked-files=no"]).is_some();
            let mark = if dirty { "-dirty" } else { "" };
            format!("{major}.{minor}.{number} ({commit}{mark}, {date})")
        }
        _ => format!("{major}.{minor}.{number} (no git)"),
    };
    println!("cargo:rustc-env=LABLOG_VERSION={version}");
    for path in ["HEAD", "packed-refs"] {
        if let Some(file) = git(&["rev-parse", "--git-path", path]) {
            println!("cargo:rerun-if-changed={file}");
        }
    }
    if let Some(head) = git(&["symbolic-ref", "-q", "HEAD"])
        .and_then(|branch| git(&["rev-parse", "--git-path", &branch]))
    {
        println!("cargo:rerun-if-changed={head}");
    }
    println!("cargo:rerun-if-changed=src");
    println!("cargo:rerun-if-changed=Cargo.toml");
}

fn main() {
    stamp();
    let windows = std::env::var("CARGO_CFG_TARGET_OS").is_ok_and(|os| os == "windows");
    let msvc = std::env::var("CARGO_CFG_TARGET_ENV").is_ok_and(|env| env == "msvc");
    if windows && msvc {
        println!("cargo:rustc-link-arg=/MANIFEST:EMBED");
        println!(
            "cargo:rustc-link-arg=/MANIFESTDEPENDENCY:type='win32' \
             name='Microsoft.Windows.Common-Controls' version='6.0.0.0' \
             processorArchitecture='*' publicKeyToken='6595b64144ccf1df' language='*'"
        );
    }
    println!("cargo:rerun-if-changed=build.rs");
}
