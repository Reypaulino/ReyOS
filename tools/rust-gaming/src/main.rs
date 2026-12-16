#![forbid(unsafe_code)]
use std::{fs,io::{self,Read},path::Path};
use reyos_gaming_engine::{ScanRequest,scan,gpus,metrics};
fn run()->Result<(),Box<dyn std::error::Error>>{
    let args:Vec<_>=std::env::args().collect();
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
        Some("version") if args.len()==2=>println!("1"),
        _=>return Err("Usage: reyos-gaming-engine scan|gpus|metrics|version".into())
    }
    Ok(())
}
fn main(){if let Err(e)=run(){eprintln!("reyos-gaming-engine: {e}");std::process::exit(1);}}
