mod engine;
mod ledger;
mod market;

use engine::Engine;
use market::{MarketEvent, Rules, INPUT_HEADER};
use std::env;
use std::io::{self, BufRead, BufReader, Read};

fn limited_line(reader: &mut impl BufRead, line: &mut String) -> io::Result<usize> {
    line.clear();
    let count = reader.take(513).read_line(line)?;
    if count > 512 || (count > 0 && !line.ends_with('\n')) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "incomplete or oversized input line",
        ));
    }
    Ok(count)
}

fn replay(args: &[String]) -> Result<(), Box<dyn std::error::Error>> {
    let rules = Rules::parse(args)?;
    let mut source = BufReader::new(io::stdin().lock());
    let mut line = String::new();
    limited_line(&mut source, &mut line)?;
    if line.trim_end() != INPUT_HEADER {
        return Err("unexpected input header; see docs/formats.md".into());
    }
    let mut engine = Engine::new(&rules, io::BufWriter::new(io::stdout().lock()))?;
    let mut rows = 0;
    while limited_line(&mut source, &mut line)? != 0 {
        rows += 1;
        if rows > 1_000_000 {
            return Err("event count exceeds replay budget".into());
        }
        let event: MarketEvent = line
            .trim_end()
            .parse()
            .map_err(|error| format!("row {rows}: {error}"))?;
        engine
            .on_event(event)
            .map_err(|error| format!("row {rows}: {error}"))?;
    }
    engine.finish()?;
    Ok(())
}

fn main() -> std::process::ExitCode {
    let args: Vec<_> = env::args().skip(1).collect();
    match args.split_first() {
        Some((command, rest)) if command == "replay" => match replay(rest) {
            Ok(()) => std::process::ExitCode::SUCCESS,
            Err(error) => {
                eprintln!("replay: {error}");
                std::process::ExitCode::FAILURE
            }
        },
        Some((command, rest)) if command == "--version" && rest.is_empty() => {
            println!("spot-foundry {}", env!("CARGO_PKG_VERSION"));
            std::process::ExitCode::SUCCESS
        }
        _ => {
            eprintln!("usage: spot-foundry replay MODE INITIAL TICK LOT MINIMUM FEE SPREAD IMPACT PARTICIPATION LATENCY EXPOSURE DRAWDOWN TURNOVER");
            std::process::ExitCode::FAILURE
        }
    }
}
