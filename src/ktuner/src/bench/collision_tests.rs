use super::*;
use std::fs;
use std::process::Command;
use std::time::{SystemTime, UNIX_EPOCH};

#[test]
fn scratch_collisions_leave_existing_files_and_links_untouched() {
    const CHILD: &str = "KTUNER_SCRATCH_COLLISION_CHILD";
    if let Ok(mode) = std::env::var(CHILD) {
        let cwd = std::env::current_dir().unwrap();
        // Never run the fixture against a fallback directory outside this sandbox.
        assert_eq!(bench_io_dir(), cwd.to_string_lossy());
        let throughput = mode.starts_with("throughput");
        let name = if throughput {
            "ktuner_io_tput_bench"
        } else {
            "ktuner_io_bench"
        };
        let path = bench_io_path(cwd.to_str().unwrap(), name);
        if mode.ends_with("fresh") {
            let result = if throughput {
                bench_io_throughput()
            } else {
                bench_io_latency()
            }
            .unwrap();
            assert!(result.value.is_finite());
            assert!(result.value > 0.0);
            assert!(!std::path::Path::new(&path).exists());
            return;
        }
        let original = b"existing file must survive a scratch-name collision";
        let target = cwd.join("fixture-target");
        if mode.ends_with("link") {
            fs::write(&target, original).unwrap();
            std::os::unix::fs::symlink(&target, &path).unwrap();
        } else {
            fs::write(&path, original).unwrap();
        }
        let result = if throughput {
            bench_io_throughput()
        } else {
            bench_io_latency()
        };
        assert!(
            result.is_err(),
            "an existing scratch path must not be opened for truncation"
        );
        assert_eq!(fs::read(&path).unwrap(), original);
        if mode.ends_with("link") {
            assert!(fs::symlink_metadata(&path)
                .unwrap()
                .file_type()
                .is_symlink());
            assert_eq!(fs::read(target).unwrap(), original);
        }
        return;
    }
    let unique = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let base = bench_io_dir();
    if is_tmpfs(&base) {
        // No disk-backed candidate exists. Running a child would select the
        // shared /tmp fallback instead of its private fixture directory.
        eprintln!("skipping scratch fixtures: no disk-backed benchmark directory");
        return;
    }
    let root = std::path::Path::new(&base)
        .join(format!(".scratch-fixture-{}-{unique}", std::process::id()));
    fs::create_dir(&root).unwrap();
    let mut failures = Vec::new();
    for mode in [
        "latency-file",
        "latency-link",
        "throughput-file",
        "throughput-link",
        "latency-fresh",
        "throughput-fresh",
    ] {
        let dir = root.join(mode);
        fs::create_dir(&dir).unwrap();
        let result = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "bench::collision_tests::scratch_collisions_leave_existing_files_and_links_untouched", "--nocapture"])
            .current_dir(&dir).env(CHILD, mode).output().unwrap();
        if !result.status.success() {
            failures.push(format!(
                "{mode}: {}\n{}",
                String::from_utf8_lossy(&result.stdout),
                String::from_utf8_lossy(&result.stderr)
            ));
        }
    }
    fs::remove_dir_all(root).unwrap();
    assert!(failures.is_empty(), "{}", failures.join("\n"));
}

#[test]
fn file_size_limit_signal_does_not_leave_scratch_files() {
    use std::os::unix::process::{CommandExt, ExitStatusExt};

    const CHILD: &str = "KTUNER_SCRATCH_FSIZE_CHILD";
    if let Ok(mode) = std::env::var(CHILD) {
        let cwd = std::env::current_dir().unwrap();
        // Never run the fixture against a fallback directory outside this sandbox.
        assert_eq!(bench_io_dir(), cwd.to_string_lossy());
        if mode == "latency" {
            let _ = bench_io_latency();
        } else {
            let _ = bench_io_throughput();
        }
        return;
    }

    let base = if std::path::Path::new("/var/tmp").is_dir() && !is_tmpfs("/var/tmp") {
        "/var/tmp".to_string()
    } else {
        bench_io_dir()
    };
    if is_tmpfs(&base) {
        eprintln!("skipping file-size fixtures: no disk-backed benchmark directory");
        return;
    }
    let unique = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let root =
        std::path::Path::new(&base).join(format!(".fsize-fixture-{}-{unique}", std::process::id()));
    fs::create_dir(&root).unwrap();
    for (mode, limit_mib) in [("latency", 1u64), ("throughput", 8u64)] {
        let dir = root.join(mode);
        fs::create_dir(&dir).unwrap();
        let mut command = Command::new(std::env::current_exe().unwrap());
        command
            .args([
                "--exact",
                "bench::collision_tests::file_size_limit_signal_does_not_leave_scratch_files",
                "--nocapture",
            ])
            .current_dir(&dir)
            .env(CHILD, mode);
        unsafe {
            command.pre_exec(move || {
                let core = libc::rlimit {
                    rlim_cur: 0,
                    rlim_max: 0,
                };
                if libc::setrlimit(libc::RLIMIT_CORE, &core) != 0 {
                    return Err(std::io::Error::last_os_error());
                }
                let fsize = libc::rlimit {
                    rlim_cur: limit_mib << 20,
                    rlim_max: limit_mib << 20,
                };
                if libc::setrlimit(libc::RLIMIT_FSIZE, &fsize) != 0 {
                    return Err(std::io::Error::last_os_error());
                }
                libc::signal(libc::SIGXFSZ, libc::SIG_DFL);
                Ok(())
            });
        }
        let output = command.output().unwrap();
        assert_eq!(
            output.status.signal(),
            Some(libc::SIGXFSZ),
            "{mode} child was not stopped by SIGXFSZ: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let leftovers: Vec<_> = fs::read_dir(&dir)
            .unwrap()
            .map(|entry| entry.unwrap().file_name())
            .collect();
        assert!(
            leftovers.is_empty(),
            "{mode} left scratch files behind: {leftovers:?}"
        );
    }
    fs::remove_dir_all(root).unwrap();
}
