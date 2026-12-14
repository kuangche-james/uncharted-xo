//! The HUD's Rust data crate, empty on purpose (ADR-0005). Every Writer call is
//! a source declared in app.contract, which the runner answers itself; the
//! Linux build still needs a data crate to link, so this one answers nothing.

use exact_plan::Value;
use exact_runner::{DataError, DataSource};

/// The app's data source: it knows no sources of its own.
#[derive(Default, Clone, Copy)]
pub struct ExactApp;

impl DataSource for ExactApp {
    fn query(&mut self, source: &str, _: &[Value]) -> Result<Value, DataError> {
        Err(DataError::UnknownSource(source.into()))
    }
}
