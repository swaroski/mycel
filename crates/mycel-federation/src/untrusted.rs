//! A marker for anything that crossed a trust-domain boundary. The type
//! system, not caller discipline, forces a deliberate unwrap before an
//! external result is treated as local data.

/// Wraps a value received from an external trust domain. There is no
/// `Deref`/`AsRef` on purpose: reading the value requires explicitly calling
/// [`Untrusted::into_inner`], which exists to force a call site to decide
/// how it re-validates external input before acting on it (through
/// `mycel-policy`, schema checks, etc.) rather than using it implicitly.
#[derive(Debug, Clone)]
pub struct Untrusted<T>(T);

impl<T> Untrusted<T> {
    pub fn new(value: T) -> Self {
        Self(value)
    }

    /// Explicitly accepts the wrapped value as having been validated by the
    /// caller. Named to read as a deliberate decision at the call site.
    pub fn into_inner(self) -> T {
        self.0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unwraps_only_through_an_explicit_call() {
        let external = Untrusted::new(42);
        assert_eq!(external.into_inner(), 42);
    }
}
