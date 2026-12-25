//! The pure core modules, copied from `desktop/src-tauri/src/core/`.
//!
//! Only the modules that need nothing but `std` live here. The transfer
//! engine (`horse.rs`) and the Tauri shell stay behind in the real crate.

pub mod categorize;
pub mod segments;
