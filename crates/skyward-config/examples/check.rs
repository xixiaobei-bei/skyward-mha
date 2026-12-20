fn main() {
    let path = std::env::args().nth(1).expect("path");
    let text = std::fs::read_to_string(&path).expect("read");
    match skyward_config::DeviceConfig::parse(&text) {
        Ok(c) => println!("OK: codename={} model={} ab={} display={}x{}", c.device.codename, c.device.model, c.device.ab, c.display.width, c.display.height),
        Err(e) => { eprintln!("PARSE ERROR: {e:#}"); std::process::exit(1); }
    }
}
