use std::fs;
use std::io;

fn main() -> io::Result<()> {
    let os = fs::read_to_string("/etc/os-release")?;
    let name = os.lines()
        .find_map(|line| line.strip_prefix("PRETTY_NAME="))
        .unwrap_or("Unknown Linux")
        .trim_matches('"');
    let architecture = std::env::consts::ARCH;
    let cores = std::thread::available_parallelism()?.get();

    println!("ReyOS System Core");
    println!("Operating system: {name}");
    println!("Architecture: {architecture}");
    println!("Available logical CPUs: {cores}");
    Ok(())
}
