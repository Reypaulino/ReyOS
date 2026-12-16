#![forbid(unsafe_code)]
use reyos_gaming_engine::{ScanRequest, gpus, metrics, scan};
use std::{
    fs,
    io::{self, Read},
    path::Path,
};
fn input<T: serde::de::DeserializeOwned>(limit: u64) -> Result<T, Box<dyn std::error::Error>> {
    let mut bytes = Vec::new();
    io::stdin().take(limit + 1).read_to_end(&mut bytes)?;
    if bytes.len() as u64 > limit {
        return Err("Request too large".into());
    }
    Ok(serde_json::from_slice(&bytes)?)
}
fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args().collect();
    match args.get(1).map(String::as_str){
        Some("scan") if args.len()==2=>{
            let mut input=Vec::new();io::stdin().take(1024*1024+1).read_to_end(&mut input)?;
            if input.len()>1024*1024{return Err("Request too large".into());}
            let req:ScanRequest=serde_json::from_slice(&input)?;
            if req.roots.len()>64||req.extensions.len()>64||req.roots.iter().any(|p|!p.is_absolute()){return Err("Invalid scan request".into());}
            println!("{}",serde_json::to_string(&scan(&req))?);
        }
        Some("gpus") if args.len()==2=>println!("{}",serde_json::to_string(&gpus(Path::new("/sys/class/drm"))?)?),
        Some("metrics") if args.len()==2=>{
            let m=metrics(&fs::read_to_string("/proc/stat")?,&fs::read_to_string("/proc/meminfo")?).ok_or("Invalid system metrics")?;
            println!("{}",serde_json::to_string(&m)?);
        }
        Some("benchmark") if args.len()==2=>println!("{}",serde_json::to_string(&reyos_gaming_engine::benchmark::summarize(input(32*1024*1024)?)?)?),
        Some("profile") if args.len()==2=>println!("{}",serde_json::to_string(&reyos_gaming_engine::profile::plan(input(65536)?)?)?),
        Some("compatibility-check") if args.len()==2=>println!("{}",reyos_gaming_engine::compatibility::validate(&input(65536)?)),
        Some("launch") if args.len()==2=>println!("{}",serde_json::to_string(&reyos_gaming_engine::launch::supervise(input(1024*1024)?)?)?),
        Some("version") if args.len()==2=>println!("1"),
        _=>return Err("Usage: reyos-gaming-engine scan|gpus|metrics|benchmark|profile|compatibility-check|launch|version".into())
    }
    Ok(())
}
fn main() {
    if let Err(e) = run() {
        eprintln!("reyos-gaming-engine: {e}");
        std::process::exit(1);
    }
}
