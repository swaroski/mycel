//! No library surface of its own — this crate exists only to host the
//! reference swarm scenario under `tests/`. Kept separate from any one
//! functional crate so it can depend on all of them without creating a
//! circular dependency.
#![forbid(unsafe_code)]
