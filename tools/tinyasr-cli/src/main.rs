use std::env;
use std::fs;
use std::process;

fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 8);
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out
}

fn read_f32le_pcm(path: &str) -> Result<Vec<f32>, String> {
    let raw = fs::read(path).map_err(|e| format!("Failed to read PCM {path}: {e}"))?;
    let mut pcm = Vec::with_capacity(raw.len() / 4);
    for chunk in raw.chunks_exact(4) {
        pcm.push(f32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]));
    }
    Ok(pcm)
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let mut model_path = String::new();
    let mut vad_path = String::new();
    let mut pcm_path = String::new();
    let mut lid_path = String::new();
    let mut lang = String::from("en");
    let mut beam: usize = tinyasr::DEFAULT_BEAM;
    let mut debug = false;

    let mut i = 1;
    while i < args.len() {
        match args[i].as_str() {
            "--model" if i + 1 < args.len() => { model_path = args[i + 1].clone(); i += 2; }
            "--vad" if i + 1 < args.len() => { vad_path = args[i + 1].clone(); i += 2; }
            "--pcm" if i + 1 < args.len() => { pcm_path = args[i + 1].clone(); i += 2; }
            "--lid" if i + 1 < args.len() => { lid_path = args[i + 1].clone(); i += 2; }
            "--lang" if i + 1 < args.len() => { lang = args[i + 1].clone(); i += 2; }
            "--beam" if i + 1 < args.len() => {
                beam = args[i + 1].parse().unwrap_or(tinyasr::DEFAULT_BEAM);
                i += 2;
            }
            "--debug" => { debug = true; i += 1; }
            "--version" => {
                println!("tinyasr-cli 0.1.0 (tinyasr v{})", tinyasr::version());
                return;
            }
            other => {
                eprintln!("Unknown argument: {other}");
                process::exit(2);
            }
        }
    }

    if model_path.is_empty() || vad_path.is_empty() || pcm_path.is_empty() {
        eprintln!("Usage: tinyasr-cli --model <model.tzf> --vad <silero_vad.onnx> --pcm <audio_16k_f32le.pcm> [--lang en|auto] [--lid <tinylid.bin>] [--beam 4]");
        process::exit(2);
    }

    let asr_bytes = fs::read(&model_path).unwrap_or_else(|e| { eprintln!("Read model failed: {e}"); process::exit(1); });
    let vad_bytes = fs::read(&vad_path).unwrap_or_else(|e| { eprintln!("Read vad failed: {e}"); process::exit(1); });
    let pcm = read_f32le_pcm(&pcm_path).unwrap_or_else(|e| { eprintln!("{e}"); process::exit(1); });

    let models = tinyasr::Models::load(tinyasr::Files { asr: &asr_bytes, vad: &vad_bytes })
        .unwrap_or_else(|e| { eprintln!("tinyasr::Models::load failed: {e}"); process::exit(1); });

    let resolved_lang = if lang.eq_ignore_ascii_case("auto") && !lid_path.is_empty() {
        let lid_bytes = fs::read(&lid_path).unwrap_or_else(|e| { eprintln!("Read lid failed: {e}"); process::exit(1); });
        let mut lid = tinyasr::lid::Model::from_bytes(&lid_bytes)
            .unwrap_or_else(|e| { eprintln!("tinylid load failed: {e}"); process::exit(1); });
        let _ = lid.set_vad(&vad_bytes);
        lid.detect(&pcm, &models.langs()).map_or_else(
            || models.langs().first().map(|s| s.to_string()).unwrap_or_else(|| "en".to_string()),
            |(code, _p)| code,
        )
    } else if lang.eq_ignore_ascii_case("auto") {
        models.langs().first().map(|s| s.to_string()).unwrap_or_else(|| "en".to_string())
    } else {
        lang
    };

    let mut tr = tinyasr::Transcription::new(&models, &resolved_lang, beam)
        .unwrap_or_else(|e| { eprintln!("tinyasr::Transcription::new failed: {e}"); process::exit(1); });
    if debug {
        eprintln!("langs={:?} resolved_lang={} pcm_samples={}", models.langs(), resolved_lang, pcm.len());
        let vad = tinyasr::Vad::from_onnx(&vad_bytes).expect("vad");
        let mut vst = tinyasr::VadState::new();
        let mut max_p = 0.0f32;
        let mut above = 0usize;
        for c in pcm.chunks_exact(512) {
            let p = vad.chunk(&mut vst, c);
            if p > max_p { max_p = p; }
            if p > 0.3 { above += 1; }
        }
        eprintln!("vad_max_p={max_p:.4} vad_chunks_gt_0.3={above}");
    }
    tr.push(&pcm);
    tr.finish();

    let mut emitted = 0usize;
    for words in tr {
        if words.is_empty() {
            continue;
        }
        let start = words.first().map(|w| w.start).unwrap_or(0.0);
        let end = words.last().map(|w| w.end).unwrap_or(start);
        let mut text = String::new();
        for w in &words {
            if !text.is_empty() && !w.join {
                text.push(' ');
            }
            text.push_str(&w.text);
        }
        let trimmed = text.trim();
        if !trimmed.is_empty() {
            emitted += 1;
            println!(
                "{{\"start\":{:.3},\"end\":{:.3},\"lang\":\"{}\",\"text\":\"{}\"}}",
                start,
                end,
                json_escape(&resolved_lang),
                json_escape(trimmed)
            );
        }
    }
    if debug {
        eprintln!("transcription_emitted={emitted}");
        let mut s = tinyasr::Session::new(&models, &resolved_lang, Default::default()).unwrap();
        let mut sess_cnt = 0usize;
        let mut last_partial = String::new();
        for chunk in pcm.iter().take(16000 * 12).copied().collect::<Vec<f32>>().chunks(5120) {
            for ev in s.push(chunk) {
                match ev {
                    tinyasr::Event::Commit(ws) => {
                        sess_cnt += ws.len();
                        eprintln!("SESS_COMMIT: {:?}", ws.iter().map(|w| &w.text).collect::<Vec<_>>());
                    }
                    tinyasr::Event::Partial { open, tail } => {
                        let ptxt = open.iter().chain(tail.iter()).map(|w| w.text.as_str()).collect::<Vec<_>>().join(" ");
                        if ptxt != last_partial && !ptxt.is_empty() {
                            last_partial = ptxt.clone();
                            eprintln!("PARTIAL: {ptxt}");
                        }
                    }
                    tinyasr::Event::Replace(ws) => {
                        eprintln!("REPLACE: {:?}", ws.iter().map(|w| &w.text).collect::<Vec<_>>());
                    }
                    tinyasr::Event::Eou { at, p } => {
                        eprintln!("EOU at={at:.2} p={p:.2}");
                    }
                }
            }
        }
        for ev in s.finish() {
            match ev {
                tinyasr::Event::Commit(ws) => {
                    sess_cnt += ws.len();
                    eprintln!("SESS_FINISH_COMMIT: {:?}", ws.iter().map(|w| &w.text).collect::<Vec<_>>());
                }
                tinyasr::Event::Replace(ws) => {
                    eprintln!("SESS_FINISH_REPLACE: {:?}", ws.iter().map(|w| &w.text).collect::<Vec<_>>());
                }
                _ => {}
            }
        }
        eprintln!("session_words={sess_cnt}");
    }
}
