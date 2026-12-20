//! A2A/MCP-style external agent discovery and delegation.
//!
//! Two concerns, kept deliberately separate: [`outbound`] decides what this
//! organization will advertise to an external trust domain at all (an
//! organization boundary, narrower than `mycel-policy`'s invocation-time
//! ALLOW/DENY/REQUIRE_APPROVAL), and [`delegate`] issues an attenuated grant
//! to an agent in that domain once discovery has happened. [`untrusted`]
//! marks anything received back from outside the organization so it can
//! never be used as local data by accident.

#![forbid(unsafe_code)]

mod delegate;
mod outbound;
mod untrusted;

pub use delegate::{FederationError, delegate_to_external};
pub use outbound::{OutboundPolicy, OutboundRule, PublicCapability, export_discoverable};
pub use untrusted::Untrusted;
