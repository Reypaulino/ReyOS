//! Experimental consent-based PipeWire recording; no persistent portal permissions.
use anyhow::{Context, Result, anyhow, bail, ensure};
use ashpd::desktop::{
    PersistMode,
    screencast::{CursorMode, Screencast, SourceType},
};
use gst::prelude::*;
use gstreamer as gst;
use std::{
    os::fd::AsRawFd,
    path::Path,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
        mpsc::Sender,
    },
    time::{Duration, Instant},
};

#[derive(Clone, Copy)]
pub enum Source {
    Monitor,
    Window,
    Choose,
}
#[derive(Clone, Default)]
pub struct Options {
    pub microphone: bool,
    // Explicit PulseAudio/PipeWire monitor source name, not an arbitrary default input.
    pub monitor_source: Option<String>,
    pub prefer_hardware: bool,
}

// Waits for the consent dialog, but gives up as soon as Stop or Close is pressed;
// closing the session afterwards dismisses the dialog.
async fn or_stopped<T>(stop: &AtomicBool, wait: impl Future<Output = T>) -> Result<T> {
    let mut wait = std::pin::pin!(wait);
    loop {
        if stop.load(Ordering::Acquire) {
            bail!("Recording cancelled");
        }
        if let Ok(done) =
            async_std::future::timeout(Duration::from_millis(150), wait.as_mut()).await
        {
            return Ok(done);
        }
    }
}

pub async fn record(
    destination: &Path,
    source: Source,
    options: Options,
    stop: Arc<AtomicBool>,
    status: Sender<String>,
) -> Result<()> {
    ensure!(
        destination.is_absolute()
            && destination.extension().and_then(|s| s.to_str()) == Some("mkv"),
        "Choose an absolute .mkv path"
    );
    ensure!(!destination.exists(), "Destination already exists");
    gst::init()?;
    let portal = Screencast::new().await?;
    let session = portal.create_session().await?;
    let result=async {
        let types=match source {Source::Monitor=>SourceType::Monitor.into(),Source::Window=>SourceType::Window.into(),Source::Choose=>SourceType::Monitor|SourceType::Window};
        portal.select_sources(&session,CursorMode::Embedded,types,false,None,PersistMode::DoNot).await?.response()?;
        let streams=or_stopped(&stop,portal.start(&session,None)).await??.response()?;
        let stream=streams.streams().first().context("No selected stream")?;
        if stop.load(Ordering::Acquire){bail!("Recording cancelled");}
        let fd=portal.open_pipe_wire_remote(&session).await?;
        // Keep the remote FD and session alive until the pipeline is stopped.
        let parent=destination.parent().context("Missing output parent")?;
        let temp=tempfile::NamedTempFile::new_in(parent)?;
        let path=temp.path().to_str().context("Output path is not UTF-8")?;
        // Encode H.264 if a suitable hardware encoder is installed, otherwise VP8.
        // Runtime negotiation failure is reported; user may retry with hardware off.
        let encoder=if options.prefer_hardware {
            ["vah264enc","nvh264enc","vaapih264enc"].into_iter().find(|n|gst::ElementFactory::find(n).is_some())
        } else {None};
        let codec=encoder.map(|n|format!("{n} ! h264parse")).unwrap_or_else(||"vp8enc deadline=1 cpu-used=6".into());
        let mut description=format!("matroskamux name=mux ! filesink name=output sync=false pipewiresrc name=screen ! queue ! videoconvert ! {codec} ! queue ! mux.");
        if options.microphone || options.monitor_source.is_some() {
            description.push_str(" audiomixer name=mix ! audioconvert ! audioresample ! opusenc ! queue ! mux.");
            if options.microphone { description.push_str(" pulsesrc name=mic ! queue ! audioconvert ! audioresample ! mix."); }
            if options.monitor_source.is_some() {description.push_str(" pulsesrc name=desktopaudio ! queue ! audioconvert ! audioresample ! mix.");}
        }
        let pipeline=gst::parse::launch(&description)?.downcast::<gst::Pipeline>().map_err(|_|anyhow!("Expected recording pipeline"))?;
        let screen=pipeline.by_name("screen").context("Missing PipeWire source")?;
        screen.set_property("fd",fd.as_raw_fd());
        screen.set_property("path",stream.pipe_wire_node_id().to_string());
        pipeline.by_name("output").context("Missing file sink")?.set_property("location",path);
        if let Some(device)=options.monitor_source.as_ref(){
            ensure!(device.ends_with(".monitor"),"Choose an explicit monitor source ending in .monitor");
            pipeline.by_name("desktopaudio").context("Missing audio source")?.set_property("device",device);
        }
        struct Cleanup(gst::Pipeline);
        impl Drop for Cleanup {fn drop(&mut self){let _=self.0.set_state(gst::State::Null);}}
        let guard=Cleanup(pipeline);
        let pipeline=&guard.0;
        let bus=pipeline.bus().context("Missing recording bus")?;
        if stop.load(Ordering::Acquire){bail!("Recording cancelled");}
        pipeline.set_state(gst::State::Playing)?;
        let _=status.send(format!("Recording requested — {}. Stop to finalize.",encoder.unwrap_or("software VP8")));
        let mut playing=false;
        let outcome=(|| -> Result<()> {
        let mut finalizing=None;
        let start=Instant::now();
        loop {
            // Stop first, then the state: a pipeline that starts after this was cancelled in time.
            // Ask for the state directly, its Playing message may still be queued.
            let stopping=stop.load(Ordering::Acquire);
            playing=playing || pipeline.current_state()==gst::State::Playing;
            if !playing && finalizing.is_none() && start.elapsed()>Duration::from_secs(15){bail!("Recording pipeline startup timed out");}
            if stopping && finalizing.is_none(){
                if !playing {bail!("Recording cancelled before startup");}
                ensure!(pipeline.send_event(gst::event::Eos::new()),"Could not finalize recording");
                finalizing=Some(Instant::now());
                let _=status.send("Finalizing recording…".into());
            }
            if finalizing.is_some_and(|t|t.elapsed()>Duration::from_secs(15)){bail!("Recording finalization timed out");}
            if let Some(msg)=bus.timed_pop(gst::ClockTime::from_mseconds(100)){
                match msg.view(){
                    gst::MessageView::Error(e)=>bail!("Recording error: {}",e.error()),
                    gst::MessageView::StateChanged(s) if msg.src().is_some_and(|o|o==pipeline.upcast_ref::<gst::Object>()) && s.current()==gst::State::Playing=>{
                        playing=true;let _=status.send("● Recording — press Stop to finish".into());
                    }
                    gst::MessageView::Eos(..)=>break,
                    _=>{}
                }
            }
        }
        pipeline.set_state(gst::State::Null)?;
        temp.as_file().sync_all()?;
        Ok(())
        })();
        drop(guard);
        if let Err(e)=outcome {
            // Full disk, encoder or finalizing error: what was recorded may still play.
            if playing && temp.as_file().metadata().is_ok_and(|m|m.len()>0) {
                let (_,kept)=temp.keep().context("Could not keep the recording")?;
                bail!("{e}. What was recorded is kept in {}",kept.display());
            }
            return Err(e);
        }
        ensure!(temp.as_file().metadata()?.len()>0,"No video recorded");
        if let Err(e)=temp.persist_noclobber(destination) {
            // Never throw away a finished recording.
            let (_,kept)=e.file.keep().context("Could not keep the recording")?;
            bail!("Could not save to {}: {}. The recording is kept in {}",destination.display(),e.error,kept.display());
        }
        Ok(())
    }.await;
    let _ = session.close().await;
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn waiting_for_consent_can_be_stopped() {
        async_std::task::block_on(async {
            let stop = AtomicBool::new(false);
            assert_eq!(or_stopped(&stop, async { 7 }).await.unwrap(), 7);
            stop.store(true, Ordering::Release);
            let never = std::future::pending::<()>();
            assert!(or_stopped(&stop, never).await.is_err());
        });
    }
}
