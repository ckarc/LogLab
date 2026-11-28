// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

//! Starting SmartSDR, which owns the FlexRadio's slice and screen, when Use
//! FlexRadio is ticked and it isn't open (brian, 2026-11-22: once the
//! FlexRadio is picked, "the agent should do all the footwork to get it up
//! and going"; 2026-11-28: from the FieldLab panel, "it should start flex
//! ... and then start the app").
//!
//! FlexRadio installs each SmartSDR version in a folder of its own under
//! Program Files, as on FL-1: `C:\Program Files\SmartSDR v4.3.19\SmartSDR\
//! SmartSDR.exe`. The newest version found is the one started.

#![cfg_attr(not(windows), allow(dead_code))]

use std::path::{Path, PathBuf};

/// The SmartSDR program in the newest `SmartSDR v<version>` folder under
/// `program_files`, if there is one.
#[must_use]
pub fn find_in(program_files: &Path) -> Option<PathBuf> {
    let mut found: Vec<(Vec<u32>, PathBuf)> = std::fs::read_dir(program_files)
        .ok()?
        .filter_map(Result::ok)
        .filter_map(|entry| {
            let name = entry.file_name().to_string_lossy().into_owned();
            let version = version(&name)?;
            let exe = entry.path().join("SmartSDR").join("SmartSDR.exe");
            exe.is_file().then_some((version, exe))
        })
        .collect();
    found.sort();
    found.pop().map(|(_, exe)| exe)
}

/// The version in a folder's name, `SmartSDR v4.3.19` giving 4, 3, 19.
fn version(folder: &str) -> Option<Vec<u32>> {
    let number = folder.strip_prefix("SmartSDR v")?;
    number.split('.').map(|part| part.parse().ok()).collect()
}

/// Starts SmartSDR, saying which program it started.
///
/// # Errors
///
/// SmartSDR isn't installed under Program Files, or wouldn't start.
pub fn start() -> Result<PathBuf, String> {
    let program_files = std::env::var_os("ProgramFiles")
        .map_or_else(|| PathBuf::from(r"C:\Program Files"), PathBuf::from);
    let exe = find_in(&program_files).ok_or_else(|| {
        format!(
            "no SmartSDR v... folder with SmartSDR\\SmartSDR.exe in {}",
            program_files.display()
        )
    })?;
    let mut command = std::process::Command::new(&exe);
    if let Some(folder) = exe.parent() {
        command.current_dir(folder);
    }
    command
        .spawn()
        .map(drop)
        .map_err(|error| format!("{}: {error}", exe.display()))?;
    Ok(exe)
}

#[cfg(test)]
mod tests {
    use super::{find_in, version};

    #[test]
    fn reads_the_version_in_a_smartsdr_folder_name() {
        assert_eq!(version("SmartSDR v4.3.19"), Some(vec![4, 3, 19]));
        assert_eq!(version("SmartSDR v3.10.15"), Some(vec![3, 10, 15]));
        assert_eq!(version("SmartSDR CAT"), None);
        assert_eq!(version("FlexRadio Systems"), None);
    }

    #[test]
    fn finds_the_newest_smartsdr_installed() {
        let root = std::env::temp_dir().join(format!("lablog-smartsdr-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        for folder in ["SmartSDR v3.10.15", "SmartSDR v4.3.19", "SmartSDR v4.3.2"] {
            let at = root.join(folder).join("SmartSDR");
            std::fs::create_dir_all(&at).unwrap_or_default();
            std::fs::write(at.join("SmartSDR.exe"), b"").unwrap_or_default();
        }
        // A newer folder without the program doesn't count.
        std::fs::create_dir_all(root.join("SmartSDR v5.0.0")).unwrap_or_default();
        let found = find_in(&root);
        assert_eq!(
            found,
            Some(
                root.join("SmartSDR v4.3.19")
                    .join("SmartSDR")
                    .join("SmartSDR.exe")
            )
        );
        assert_eq!(find_in(&root.join("nothing here")), None);
        let _ = std::fs::remove_dir_all(&root);
    }
}
