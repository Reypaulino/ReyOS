use serde::{Deserialize, Serialize};
#[derive(Deserialize)]
pub struct Input {
    pub frame_ms: Vec<f64>,
}
#[derive(Serialize, Debug)]
pub struct Summary {
    pub frames: usize,
    pub average_fps: f64,
    pub median_frame_ms: f64,
    pub p99_frame_ms: f64,
    pub one_percent_low_fps: f64,
}
pub fn summarize(input: Input) -> Result<Summary, &'static str> {
    let mut v = input.frame_ms;
    if v.len() < 100
        || v.len() > 1_000_000
        || v.iter()
            .any(|x| !x.is_finite() || *x <= 0.0 || *x > 60000.0)
    {
        return Err("Expected 100–1000000 positive frame durations in milliseconds");
    }
    let n = v.len();
    let mean = v.iter().sum::<f64>() / n as f64;
    v.sort_by(f64::total_cmp);
    let median = if n.is_multiple_of(2) {
        (v[n / 2 - 1] + v[n / 2]) / 2.0
    } else {
        v[n / 2]
    };
    let tail = n.div_ceil(100);
    let slow = v[n - tail..].iter().sum::<f64>() / tail as f64;
    Ok(Summary {
        frames: n,
        average_fps: 1000.0 / mean,
        median_frame_ms: median,
        p99_frame_ms: v[(n * 99).div_ceil(100) - 1],
        one_percent_low_fps: 1000.0 / slow,
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn slow_frames() {
        let mut v = vec![10.; 100];
        v[99] = 50.;
        let s = summarize(Input { frame_ms: v }).unwrap();
        assert_eq!(s.one_percent_low_fps, 20.);
        assert_eq!(s.median_frame_ms, 10.);
        assert!(s.average_fps < 100.);
    }
    #[test]
    fn rejects_invalid() {
        assert!(
            summarize(Input {
                frame_ms: vec![0.; 100]
            })
            .is_err()
        );
    }
}
