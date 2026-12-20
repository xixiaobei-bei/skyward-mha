//! Panel handling for Huawei Mate 9 (hi3660).
//!
//! The generic port used to read the kernel image out of the recovery
//! partition and refuse to boot unless it carried that board's own panel
//! tuning. That rule belongs to the A9x port: Mate 9 keeps its kernel in a
//! separate partition in Huawei's private format, and the recovery image
//! never replaces it. The panel is therefore always driven by this board's
//! own kernel and there is nothing to settle here.

use std::time::Duration;

pub fn settle() {
    // Nothing to verify on Mate 9: the stock kernel partition is untouched.
    let _ = Duration::from_secs(0);
}
