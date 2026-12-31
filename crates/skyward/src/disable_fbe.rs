//! Removing the forced-encryption flags from the phone's own fstab files.
//! Huawei keeps these in /vendor/etc/fstab.* (and possibly /odm/etc/fstab.*).
//! The files live on read-only mounted partitions, so they are remounted
//! writable for the edit and read-only again after. No backup is written:
//! vendor is tight on space.

use anyhow::Result;
use std::fs;
use std::path::{Path, PathBuf};

const FOLDERS: [&str; 2] = ["/vendor/etc", "/odm/etc"];

/// What one file's edit did.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Change {
    /// The file had no forced-encryption flag to remove.
    Clean,
    /// The file was edited; the count of flags removed is given.
    Fixed(usize),
    /// The file could not be read or written.
    Failed(String),
}

/// The fstab files a phone in this family keeps.
fn table_files() -> Vec<PathBuf> {
    let mut files = Vec::new();
    for folder in FOLDERS {
        let Ok(dir) = fs::read_dir(folder) else { continue };
        for entry in dir.flatten() {
            let path = entry.path();
            let Some(name) = path.file_name().and_then(|n| n.to_str()) else { continue };
            if !name.starts_with("fstab") || name.contains(".pre_erofs") {
                continue;
            }
            if path.is_file() {
                files.push(path);
            }
        }
    }
    files.sort();
    files
}

/// Strip forced-encryption flags from the extras column of each fstab line.
/// dm-verity / avb flags are deliberately left alone. Returns the count removed.
fn strip_flags(text: &str) -> (String, usize) {
    let mut removed = 0usize;
    let mut out = String::with_capacity(text.len());
    for line in text.lines() {
        // Comments and blank lines are kept byte for byte.
        if line.trim_start().starts_with('#') || line.trim().is_empty() {
            out.push_str(line);
            out.push('\n');
            continue;
        }
        // A fstab line has 5 whitespace-separated fields; flags live in the
        // 4th (mount options) and 5th (extras). Rewrite only those two.
        let fields: Vec<&str> = line.split_whitespace().collect();
        if fields.len() < 4 {
            out.push_str(line);
            out.push('\n');
            continue;
        }
        let mut clean = |list: &str| -> String {
            let mut kept = Vec::new();
            for opt in list.split(',') {
                // Only forced-encryption flags. dm-verity / avb are left
                // untouched.
                let drop = opt == "fileencryption"
                    || opt == "forceencrypt"
                    || opt == "forcefdeorfbe"
                    || opt.starts_with("fileencryption=")
                    || opt.starts_with("forceencrypt=")
                    || opt.starts_with("forcefdeorfbe=")
                    || opt.starts_with("metadata_encryption=")
                    || opt.starts_with("keydirectory=");
                if drop {
                    removed += 1;
                } else {
                    kept.push(opt);
                }
            }
            kept.join(",")
        };
        let mut rebuilt = String::new();
        rebuilt.push_str(fields[0]);
        for field in &fields[1..3] {
            rebuilt.push(' ');
            rebuilt.push_str(field);
        }
        rebuilt.push(' ');
        rebuilt.push_str(&clean(fields[3]));
        if fields.len() >= 5 {
            rebuilt.push(' ');
            rebuilt.push_str(&clean(fields[4]));
        }
        out.push_str(&rebuilt);
        out.push('\n');
    }
    (out, removed)
}

/// Remount the folders that hold the tables writable, if they are mounted.
/// Returns the list of folders actually writable now, to restore after.
fn make_writable() -> Vec<PathBuf> {
    let mut done = Vec::new();
    for folder in FOLDERS {
        let path = Path::new(folder);
        if !path.is_dir() {
            continue;
        }
        if let Ok(true) = skyward_block::mount::is_mount_point(path) {
            match skyward_block::mount::remount_writable(path, true) {
                Ok(()) => done.push(path.to_path_buf()),
                Err(_) => continue,
            }
        }
    }
    done
}

fn restore_readonly(folders: &[PathBuf]) {
    for path in folders {
        let _ = skyward_block::mount::remount_writable(path, false);
    }
}

/// A human-readable report of what was done, for the on-screen toast.
pub fn run() -> Result<(String, Vec<Change>)> {
    let files = table_files();
    if files.is_empty() {
        anyhow::bail!("no fstab files found on vendor or odm");
    }
    let writable = make_writable();
    let mut changes = Vec::new();
    let mut fixed = 0usize;
    let mut cleaned = 0usize;
    let mut failed = 0usize;
    for file in &files {
        let text = match fs::read_to_string(file) {
            Ok(text) => text,
            Err(e) => {
                changes.push(Change::Failed(format!("{}: {e}", file.display())));
                failed += 1;
                continue;
            }
        };
        let (edited, removed) = strip_flags(&text);
        if removed == 0 {
            changes.push(Change::Clean);
            cleaned += 1;
            continue;
        }
        match fs::write(file, edited.as_bytes()) {
            Ok(()) => {
                changes.push(Change::Fixed(removed));
                fixed += 1;
            }
            Err(e) => {
                changes.push(Change::Failed(format!("{}: {e}", file.display())));
                failed += 1;
            }
        }
    }
    restore_readonly(&writable);

    let report = format!("已处理 {} 个 fstab：修改 {}，无需修改 {}，失败 {}。", files.len(), fixed, cleaned, failed);
    Ok((report, changes))
}
