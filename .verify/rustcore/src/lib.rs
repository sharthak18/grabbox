//! Verification harness for the pure parts of the GrabBox Rust engine.
//!
//! `spec.rs`, `core/segments.rs` and `core/categorize.rs` are copied here
//! verbatim from `desktop/src-tauri/src/` by `tools/verify_core.py` on
//! every run. They depend only on `std` and on each other, so they can be
//! compiled and unit-tested without Tauri, without the Windows SDK and
//! without a platform linker.
//!
//! This is the shared contract: the same lists and the same math live in
//! `grabbox/spec.py` and `android/.../work/Spec.kt`, and
//! `tests/test_spec.py` checks the three against each other.

pub mod spec;

pub mod core;
