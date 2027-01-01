//! Where what the pages keep between starts lives: the settings, and the
//! WLAN networks joined with their passwords, each in a file of the
//! recovery's own in /skyward/settings, which needs no screen lock to open
//! and is there whenever the recovery runs.

use anyhow::{Context, Result};
use skyward_net::saved::SavedNetworks;
use skyward_ui::settings::{Kept, Settings};
use std::fs::{self, File, OpenOptions};
use std::io::{ErrorKind, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::Path;

const FOLDER: &str = "/skyward/settings";
const FILE: &str = "/skyward/settings/settings.json";
/// The networks joined. Their passwords are in it, so it is root's alone
/// to read and to write.
const NETWORKS: &str = "/skyward/settings/networks.json";
const NETWORKS_MODE: u32 = 0o600;

/// What the settings file holds. The recovery starts as well where it
/// cannot be read, so why goes to the kernel log.
pub fn read() -> Result<Kept> {
    match read_file() {
        Ok(kept) => Ok(kept),
        Err(e) => {
            skyward_sys::kmsg(&format!("the settings were not read: {e:#}"))?;
            Ok(Kept::Unreadable)
        }
    }
}

fn read_file() -> Result<Kept> {
    match fs::read_to_string(FILE) {
        Ok(text) => match Settings::read(&text) {
            Ok(settings) => Ok(Kept::Held(Box::new(settings))),
            Err(e) => {
                skyward_sys::kmsg(&format!("{FILE} does not read as settings, and is written afresh: {e:#}"))?;
                Ok(Kept::Nothing)
            }
        },
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(Kept::Nothing),
        Err(e) => Err(e).with_context(|| format!("read {FILE}")),
    }
}

/// What the file of networks holds, read as the settings are.
pub fn read_networks() -> Result<Kept<SavedNetworks>> {
    match read_networks_file() {
        Ok(kept) => Ok(kept),
        Err(e) => {
            skyward_sys::kmsg(&format!("the networks kept were not read: {e:#}"))?;
            Ok(Kept::Unreadable)
        }
    }
}

fn read_networks_file() -> Result<Kept<SavedNetworks>> {
    match fs::read_to_string(NETWORKS) {
        Ok(text) => match SavedNetworks::read(&text) {
            Ok(networks) => Ok(Kept::Held(Box::new(networks))),
            Err(e) => {
                skyward_sys::kmsg(&format!("{NETWORKS} does not read as networks, and is written afresh: {e:#}"))?;
                Ok(Kept::Nothing)
            }
        },
        // A file is written even with no network to keep, so that one
        // missing later tells of a fresh recovery folder.
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(Kept::Nothing),
        Err(e) => Err(e).with_context(|| format!("read {NETWORKS}")),
    }
}

/// Write `settings` whole: into a file beside theirs, flushed, then moved
/// over it.
pub fn write(settings: &Settings) -> Result<()> {
    write_file(FILE, &settings.text(), None)
}

/// Write `networks` whole, as the settings are written, into a file no one
/// but root reads.
pub fn write_networks(networks: &SavedNetworks) -> Result<()> {
    write_file(NETWORKS, &networks.text(), Some(NETWORKS_MODE))
}

/// Write `text` into a file beside `file`, then move it over `file`. With a
/// `mode`, the file is made anew with it, so that what an earlier write
/// left behind lends it no other.
fn write_file(file: &str, text: &str, mode: Option<u32>) -> Result<()> {
    let writing = format!("{file}.new");
    fs::create_dir_all(FOLDER).with_context(|| format!("make {FOLDER}"))?;
    let mut made = match mode {
        None => File::create(&writing).with_context(|| format!("make {writing}"))?,
        Some(mode) => {
            match fs::remove_file(&writing) {
                Err(e) if e.kind() != ErrorKind::NotFound => return Err(e).with_context(|| format!("take away {writing}")),
                _ => {}
            }
            OpenOptions::new().write(true).create_new(true).mode(mode).open(&writing).with_context(|| format!("make {writing}"))?
        }
    };
    made.write_all(text.as_bytes()).with_context(|| format!("write {writing}"))?;
    made.sync_all().with_context(|| format!("write {writing}"))?;
    fs::rename(&writing, file).with_context(|| format!("move {writing} over {file}"))?;
    File::open(FOLDER).and_then(|folder| folder.sync_all()).with_context(|| format!("write {FOLDER}"))
}
