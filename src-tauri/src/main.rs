#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use chrono::Utc;
use reqwest::Client;
use rusqlite::{params, Connection};
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    fs,
    path::PathBuf,
    process::Command,
    sync::{Mutex, atomic::{AtomicU64, Ordering}},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};
use sysinfo::{Disks, Networks, Pid, ProcessesToUpdate, System};
use tauri::{AppHandle, Manager, State};

static NEXT_ID: AtomicU64 = AtomicU64::new(1);
const DEFAULT_LHM_URL: &str = "http://localhost:8085/data.json";
const GROQ_MODEL: &str = "openai/gpt-oss-120b";
const PROPOSAL_TTL_SECONDS: u64 = 120;
const PROTECTED: &[&str] = &[
    "system", "system idle process", "registry", "memory compression",
    "memcompression", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "winlogon.exe", "svchost.exe", "fontdrvhost.exe", "dwm.exe",
    "explorer.exe", "electron.exe", "visyst.exe", "visyst-lite.exe",
    "librehardwaremonitor.exe", "wmiprvse.exe",
];

struct Collector {
    system: System,
    last_process_refresh: Instant,
    cached_processes: Vec<Value>,
    networks: Networks,
    previous_network: Option<(u64, u64, Instant)>,
    issue_since: HashMap<String, Instant>,
    gpu_cache: Option<(Instant, Value)>,
    latency_cache: Option<(Instant, Option<f64>)>,
}

impl Collector {
    fn new() -> Self {
        let mut system = System::new_all().expect("Windows system telemetry initialization failed");
        system.refresh_cpu_usage();
        let networks = Networks::new_with_refreshed_list()
            .expect("Windows network telemetry initialization failed");
        Self {
            system,
            last_process_refresh: Instant::now() - Duration::from_secs(10),
            cached_processes: Vec::new(),
            networks,
            previous_network: None,
            issue_since: HashMap::new(),
            gpu_cache: None,
            latency_cache: None,
        }
    }

    fn collect_base(&mut self) -> Value {
        self.system.refresh_cpu_usage();
        self.system.refresh_memory();

        if self.last_process_refresh.elapsed() >= Duration::from_secs(5) {
            self.system.refresh_processes(ProcessesToUpdate::All, true);
            self.cached_processes = self.sample_processes();
            self.last_process_refresh = Instant::now();
        }

        self.networks.refresh(true);
        let mut received = 0_u64;
        let mut transmitted = 0_u64;
        for (_name, data) in &self.networks {
            received = received.saturating_add(data.received());
            transmitted = transmitted.saturating_add(data.transmitted());
        }
        let now = Instant::now();
        let (download_kbps, upload_kbps) = if let Some((old_rx, old_tx, old_at)) = self.previous_network {
            let elapsed = now.duration_since(old_at).as_secs_f64().max(0.001);
            (
                Some(((received.saturating_sub(old_rx) as f64 / elapsed) / 1024.0).round()),
                Some(((transmitted.saturating_sub(old_tx) as f64 / elapsed) / 1024.0).round()),
            )
        } else { (None, None) };
        self.previous_network = Some((received, transmitted, now));

        let total_ram = self.system.total_memory() as f64 / 1_048_576.0;
        let used_ram = self.system.used_memory() as f64 / 1_048_576.0;
        let used_pct = if total_ram > 0.0 { used_ram / total_ram * 100.0 } else { 0.0 };
        let partitions: Vec<Value> = Disks::new_with_refreshed_list()
            .map(|disks| {
                disks.iter().map(|disk| {
                    let total = disk.total_space() as f64 / 1_073_741_824.0;
                    let free = disk.available_space() as f64 / 1_073_741_824.0;
                    let used = (total - free).max(0.0);
                    json!({
                        "device": disk.name().to_string_lossy(),
                        "mountpoint": disk.mount_point().to_string_lossy(),
                        "total_gb": round1(total),
                        "used_gb": round1(used),
                        "free_gb": round1(free),
                        "used_pct": if total > 0.0 { round1(used / total * 100.0) } else { Value::Null }
                    })
                }).collect()
            })
            .unwrap_or_default();

        let cpus = self.system.cpus();
        let logical = cpus.len();
        let physical = System::physical_core_count().unwrap_or(logical);
        let frequency = cpus.first().map(|cpu| cpu.frequency() as f64);
        let top_processes = self.cached_processes.clone();
        let own_pid = std::process::id();
        let own = self.system.process(Pid::from_u32(own_pid));
        let runtime_memory = own.map(|p| p.memory() as f64 / 1_048_576.0).unwrap_or(0.0);
        let runtime_cpu = own.map(|p| p.cpu_usage() as f64 / logical.max(1) as f64).unwrap_or(0.0);

        json!({
            "timestamp": Utc::now().to_rfc3339(),
            "cpu": {
                "total_usage_pct": round1(self.system.global_cpu_usage() as f64),
                "logical_cores": logical,
                "physical_cores": physical,
                "frequency_mhz": {"current": frequency, "min": null, "max": null},
                "temperature_c": null
            },
            "ram": {
                "total_mb": round1(total_ram),
                "used_mb": round1(used_ram),
                "available_mb": round1((total_ram - used_ram).max(0.0)),
                "used_pct": round1(used_pct)
            },
            "gpu": [],
            "temperatures_c": {},
            "fans": [],
            "storage": {"partitions": partitions, "io_throughput": {"read_kbps": null, "write_kbps": null}},
            "network": {
                "throughput": {"download_kbps": download_kbps, "upload_kbps": upload_kbps},
                "latency": {"method": "tcp_connect", "latency_ms": null},
                "interfaces": []
            },
            "power": {"cpu_package_power_w": null, "gpu_power_draw_w": [], "note": "Power sensors are reported only when the hardware provider exposes them."},
            "battery": null,
            "top_processes": top_processes,
            "runtime_overhead": {"cpu_pct_single_core": round1(runtime_cpu), "memory_mb": round1(runtime_memory)},
            "sources": {"windows_gpu_counters_available": false, "lhm_available": false},
            "warnings": []
        })
    }

    fn sample_processes(&self) -> Vec<Value> {
        let mut rows: Vec<Value> = self.system.processes().iter().filter_map(|(pid, process)| {
            let name = process.name().to_string_lossy().trim().to_string();
            if name.is_empty() || name.eq_ignore_ascii_case("System Idle Process") { return None; }
            let cpu = process.cpu_usage() as f64 / self.system.cpus().len().max(1) as f64;
            let memory = process.memory() as f64 / 1_048_576.0;
            Some(json!({
                "pid": pid.as_u32(),
                "name": name,
                "cpu_pct": round1(cpu),
                "memory_mb": round1(memory),
                "start_time": process.start_time()
            }))
        }).collect();

        rows.sort_by(|a, b| {
            let score = |v: &Value| v["cpu_pct"].as_f64().unwrap_or(0.0) + v["memory_mb"].as_f64().unwrap_or(0.0) / 80.0;
            score(b).partial_cmp(&score(a)).unwrap_or(std::cmp::Ordering::Equal)
        });
        rows.truncate(12);
        rows
    }

    fn build_intelligence(&mut self, tick: &Value) -> Value {
        let now = Instant::now();
        let mut issues = Vec::new();
        let ram = tick["ram"]["used_pct"].as_f64().unwrap_or(0.0);
        let cpu = tick["cpu"]["total_usage_pct"].as_f64().unwrap_or(0.0);

        let checks = [
            ("memory", ram, 85.0, 20.0, "System memory pressure is elevated", "Review memory-heavy applications, save your work, and close only applications you recognize and no longer need."),
            ("cpu", cpu, 90.0, 30.0, "CPU usage is sustained at a high level", "Review the top sampled CPU processes and allow short-lived workloads to finish."),
        ];
        for (key, value, threshold, duration, title, recommendation) in checks {
            if value >= threshold {
                let since = self.issue_since.entry(key.to_string()).or_insert(now);
                let observed = now.duration_since(*since).as_secs_f64();
                if observed >= duration {
                    issues.push(json!({
                        "id": key, "category": if key == "memory" {"MEMORY"} else {"CPU"},
                        "severity": if value >= 95.0 {"critical"} else {"warning"},
                        "title": title,
                        "evidence": {"value": round1(value), "unit": "%", "observed_duration_seconds": observed.round()},
                        "recommendation": recommendation,
                        "probable_causes": []
                    }));
                }
            } else { self.issue_since.remove(key); }
        }

        let mut top_cpu = tick["top_processes"].as_array().cloned().unwrap_or_default();
        top_cpu.sort_by(|a,b| b["cpu_pct"].as_f64().unwrap_or(0.0).partial_cmp(&a["cpu_pct"].as_f64().unwrap_or(0.0)).unwrap_or(std::cmp::Ordering::Equal));
        let mut top_memory = tick["top_processes"].as_array().cloned().unwrap_or_default();
        top_memory.sort_by(|a,b| b["memory_mb"].as_f64().unwrap_or(0.0).partial_cmp(&a["memory_mb"].as_f64().unwrap_or(0.0)).unwrap_or(std::cmp::Ordering::Equal));
        let status = if issues.iter().any(|i| i["severity"] == "critical") {"critical"} else if issues.is_empty() {"healthy"} else {"warning"};
        json!({
            "overall_status": status,
            "generated_at": tick["timestamp"],
            "summary": if issues.is_empty() {"No sustained performance issues detected from the available telemetry.".to_string()} else {format!("{} sustained performance issue(s) detected.", issues.len())},
            "active_issue_count": issues.len(),
            "issues": issues,
            "process_analysis": {
                "sampled_process_count": tick["top_processes"].as_array().map(|v| v.len()).unwrap_or(0),
                "top_cpu": top_cpu.first().cloned().unwrap_or(Value::Null),
                "top_memory": top_memory.first().cloned().unwrap_or(Value::Null),
                "notable_during_pressure": []
            }
        })
    }
}

struct Proposal {
    id: String,
    pid: u32,
    name: String,
    start_time: u64,
    action: String,
    expires_at: u64,
    previous_priority: String,
    before_cpu: f64,
    before_ram: f64,
}

struct AppState {
    collector: Mutex<Collector>,
    proposals: Mutex<HashMap<String, Proposal>>,
    latest_snapshot: Mutex<Value>,
}

impl AppState {
    fn new() -> Self {
        Self {
            collector: Mutex::new(Collector::new()),
            proposals: Mutex::new(HashMap::new()),
            latest_snapshot: Mutex::new(json!({})),
        }
    }
}

fn round1(value: f64) -> Value {
    if value.is_finite() { json!((value * 10.0).round() / 10.0) } else { Value::Null }
}

fn now_seconds() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs()
}

fn measure_tcp_connect_latency() -> Option<f64> {
    use std::net::{SocketAddr, TcpStream};
    let address: SocketAddr = "1.1.1.1:443".parse().ok()?;
    let started = Instant::now();
    TcpStream::connect_timeout(&address, Duration::from_millis(500)).ok()?;
    Some(round1(started.elapsed().as_secs_f64() * 1000.0).as_f64().unwrap_or(0.0))
}


fn app_data_dir(app: &AppHandle) -> Result<PathBuf, String> {
    let path = app.path().app_local_data_dir().map_err(|e| e.to_string())?;
    fs::create_dir_all(&path).map_err(|e| e.to_string())?;
    Ok(path)
}

fn config_path(app: &AppHandle) -> Result<PathBuf, String> {
    let path = app.path().app_config_dir().map_err(|e| e.to_string())?;
    fs::create_dir_all(&path).map_err(|e| e.to_string())?;
    Ok(path.join("settings.env"))
}

fn read_config(app: &AppHandle) -> HashMap<String, String> {
    let mut values = HashMap::new();
    if let Ok(path) = config_path(app) {
        if let Ok(contents) = fs::read_to_string(path) {
            for line in contents.lines() {
                if let Some((key, value)) = line.split_once('=') {
                    values.insert(key.trim().to_string(), value.trim().trim_matches('"').trim_matches('\'').to_string());
                }
            }
        }
    }
    values
}

fn write_config(app: &AppHandle, updates: HashMap<String, String>) -> Result<(), String> {
    let path = config_path(app)?;
    let mut values = read_config(app);
    values.extend(updates);
    let mut content = String::new();
    for key in ["GROQ_API_KEY", "VISYST_GROQ_MODEL", "VISYST_LHM_URL"] {
        if let Some(value) = values.get(key) {
            content.push_str(key);
            content.push('=');
            content.push_str(&value.replace('\r', "").replace('\n', ""));
            content.push('\n');
        }
    }
    let temp = path.with_extension("tmp");
    fs::write(&temp, content).map_err(|e| e.to_string())?;
    fs::rename(temp, path).map_err(|e| e.to_string())
}

fn parse_number(raw: &str) -> Option<f64> {
    let raw = raw.trim();
    let token: String = raw.chars().take_while(|c| c.is_ascii_digit() || *c == ',' || *c == '.' || *c == '-' || *c == '+').collect();
    let normalized = if token.matches(',').count() == 1 && token.split(',').nth(1).map(|v| v.len() == 3).unwrap_or(false) { token.replace(',', "") } else { token.replace(',', ".") };
    normalized.parse::<f64>().ok().filter(|v| v.is_finite())
}

fn walk_lhm(node: &Value, path: &str, out: &mut Vec<Value>) {
    match node {
        Value::Object(map) => {
            let name = map.get("Text").and_then(Value::as_str).unwrap_or("");
            let full = if name.is_empty() { path.to_string() } else if path.is_empty() { name.to_string() } else { format!("{path}/{name}") };
            let kind = map.get("Type").and_then(Value::as_str).unwrap_or("");
            if let Some(value) = map.get("Value").and_then(Value::as_str) {
                out.push(json!({"path": full, "name": name, "type": kind, "value": value}));
            }
            if let Some(children) = map.get("Children").and_then(Value::as_array) {
                for child in children { walk_lhm(child, &full, out); }
            }
        }
        Value::Array(items) => for item in items { walk_lhm(item, path, out); },
        _ => {}
    }
}

async fn fetch_lhm(url: &str) -> (Vec<Value>, bool) {
    let client = match Client::builder().timeout(Duration::from_millis(700)).build() {
        Ok(c) => c, Err(_) => return (Vec::new(), false)
    };
    match client.get(url).send().await {
        Ok(response) if response.status().is_success() => {
            match response.json::<Value>().await {
                Ok(tree) => { let mut sensors=Vec::new(); walk_lhm(&tree, "", &mut sensors); (sensors, true) }
                Err(_) => (Vec::new(), false)
            }
        }
        _ => (Vec::new(), false)
    }
}

fn collect_windows_gpu() -> Value {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let script = r#"
$ErrorActionPreference='SilentlyContinue'
$rows=@()
$qs=@(
 @{Kind='engine';Path='\GPU Engine(*)\Utilization Percentage'},
 @{Kind='shared';Path='\GPU Adapter Memory(*)\Shared Usage'},
 @{Kind='dedicated';Path='\GPU Adapter Memory(*)\Dedicated Usage'},
 @{Kind='committed';Path='\GPU Adapter Memory(*)\Total Committed'}
)
foreach($q in $qs){try{$c=Get-Counter -Counter $q.Path -ErrorAction Stop;foreach($s in $c.CounterSamples){$rows += [pscustomobject]@{Kind=$q.Kind;Path=[string]$s.Path;Value=[double]$s.CookedValue}}}catch{}}
ConvertTo-Json -InputObject @($rows) -Compress
"#;
        let output = Command::new("powershell.exe").args(["-NoLogo","-NoProfile","-NonInteractive","-Command",script]).creation_flags(0x08000000).output();
        if let Ok(output) = output {
            if output.status.success() {
                if let Ok(value) = serde_json::from_slice::<Value>(&output.stdout) {
                    return normalize_gpu_counters(value);
                }
            }
        }
    }
    json!({})
}

fn normalize_gpu_counters(rows: Value) -> Value {
    let rows = rows.as_array().cloned().or_else(|| rows.as_object().map(|_| vec![rows.clone()])).unwrap_or_default();
    let mut engines: HashMap<String, f64> = HashMap::new();
    let mut shared = 0.0;
    let mut dedicated = 0.0;
    let mut committed: Option<f64> = None;
    for row in rows {
        let kind = row["Kind"].as_str().unwrap_or("").to_lowercase();
        let path = row["Path"].as_str().unwrap_or("").to_lowercase();
        let value = row["Value"].as_f64().unwrap_or(0.0).max(0.0);
        if kind == "engine" {
            let engine = path.split("_eng_").nth(1).unwrap_or("unknown").split(')').next().unwrap_or("unknown");
            *engines.entry(engine.to_string()).or_default() += value;
        } else if kind == "shared" { shared += value / 1_048_576.0; }
        else if kind == "dedicated" { dedicated += value / 1_048_576.0; }
        else if kind == "committed" { committed = Some(value / 1_048_576.0); }
    }
    let gpu = engines.values().copied().fold(0.0_f64, f64::max).min(100.0);
    let has_load = !engines.is_empty();
    let has_memory = committed.is_some() || shared > 0.0 || dedicated > 0.0;
    if !has_load && !has_memory { return json!({}); }
    let used = committed.unwrap_or(shared + dedicated);
    json!({
        "name": "Windows GPU",
        "gpu_utilization_pct": if has_load { round1(gpu) } else { Value::Null },
        "gpu_memory_used_mb": if has_memory { round1(used) } else { Value::Null },
        "gpu_memory_type": if shared > 0.0 && dedicated > 0.0 {"mixed"} else if shared > 0.0 {"shared"} else if dedicated > 0.0 {"dedicated"} else if committed.is_some() {"committed"} else {"unknown"},
        "gpu_memory_utilization_pct": null,
        "windows_gpu_counters_available": true
    })
}

fn build_snapshot(base: &mut Value, sensors: &[Value], lhm_available: bool, gpu_counters: Value) {
    let mut cpu_package: Option<f64> = None;
    let mut gpu_temp: Option<f64> = None;
    let mut gpu_load: Option<f64> = None;
    let mut gpu_memory_used: Option<f64> = None;
    let mut fans = Vec::new();
    for sensor in sensors {
        let path = sensor["path"].as_str().unwrap_or("").to_lowercase();
        let kind = sensor["type"].as_str().unwrap_or("").to_lowercase();
        let name = sensor["name"].as_str().unwrap_or("").to_lowercase();
        let raw = sensor["value"].as_str().unwrap_or("");
        let value = match parse_number(raw) { Some(v) => v, None => continue };
        if kind.contains("temperature") || raw.contains('°') {
            if path.contains("cpu") && (path.contains("package") || name.contains("package")) {
                cpu_package = Some(value);
            } else if cpu_package.is_none() && path.contains("cpu") && (name.contains("core") || kind.contains("temperature")) {
                cpu_package = Some(value);
            }
            if path.contains("gpu") || path.contains("graphics") {
                gpu_temp = Some(value);
            }
        }
        if (kind.contains("fan") || raw.to_lowercase().contains("rpm")) && path.contains("fan") {
            fans.push(json!({"name": sensor["path"], "rpm": round1(value)}));
        }
        if (kind.contains("load") || raw.contains('%')) && path.contains("gpu") && !path.contains("video decode") {
            gpu_load = Some(value.min(100.0).max(0.0));
        }
        if path.contains("gpu") && (path.contains("memory") || name.contains("memory")) && raw.to_lowercase().contains("mb") {
            gpu_memory_used = Some(value);
        }
    }

    let mut gpu = gpu_counters;
    if !gpu.is_object() { gpu = json!({}); }
    if !gpu_temp.is_none() { gpu["temperature_c"] = json!(gpu_temp); }
    if !gpu_load.is_none() && gpu["gpu_utilization_pct"].is_null() { gpu["gpu_utilization_pct"] = json!(gpu_load); }
    if !gpu_memory_used.is_none() && gpu["gpu_memory_used_mb"].is_null() { gpu["gpu_memory_used_mb"] = json!(gpu_memory_used); }
    if gpu["name"].is_null() && (gpu_temp.is_some() || gpu_load.is_some() || gpu_memory_used.is_some()) {
        gpu["name"] = json!("GPU");
    }
    let gpu_rows = if gpu.as_object().map(|m| m.len() > 0).unwrap_or(false) { vec![gpu] } else { Vec::new() };
    base["gpu"] = json!(gpu_rows);
    base["temperatures_c"] = json!({"cpu_package": cpu_package, "gpu_core": gpu_temp});
    base["fans"] = json!(fans);
    base["sources"]["lhm_available"] = json!(lhm_available);
    base["sources"]["windows_gpu_counters_available"] = json!(base["gpu"].as_array().and_then(|a|a.first()).map(|g|g["windows_gpu_counters_available"] == true).unwrap_or(false));
    if !lhm_available {
        if let Some(warnings) = base["warnings"].as_array_mut() {
            warnings.push(json!("LibreHardwareMonitor is not reachable; hardware temperatures and fan RPM may be unavailable."));
        }
    }
}

async fn collect_snapshot(app: &AppHandle, state: &AppState) -> Result<Value, String> {
    let (mut base, gpu_cached, latency_cached) = {
        let mut collector = state.collector.lock().map_err(|_| "Collector lock poisoned")?;
        let base = collector.collect_base();
        let gpu = collector.gpu_cache.as_ref().filter(|(at,_)| at.elapsed() < Duration::from_secs(5)).map(|(_,v)| v.clone());
        let latency = collector.latency_cache.as_ref().filter(|(at,_)| at.elapsed() < Duration::from_secs(10)).map(|(_,v)| *v);
        (base, gpu, latency)
    };

    let config = read_config(app);
    let lhm_url = config.get("VISYST_LHM_URL").map(String::as_str).unwrap_or(DEFAULT_LHM_URL);
    let (sensors, lhm_available) = fetch_lhm(lhm_url).await;
    let gpu_counters = if let Some(cached) = gpu_cached {
        cached
    } else {
        let fetched = tokio::task::spawn_blocking(collect_windows_gpu).await.unwrap_or_else(|_| json!({}));
        if let Ok(mut collector) = state.collector.lock() {
            collector.gpu_cache = Some((Instant::now(), fetched.clone()));
        }
        fetched
    };
    let latency = if let Some(cached) = latency_cached {
        cached
    } else {
        let measured = tokio::task::spawn_blocking(measure_tcp_connect_latency).await.unwrap_or(None);
        if let Ok(mut collector) = state.collector.lock() {
            collector.latency_cache = Some((Instant::now(), measured));
        }
        measured
    };

    base["network"]["latency"] = json!({
        "host": "1.1.1.1",
        "port": 443,
        "method": "tcp_connect",
        "latency_ms": latency
    });
    build_snapshot(&mut base, &sensors, lhm_available, gpu_counters);
    {
        let mut collector = state.collector.lock().map_err(|_| "Collector lock poisoned")?;
        base["intelligence"] = collector.build_intelligence(&base);
    }
    if let Ok(mut latest) = state.latest_snapshot.lock() { *latest = base.clone(); }
    Ok(base)
}

#[tauri::command]
async fn get_snapshot(app: AppHandle, state: State<'_, AppState>) -> Result<Value, String> {
    collect_snapshot(&app, &state).await
}

#[tauri::command]
fn get_ai_status(app: AppHandle) -> Value {
    let config = read_config(&app);
    let configured = config.get("GROQ_API_KEY").map(|v| v.len() >= 20).unwrap_or(false);
    json!({"configured": configured, "model": config.get("VISYST_GROQ_MODEL").map(String::as_str).unwrap_or(GROQ_MODEL)})
}

#[tauri::command]
fn save_settings(app: AppHandle, groq_api_key: Option<String>, lhm_url: Option<String>) -> Result<Value, String> {
    let mut updates = HashMap::new();
    if let Some(key) = groq_api_key.map(|v| v.trim().to_string()).filter(|v| !v.is_empty()) {
        if key.len() < 20 || key.len() > 512 || key.contains('\r') || key.contains('\n') {
            return Err("The Groq API key format looks invalid.".into());
        }
        updates.insert("GROQ_API_KEY".to_string(), key);
    }
    if let Some(url) = lhm_url.map(|v| v.trim().to_string()).filter(|v| !v.is_empty()) {
        let parsed = reqwest::Url::parse(&url).map_err(|_| "Enter a valid LibreHardwareMonitor JSON URL.")?;
        if parsed.scheme() != "http" || parsed.username() != "" || parsed.password().is_some() {
            return Err("Use a local HTTP URL without username or password.".into());
        }
        updates.insert("VISYST_LHM_URL".to_string(), parsed.to_string());
    }
    if updates.is_empty() { return Err("Enter a Groq API key or LibreHardwareMonitor URL.".into()); }
    write_config(&app, updates)?;
    Ok(json!({"success": true, "message": "Settings saved securely in the current Windows user profile."}))
}

#[tauri::command]
async fn ask_visyst(app: AppHandle, state: State<'_, AppState>, question: String) -> Result<Value, String> {
    let question = question.trim();
    if question.is_empty() || question.len() > 1200 { return Err("Enter a question between 1 and 1200 characters.".into()); }
    let config = read_config(&app);
    let key = config.get("GROQ_API_KEY").filter(|v| v.len() >= 20).ok_or("Add your Groq API key in Local setup first.")?;
    let model = config.get("VISYST_GROQ_MODEL").map(String::as_str).unwrap_or(GROQ_MODEL);
    let mut snapshot = state.latest_snapshot.lock().map_err(|_| "Snapshot lock poisoned")?.clone();
    // Process IDs and process start times are only needed by the local approval flow.
    // Never send them to the external Groq API.
    if let Some(processes) = snapshot["top_processes"].as_array_mut() {
        for process in processes {
            if let Some(fields) = process.as_object_mut() {
                fields.remove("pid");
                fields.remove("start_time");
            }
        }
    }
    let system = "You are Visyst, a Windows performance assistant. Use only the supplied live telemetry. Explain unavailable sensors honestly. Never claim to change fan speeds. Do not recommend killing Windows system processes, memory compression, or unknown processes. You cannot execute actions; separate process actions require a user approval in the UI. Answer in concise practical language.";
    let user = format!("LATEST LIVE VISYST TELEMETRY:\n{}\n\nUSER QUESTION:\n{}", snapshot, question);
    let client = Client::builder().timeout(Duration::from_secs(30)).build().map_err(|e| e.to_string())?;
    let response = client.post("https://api.groq.com/openai/v1/chat/completions")
        .bearer_auth(key)
        .json(&json!({
            "model": model, "temperature": 0.2, "max_completion_tokens": 700,
            "messages": [{"role":"system","content":system},{"role":"user","content":user}]
        }))
        .send().await.map_err(|e| format!("Groq request failed: {e}"))?;
    let status = response.status();
    let payload: Value = response.json().await.unwrap_or_else(|_| json!({}));
    if !status.is_success() {
        let detail = payload["error"]["message"].as_str().unwrap_or("Groq request failed.");
        return Err(format!("Groq API ({}): {}", status.as_u16(), detail));
    }
    let answer = payload["choices"][0]["message"]["content"].as_str().unwrap_or("").trim();
    if answer.is_empty() { return Err("Groq returned an empty response.".into()); }
    Ok(json!({"answer": answer, "model": model, "tools_used": []}))
}

#[tauri::command]
fn optimization_status() -> Value {
    json!({"supported": cfg!(windows), "actions": if cfg!(windows) {vec!["request_close","lower_priority"]} else {vec![]}})
}

fn is_protected(name: &str) -> bool {
    PROTECTED.iter().any(|p| p.eq_ignore_ascii_case(name.trim()))
}

fn current_process_identity(pid: u32) -> Result<(String,u64), String> {
    let mut system = System::new_all()
        .map_err(|error| format!("Could not initialize process inspection: {error}"))?;
    system.refresh_processes(ProcessesToUpdate::All, true);
    let process = system.process(Pid::from_u32(pid)).ok_or("Process is no longer running.")?;
    Ok((process.name().to_string_lossy().to_string(), process.start_time()))
}

#[cfg(windows)]
fn powershell(script: &str) -> Result<String, String> {
    use std::os::windows::process::CommandExt;
    let output = Command::new("powershell.exe")
        .args(["-NoLogo","-NoProfile","-NonInteractive","-Command",script])
        .creation_flags(0x08000000)
        .output().map_err(|e| e.to_string())?;
    if !output.status.success() {
        let error = String::from_utf8_lossy(&output.stderr).trim().to_string();
        return Err(if error.is_empty() {"Windows process action was rejected.".into()} else {error});
    }
    Ok(String::from_utf8_lossy(&output.stdout).trim().to_string())
}

#[cfg(not(windows))]
fn powershell(_script: &str) -> Result<String, String> {
    Err("Process actions are available only on Windows.".into())
}

#[cfg(windows)]
fn verify_owner_and_priority(pid: u32) -> Result<String, String> {
    let script = format!(
        "$p=Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'; if(-not $p){{exit 2}}; $o=Invoke-CimMethod -InputObject $p -MethodName GetOwner; if($o.ReturnValue -ne 0 -or $o.User -ne $env:USERNAME){{exit 3}}; (Get-Process -Id {pid}).PriorityClass.ToString()"
    );
    powershell(&script)
}

#[cfg(not(windows))]
fn verify_owner_and_priority(_pid: u32) -> Result<String, String> { Err("Windows only".into()) }

fn validate_sample(state: &AppState, pid: u32) -> Result<(String,u64,f64,f64), String> {
    let latest = state.latest_snapshot.lock().map_err(|_| "Snapshot lock poisoned")?.clone();
    let items = latest["top_processes"].as_array().ok_or("Wait for a fresh process sample first.")?;
    let sampled = items.iter().find(|p| p["pid"].as_u64() == Some(pid as u64)).ok_or("This process is not in the latest sampled list.")?;
    let name = sampled["name"].as_str().unwrap_or("").to_string();
    if name.is_empty() || is_protected(&name) { return Err("This system or protected process cannot be changed.".into()); }
    let start_time = sampled["start_time"].as_u64().ok_or("Process identity unavailable.")?;
    let (current_name,current_start) = current_process_identity(pid)?;
    if !current_name.eq_ignore_ascii_case(&name) || current_start != start_time { return Err("The process changed since it was sampled. Refresh and try again.".into()); }
    let _owner_priority = verify_owner_and_priority(pid)?;
    // Store system-wide metrics for before/after verification; never compare
    // per-process MB/CPU samples with whole-system percentages.
    let cpu = latest["cpu"]["total_usage_pct"].as_f64().unwrap_or(0.0);
    let ram = latest["ram"]["used_pct"].as_f64().unwrap_or(0.0);
    Ok((name,start_time,cpu,ram))
}

#[tauri::command]
fn create_proposal(state: State<'_, AppState>, pid: u32, action: String) -> Result<Value, String> {
    if !cfg!(windows) { return Err("Process actions are available only on Windows.".into()); }
    if action != "request_close" && action != "lower_priority" { return Err("Unsupported process action.".into()); }
    let (name,start_time,cpu,ram) = validate_sample(&state, pid)?;
    let previous_priority = verify_owner_and_priority(pid)?;
    if action == "lower_priority" && previous_priority != "Normal" && previous_priority != "AboveNormal" {
        return Err("Only Normal or AboveNormal process priority can be lowered.".into());
    }
    let id = format!("{pid}-{}-{}", now_seconds(), NEXT_ID.fetch_add(1, Ordering::Relaxed));
    let expires_at = now_seconds() + PROPOSAL_TTL_SECONDS;
    state.proposals.lock().map_err(|_| "Proposal lock poisoned")?.insert(id.clone(), Proposal {
        id: id.clone(), pid, name: name.clone(), start_time, action: action.clone(),
        expires_at, previous_priority, before_cpu: cpu, before_ram: ram
    });
    Ok(json!({
        "proposal_id":id,"pid":pid,"process_name":name,"action":action,"status":"pending_approval",
        "expires_at":expires_at,"risk":if action=="request_close" {"The application will receive a normal Windows close request and can prompt you to save work."} else {"The process will run at BelowNormal priority until restored."}
    }))
}

#[tauri::command]
async fn approve_proposal(app: AppHandle, state: State<'_, AppState>, proposal_id: String) -> Result<Value, String> {
    let proposal = {
        let mut proposals = state.proposals.lock().map_err(|_| "Proposal lock poisoned")?;
        proposals.remove(&proposal_id).ok_or("Proposal expired, was cancelled, or was already used.")?
    };
    if now_seconds() > proposal.expires_at { return Err("Proposal expired. Create a new one.".into()); }
    let (name,start_time,_,_) = validate_sample(&state, proposal.pid)?;
    if name != proposal.name || start_time != proposal.start_time { return Err("Process identity changed. Create a new proposal.".into()); }
    let previous_priority = verify_owner_and_priority(proposal.pid)?;

    let status;
    let message;
    if proposal.action == "lower_priority" {
        let script = format!("$p=Get-Process -Id {}; $p.PriorityClass='BelowNormal'; 'ok'", proposal.pid);
        powershell(&script)?;
        status = "applied";
        message = "Process priority lowered to BelowNormal. You can restore the previous priority from history.";
    } else {
        let script = format!(r#"
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Diagnostics;
public static class VisystClose {{
  public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr param);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
}}
'@
$count=0
$cb=[VisystClose+EnumWindowsProc]{{ param($h,$l) $owner=0; [void][VisystClose]::GetWindowThreadProcessId($h,[ref]$owner); if($owner -eq {pid} -and [VisystClose]::IsWindowVisible($h)){{if([VisystClose]::PostMessage($h,0x0010,[IntPtr]::Zero,[IntPtr]::Zero)){{$script:count++}}}}; return $true }}
[void][VisystClose]::EnumWindows($cb,[IntPtr]::Zero)
if($count -eq 0){{throw 'No visible application window accepted a close request.'}}
$count
"#, pid = proposal.pid);
        powershell(&script)?;
        status = "close_requested";
        message = "A normal Windows close request was sent. Visyst did not force-terminate the process.";
    }

    let action_id = proposal.id.clone();
    let before_cpu = proposal.before_cpu;
    let before_ram = proposal.before_ram;
    let db = database_path(&app)?;
    let conn = open_database(&db)?;
    conn.execute(
        "INSERT INTO actions(action_id,pid,process_name,action,status,previous_priority,start_time,created_at,before_cpu,before_ram,restorable) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11)",
        params![action_id, proposal.pid, proposal.name, proposal.action, status,
            if proposal.action=="lower_priority" {Some(previous_priority)} else {None},
            i64::try_from(proposal.start_time).unwrap_or(i64::MAX),
            i64::try_from(now_seconds()).unwrap_or(i64::MAX),
            before_cpu, before_ram, if proposal.action=="lower_priority" {1} else {0}]
    ).map_err(|e| e.to_string())?;

    if proposal.action == "lower_priority" {
        let app_copy = app.clone();
        let state_ptr = app.clone();
        let id = action_id.clone();
        tauri::async_runtime::spawn(async move {
            tokio::time::sleep(Duration::from_secs(15)).await;
            let current = collect_snapshot(&state_ptr, state_ptr.state::<AppState>().inner()).await.ok();
            let cpu = current.as_ref().and_then(|v| v["cpu"]["total_usage_pct"].as_f64());
            let ram = current.as_ref().and_then(|v| v["ram"]["used_pct"].as_f64());
            if let Ok(db) = database_path(&app_copy) {
                if let Ok(conn) = open_database(&db) {
                    let _ = conn.execute(
                        "UPDATE actions SET after_cpu=?1,after_ram=?2,verification_status='captured' WHERE action_id=?3",
                        params![cpu,ram,id]
                    );
                }
            }
        });
    }
    Ok(json!({"status":status,"message":message,"action_id":action_id,"restorable":proposal.action=="lower_priority"}))
}

#[tauri::command]
fn cancel_proposal(state: State<'_, AppState>, proposal_id: String) -> Result<Value, String> {
    let removed = state.proposals.lock().map_err(|_| "Proposal lock poisoned")?.remove(&proposal_id).is_some();
    if !removed { return Err("Proposal is no longer available.".into()); }
    Ok(json!({"status":"cancelled"}))
}

fn database_path(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(app_data_dir(app)?.join("action_history.sqlite3"))
}

fn open_database(path: &PathBuf) -> Result<Connection, String> {
    let conn = Connection::open(path).map_err(|e| e.to_string())?;
    conn.execute_batch(
        "CREATE TABLE IF NOT EXISTS actions(
          action_id TEXT PRIMARY KEY, pid INTEGER NOT NULL, process_name TEXT NOT NULL,
          action TEXT NOT NULL, status TEXT NOT NULL, previous_priority TEXT,
          start_time INTEGER NOT NULL, created_at INTEGER NOT NULL,
          before_cpu REAL, before_ram REAL, after_cpu REAL, after_ram REAL,
          verification_status TEXT, restorable INTEGER NOT NULL DEFAULT 0
        );"
    ).map_err(|e| e.to_string())?;
    Ok(conn)
}

#[tauri::command]
fn get_history(app: AppHandle) -> Result<Value, String> {
    let path = database_path(&app)?;
    let conn = open_database(&path)?;
    let mut stmt = conn.prepare("SELECT action_id,pid,process_name,action,status,created_at,before_cpu,before_ram,after_cpu,after_ram,verification_status,restorable FROM actions ORDER BY created_at DESC LIMIT 8").map_err(|e| e.to_string())?;
    let rows = stmt.query_map([], |row| {
        Ok(json!({
            "action_id":row.get::<_,String>(0)?,
            "pid":row.get::<_,u32>(1)?,
            "process_name":row.get::<_,String>(2)?,
            "action":row.get::<_,String>(3)?,
            "status":row.get::<_,String>(4)?,
            "created_at":row.get::<_,i64>(5)?.max(0) as u64,
            "before_cpu":row.get::<_,Option<f64>>(6)?,
            "before_ram":row.get::<_,Option<f64>>(7)?,
            "after_cpu":row.get::<_,Option<f64>>(8)?,
            "after_ram":row.get::<_,Option<f64>>(9)?,
            "verification_status":row.get::<_,Option<String>>(10)?,
            "restorable":row.get::<_,i64>(11)? == 1
        }))
    }).map_err(|e| e.to_string())?;
    let mut history=Vec::new();
    for row in rows { history.push(row.map_err(|e| e.to_string())?); }
    Ok(json!({"history":history}))
}

#[tauri::command]
fn restore_action(app: AppHandle, action_id: String) -> Result<Value, String> {
    let path = database_path(&app)?;
    let conn = open_database(&path)?;
    let row: (u32,String,i64,Option<String>,i64) = conn.query_row(
        "SELECT pid,process_name,start_time,previous_priority,restorable FROM actions WHERE action_id=?1",
        params![action_id], |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?))
    ).map_err(|e| e.to_string())?;
    if row.4 != 1 { return Err("This action cannot be restored.".into()); }
    let stored_start_time = u64::try_from(row.2).map_err(|_| "Stored process start time is invalid.")?;
    let (name,start) = current_process_identity(row.0)?;
    if !name.eq_ignore_ascii_case(&row.1) || start != stored_start_time { return Err("The process is no longer the same instance; restore was refused.".into()); }
    let _ = verify_owner_and_priority(row.0)?;
    let previous = row.3.ok_or("Previous priority was not recorded.")?;
    let allowed = ["Idle","BelowNormal","Normal","AboveNormal","High","RealTime"];
    if !allowed.iter().any(|v| v.eq_ignore_ascii_case(&previous)) { return Err("Stored priority is not valid.".into()); }
    let script = format!("$p=Get-Process -Id {}; $p.PriorityClass='{}'; 'ok'", row.0, previous);
    powershell(&script)?;
    conn.execute("UPDATE actions SET status='restored',restorable=0 WHERE action_id=?1", params![action_id]).map_err(|e| e.to_string())?;
    Ok(json!({"status":"restored","message":"Previous process priority restored."}))
}

#[tauri::command]
fn minimize_window(app: AppHandle) -> Result<(), String> {
    app.get_webview_window("main").ok_or("Main window missing")?.minimize().map_err(|e| e.to_string())
}

#[tauri::command]
fn close_window(app: AppHandle) -> Result<(), String> {
    app.get_webview_window("main").ok_or("Main window missing")?.close().map_err(|e| e.to_string())
}

#[tauri::command]
fn resize_window(app: AppHandle, height: f64) -> Result<(), String> {
    let window = app.get_webview_window("main").ok_or("Main window missing")?;
    window.set_size(tauri::LogicalSize::new(880.0, height.clamp(120.0, 900.0))).map_err(|e| e.to_string())
}

#[tauri::command]
fn open_groq_keys() -> Result<(), String> {
    #[cfg(windows)]
    { Command::new("cmd").args(["/C","start","","https://console.groq.com/keys"]).spawn().map_err(|e| e.to_string())?; }
    Ok(())
}

fn main() {
    tauri::Builder::default()
        .manage(AppState::new())
        .invoke_handler(tauri::generate_handler![
            get_snapshot, get_ai_status, save_settings, ask_visyst,
            optimization_status, create_proposal, approve_proposal, cancel_proposal,
            get_history, restore_action, minimize_window, close_window,
            resize_window, open_groq_keys
        ])
        .run(tauri::generate_context!())
        .expect("error while running Visyst Lite");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sensor_number_parser_reads_units_without_fabricating_missing_data() {
        assert_eq!(parse_number("54.2 °C"), Some(54.2));
        assert_eq!(parse_number("1,024 MB"), Some(1_024.0));
        assert_eq!(parse_number("No Data"), None);
    }

    #[test]
    fn protected_processes_are_case_insensitive() {
        assert!(is_protected("MemCompression"));
        assert!(is_protected("LSASS.EXE"));
        assert!(!is_protected("editor.exe"));
    }

    #[test]
    fn gpu_counter_normalizer_uses_highest_engine_and_reports_shared_memory_as_used_mb() {
        let rows = json!([
            {"Kind":"engine","Path":"GPU Engine(pid_1_luid_0x1_0x2_eng_3D)","Value":20.0},
            {"Kind":"engine","Path":"GPU Engine(pid_2_luid_0x1_0x2_eng_VideoDecode)","Value":82.0},
            {"Kind":"shared","Path":"GPU Adapter Memory(luid_0x1_0x2)","Value":1024.0 * 1024.0 * 1024.0}
        ]);
        let value = normalize_gpu_counters(rows);
        assert_eq!(value["gpu_utilization_pct"], 82.0);
        assert_eq!(value["gpu_memory_used_mb"], 1024.0);
        assert_eq!(value["gpu_memory_type"], "shared");
        assert!(value["gpu_memory_utilization_pct"].is_null());
    }
}
