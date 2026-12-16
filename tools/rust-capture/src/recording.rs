//! Consent and lifecycle model for the future PipeWire backend.
//! No recording is started by this module; a live portal session is mandatory.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum State {
    Idle,
    AwaitingConsent,
    Recording,
    Finalizing,
}
#[derive(Debug, Clone, Copy, Default)]
pub struct AudioOptions {
    pub microphone: bool,
    pub system_audio: bool,
}
pub struct Recorder {
    state: State,
}
impl Default for Recorder {
    fn default() -> Self {
        Self { state: State::Idle }
    }
}
impl Recorder {
    pub fn state(&self) -> State {
        self.state
    }
    pub fn request(&mut self) -> bool {
        self.transition(State::Idle, State::AwaitingConsent)
    }
    pub fn consent_denied(&mut self) -> bool {
        self.transition(State::AwaitingConsent, State::Idle)
    }
    // Call only after authorized portal stream AND pipeline start succeed.
    pub fn pipeline_started(&mut self) -> bool {
        self.transition(State::AwaitingConsent, State::Recording)
    }
    pub fn stop(&mut self) -> bool {
        self.transition(State::Recording, State::Finalizing)
    }
    pub fn finalized(&mut self) -> bool {
        self.transition(State::Finalizing, State::Idle)
    }
    fn transition(&mut self, from: State, to: State) -> bool {
        if self.state != from {
            return false;
        }
        self.state = to;
        true
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn consent_and_stop() {
        let mut r = Recorder::default();
        assert!(!r.pipeline_started());
        assert!(r.request());
        assert!(r.consent_denied());
        assert!(r.request());
        assert!(r.pipeline_started());
        assert!(r.stop());
        assert!(r.finalized());
    }
}
