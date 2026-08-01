//! todo-stt — тонкая обёртка над whisper.cpp (`whisper-cli`).
//!
//! Держит PyTorch/openai-whisper вне процесса Python-демона:
//! модель грузится в отдельном короткоживущем процессе и освобождает RAM.
//!
//! Usage:
//!   todo-stt --wav /path/file.wav [--lang ru] [--model tiny|base|small|...]
//!
//! Env:
//!   WHISPER_CPP_BIN   путь к whisper-cli (default: whisper-cli в PATH)
//!   WHISPER_CPP_MODEL путь к ggml-*.bin
//!   WHISPER_MODEL     tiny|base|small|medium|large → ggml-<name>.bin
//!   TORCH_NUM_THREADS / OMP_NUM_THREADS — число потоков (default 2)

use std::env;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

fn usage() -> ! {
    eprintln!(
        "usage: todo-stt --wav <file.wav> [--lang ru] [--model tiny]\n\
         env: WHISPER_CPP_BIN WHISPER_CPP_MODEL WHISPER_MODEL"
    );
    std::process::exit(2);
}

fn arg_value(args: &[String], flag: &str) -> Option<String> {
    args.iter()
        .position(|a| a == flag)
        .and_then(|i| args.get(i + 1).cloned())
}

fn default_model_dir() -> PathBuf {
    if let Ok(xdg) = env::var("XDG_CACHE_HOME") {
        return PathBuf::from(xdg).join("whisper.cpp");
    }
    dirs_fallback_home().join(".cache").join("whisper.cpp")
}

fn dirs_fallback_home() -> PathBuf {
    env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

fn resolve_model(name: &str) -> PathBuf {
    if let Ok(p) = env::var("WHISPER_CPP_MODEL") {
        let pb = PathBuf::from(&p);
        if pb.is_file() {
            return pb;
        }
    }
    let name = name.trim();
    let as_path = PathBuf::from(name);
    if as_path.is_file() {
        return as_path;
    }
    let file = if name.starts_with("ggml-") && name.ends_with(".bin") {
        name.to_string()
    } else {
        format!("ggml-{name}.bin")
    };
    let candidates = [
        default_model_dir().join(&file),
        PathBuf::from("/usr/share/whisper.cpp").join(&file),
        PathBuf::from("models").join(&file),
    ];
    for c in candidates {
        if c.is_file() {
            return c;
        }
    }
    default_model_dir().join(file)
}

fn find_whisper_cli() -> PathBuf {
    if let Ok(p) = env::var("WHISPER_CPP_BIN") {
        return PathBuf::from(p);
    }
    PathBuf::from("whisper-cli")
}

fn threads() -> String {
    env::var("TORCH_NUM_THREADS")
        .or_else(|_| env::var("OMP_NUM_THREADS"))
        .unwrap_or_else(|_| "2".into())
}

/// Убрать [служебные] куски и склеить строки.
fn clean_transcript(raw: &str) -> String {
    let mut out = String::new();
    let mut depth = 0i32;
    for c in raw.chars() {
        match c {
            '[' => depth += 1,
            ']' => {
                if depth > 0 {
                    depth -= 1;
                }
            }
            _ if depth == 0 => out.push(c),
            _ => {}
        }
    }
    out.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let wav = arg_value(&args, "--wav").unwrap_or_else(|| usage());
    let lang = arg_value(&args, "--lang").unwrap_or_else(|| "ru".into());
    let model_name = arg_value(&args, "--model")
        .or_else(|| env::var("WHISPER_MODEL").ok())
        .unwrap_or_else(|| "tiny".into());

    let wav_path = Path::new(&wav);
    if !wav_path.is_file() {
        eprintln!("todo-stt: wav not found: {wav}");
        std::process::exit(1);
    }

    let model = resolve_model(&model_name);
    if !model.is_file() {
        eprintln!(
            "todo-stt: model not found: {}\n\
             Download:\n  bash setup_whisper_cpp_arch.sh",
            model.display()
        );
        std::process::exit(1);
    }

    let bin = find_whisper_cli();
    let t = threads();

    let mut cmd = Command::new(&bin);
    cmd.arg("-m")
        .arg(&model)
        .arg("-l")
        .arg(&lang)
        .arg("-nt")
        .arg("-np")
        .arg("-t")
        .arg(&t)
        .arg(wav_path)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let out = match cmd.output() {
        Ok(o) => o,
        Err(e) => {
            eprintln!(
                "todo-stt: failed to run {}: {e}\nInstall: sudo pacman -S whisper-cpp",
                bin.display()
            );
            std::process::exit(1);
        }
    };

    let stdout = String::from_utf8_lossy(&out.stdout);
    let stderr = String::from_utf8_lossy(&out.stderr);
    let text = clean_transcript(&stdout);

    if !out.status.success() && text.is_empty() {
        eprintln!("todo-stt: whisper-cli failed: {stderr}");
        std::process::exit(out.status.code().unwrap_or(1));
    }

    println!("{text}");
}
