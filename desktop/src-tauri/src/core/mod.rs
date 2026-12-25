//! The shared core engine, Rust side.
//!
//! This mirrors `grabbox/engine/` in Python and
//! `android/.../work/engine/` in Kotlin. The modules have the same
//! names and the same contracts, so a change to one is a change to all
//! three. See `docs/ARCHITECTURE.md`.
//!
//! The desktop app already had a full transfer engine in `horse.rs`;
//! the modules here are the parts that engine grew out of, extracted so
//! the Python and Kotlin engines can be checked against it.

pub mod categorize;
pub mod segments;
