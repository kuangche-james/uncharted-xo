//! The prototype's data source: it answers nothing. Every read is a source
//! declared in app.contract, which the runner answers itself.

use exact_plan::Value;
use exact_runner::{DataError, DataSource};

/// The app's (empty) data source.
#[derive(Default, Clone, Copy)]
pub struct Hudproto;

impl DataSource for Hudproto {
    fn query(&mut self, source: &str, _: &[Value]) -> Result<Value, DataError> {
        Err(DataError::UnknownSource(source.into()))
    }
}
