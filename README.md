# Visyst — Windows System Monitor

**Visyst** is a compact Windows desktop system monitor built around a floating, always-on-top dashboard and local telemetry collection. It combines live system readings, deterministic performance warnings, and an on-demand AI assistant with an explicit approval model for supported process actions.

The project has two implementations maintained on separate branches:

- **Main** (`main): Electron desktop application with a separate Python telemetry agent and a loopback-only FastAPI/WebSocket bridge.
- **Visyst Lite** (`visyst-lite`): a lighter Tauri 2 and Rust implementation that runs in-process without a bundled Python interpreter or a separate local telemetry server.

---

## Highlights

- Floating, always-on-top Windows HUD with **Cooling** and **Insights** panels.
- CPU, RAM, disk, network throughput, and sampled process telemetry.
- GPU utilization and memory readings through NVIDIA NVML or Windows GPU Engine / Adapter Memory counters as a fallback.
- Intel integrated GPU memory is identified as **shared system RAM**, not dedicated VRAM.
- Missing sensor readings are shown as **unavailable** — never as zero or guessed values.
- Sustained CPU and RAM pressure warnings from a deterministic, evidence-based rules engine.
- On-demand Groq assistant that reads a live telemetry snapshot and remains strictly read-only.
- In the main implementation, two narrowly scoped Windows process actions are available only through a separate proposal and explicit user approval.
- Local SQLite action history and a telemetry re-check 15 seconds after an applied action.
- Visyst Lite replaces Electron and Python with Tauri 2 and Rust, and removes process-action tools from its AI assistant.

---

## Architecture

The main implementation separates telemetry collection, deterministic analysis, dashboard presentation, AI explanations, and user-approved process actions.

### Workflow

1. **Collectors** gather available system and hardware telemetry.
2. A **telemetry snapshot** provides the current readings to the application.
3. The **rules engine** evaluates the snapshot for sustained CPU/RAM pressure using deterministic rules.
4. The **dashboard UI** presents metrics, sensor availability, and performance warnings.
5. When asked, the **Groq assistant** reads the live snapshot and returns an explanation. It cannot execute or approve actions.
6. Separately, the **process-action system** prepares a proposal. The action can be applied only after explicit user approval and revalidation.
7. Applied actions are recorded in **SQLite**, followed by a telemetry re-check after 15 seconds. The difference is observational and does not prove causation.

### Mermaid flowchart

```mermaid
flowchart TD
    A[System and hardware collectors] --> B[Telemetry snapshot]
    B --> C[Deterministic rules engine]
    C --> D[Floating dashboard UI]

    B --> E[On-demand Groq assistant]
    E --> F[Read-only explanation]
    F --> D

    B --> G[Approval-gated process-action system]
    G --> H[Action proposal]
    H --> I{Explicit user approval}
    I -->|Approved and revalidated| J[Apply permitted action]
    I -->|Rejected or cancelled| K[No action applied]

    J --> L[SQLite action history]
    J --> M[Telemetry re-check after 15 seconds]
    M --> N[Before/after observation]
    N --> L
```

The process-action workflow described above applies to the **main** implementation. Visyst Lite does not expose process-action tools to its AI assistant.

---

## Main vs. Visyst Lite

The two implementations are maintained on separate branches.

| Area | Main (`main`) | Visyst Lite (`visyst-lite`) |
|---|---|---|
| Desktop framework | Electron | Tauri 2 |
| Application backend | Node.js desktop shell + separate Python telemetry agent | Rust, running in-process |
| Dashboard | HTML, CSS, vanilla JavaScript | HTML, CSS, vanilla JavaScript |
| System monitoring | Python 3.9+ and psutil | Rust |
| Local telemetry bridge | FastAPI, Uvicorn, WebSocket | No separate local server |
| Binding | Local service binds only to `127.0.0.1` | In-process; no local FastAPI/WebSocket server |
| Browser runtime | Electron | System WebView2 runtime |
| Python runtime | Python telemetry runtime | No bundled Python interpreter |
| AI assistant | On-demand, read-only Groq assistant | On-demand, read-only Groq assistant; no process-action tools |
| Process actions | Two approval-gated Windows actions | No process-action tools in the AI assistant |
| Local action history | SQLite | No process-action tools in the AI assistant |
| Windows packaging | PyInstaller + NSIS | NSIS through Tauri |
| Installer size | Not specified | Targets under 10 MB; this is a goal, not a guarantee |
| CI | GitHub Actions builds the Windows installer on pushes to `main` | GitHub Actions runs `cargo test` and builds the NSIS installer |

Visyst Lite keeps the compact HUD and the project's safety-oriented approach while using a different implementation architecture. Its AI assistant has no process-action tools, making that boundary stricter than the main implementation.

---

## Tech Stack

### Main implementation — `main`

| Group | Technology | Responsibility |
|---|---|---|
| Desktop shell | Electron | Windows desktop application and floating dashboard window |
| Runtime | Node.js 22.12+ | Desktop application runtime |
| Frontend | HTML, CSS, vanilla JavaScript | Dashboard UI |
| Telemetry | Python 3.9+, psutil | System and process monitoring |
| Optional hardware sensors | NVIDIA NVML, LibreHardwareMonitor | Additional GPU and hardware sensor readings |
| Local service | FastAPI, Uvicorn | Local telemetry API |
| Live transport | WebSocket | Telemetry updates |
| Performance intelligence | Deterministic rules engine | Evidence-based CPU/RAM pressure warnings |
| AI | Groq Chat Completions API | User-requested telemetry explanations |
| Persistence | SQLite | Local action history |
| Packaging | PyInstaller, NSIS | Windows installer |
| Testing | pytest | Automated tests |
| CI | GitHub Actions | Windows installer build on push to `main` |

The main version's FastAPI/Uvicorn service binds only to `127.0.0.1`.

### Visyst Lite — `visyst-lite`

| Group | Technology | Responsibility |
|---|---|---|
| Desktop framework | Tauri 2 | Windows desktop shell |
| Backend | Rust | In-process application and telemetry logic |
| Frontend | HTML, CSS, vanilla JavaScript | Dashboard UI |
| Browser runtime | System WebView2 runtime | Dashboard rendering |
| AI | Groq Chat Completions API | On-demand, read-only assistant |
| Packaging | NSIS through Tauri | Windows installer |
| Testing | Cargo test | Rust tests |
| CI | GitHub Actions | Rust tests and Windows NSIS installer build |

Lite does not bundle a Python interpreter and does not run a separate FastAPI or WebSocket server.

---

## Features

### System telemetry

Visyst displays available readings for:

- CPU utilization
- RAM utilization
- Disk usage
- Network download and upload throughput
- Sampled process activity
- GPU utilization and memory usage

GPU utilization and memory can be collected through NVIDIA NVML or Windows GPU Engine / Adapter Memory counters as a fallback.

On Intel integrated graphics, GPU memory is correctly labeled as shared system RAM rather than dedicated VRAM.

### Hardware sensor availability

NVIDIA NVML and LibreHardwareMonitor are optional sensor sources. Hardware and driver support determines which readings are available.

Visyst does not fabricate sensor values. If a reading cannot be collected, it is shown as unavailable rather than being represented as zero or estimated.

### Performance intelligence

The performance rules engine detects sustained CPU and RAM pressure from telemetry. It is deterministic and evidence-based; it does not generate ML guesses.

### On-demand Groq assistant

The Groq Chat Completions API is called only when the user asks a question. The assistant reads a live telemetry snapshot and provides an explanation.

The assistant is strictly read-only. It cannot execute a process action or approve an action proposal.

### Network latency

The reported network latency is **TCP connection setup time**, not ICMP ping.

---

## Safety and Approval Model

The main implementation allows only two Windows process actions. Both are separated from the AI assistant and require explicit user approval.

| Control | Behaviour |
|---|---|
| AI permissions | The Groq assistant is read-only. It cannot execute or approve any action. |
| Allowed action 1 — Ask app to close | Sends `WM_CLOSE` to visible windows of a user-owned process. It never force-kills a process and never calls `TerminateProcess`. |
| Allowed action 2 — Lower process priority | Changes priority from Normal or Above Normal to Below Normal only. The previous value is stored for restoration. |
| Approval | Every action must be proposed and explicitly approved by the user before it is applied. |
| Proposal expiry | Each proposal expires after 2 minutes. |
| Revalidation | PID, process name, owner, and process start time are revalidated before application. |
| Rejected targets | Protected Windows processes, Visyst itself, LibreHardwareMonitor, and processes owned by other users are always rejected as targets. |
| Action history | Every applied action is logged to local SQLite history. |
| Follow-up check | Telemetry is checked again 15 seconds after an applied action. |
| Before/after interpretation | Differences are shown as observations, not proof of causation; other workload changes can affect the readings. |

### Visyst Lite boundary

Visyst Lite's AI assistant has **no process-action tools at all**. It cannot propose, execute, or approve process actions through the assistant.

---

## Installation and Build

### Main — prebuilt Windows installer

The main branch builds the Windows installer automatically through GitHub Actions on pushes to `main`.

1. Open the repository's GitHub Actions workflow runs.
2. Open a successful workflow run for the `main` branch.
3. Download the artifact named `Visyst-Windows-Installer`.
4. Extract the artifact.
5. Run `Visyst-Setup-0.1.1.exe`.

The installer is currently unsigned, so Windows SmartScreen may warn about an unknown publisher.

### Main — build from source

**Requirements**

- Node.js 22.12+
- Python 3.9+

Install Node.js dependencies:

```bash
npm install
```

Create a Python virtual environment in `agent/runtime`, install its requirements, and run the tests:

```powershell
cd agent/runtime
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest
```

Return to the repository root and launch the desktop application:

```powershell
cd ../..
npm start
```

**Groq configuration**

Copy `.env.example` to `.env` and add a Groq API key. Never commit `.env` to the repository.

### Visyst Lite — build from source

The Lite implementation is on the `visyst-lite` branch.

Run Rust tests:

```bash
cargo test --manifest-path src-tauri/Cargo.toml
```

Start the application in development mode:

```bash
npx @tauri-apps/cli@2 dev
```

Build the Windows NSIS installer:

```bash
npx @tauri-apps/cli@2 build --bundles nsis
```

The installer output is generated under:

```text
src-tauri/target/release/bundle/nsis/
```

The Lite installer uses the system WebView2 runtime rather than bundling a browser runtime. Its target installer size is under 10 MB; this is a goal, not a guarantee.

---

## Local Endpoints

The following endpoints apply to the **main implementation only**. The local service binds exclusively to `127.0.0.1`.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Local service health |
| `GET` | `/api/telemetry` | Telemetry snapshot |
| `WS` | `/ws/telemetry` | Live telemetry stream |
| `GET` | `/api/ai/status` | AI assistant status |
| `POST` | `/api/ai/chat` | Submit a question to the Groq assistant |
| `GET` | `/api/optimization/status` | Process optimization status |
| `GET` | `/api/optimization/pending` | Pending process-action proposals |
| `GET` | `/api/optimization/history` | Local process-action history |

Visyst Lite does not expose these local HTTP/WebSocket endpoints because its application logic runs in-process.

---

## Project Status

### Completed / implemented

- [x] **Phase 1:** Desktop shell and floating dashboard
- [x] **Phase 2:** Read-only telemetry collectors
- [x] **Phase 3:** Local telemetry service
- [x] **Phase 4:** Deterministic performance intelligence
- [x] **Phase 5:** On-demand Groq assistant
- [x] **Phase 6:** Approval-gated process actions
- [x] **Phase 7:** Before/after telemetry verification and local action history
- [x] **Phase 8:** Windows NSIS installer with bundled PyInstaller runtime, built automatically by CI

### Still open

- [ ] Complete a clean-machine installation test
- [ ] Code-sign the Windows installer
- [ ] Choose and add an open-source license

---

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request. It explains the separate `main` and `visyst-lite` workflows, build and test commands, and the project's safety expectations.

- Report reproducible problems with the [bug report template](https://github.com/Kraverse/Visyst/issues/new?template=bug_report.md).
- Suggest improvements with the [feature request template](https://github.com/Kraverse/Visyst/issues/new?template=feature_request.md).
- Read the [Code of Conduct](CODE_OF_CONDUCT.md) before participating.

The repository is currently unlicensed. Please read the license-status note in `CONTRIBUTING.md` before preparing a code contribution.

## Screenshots

Place application screenshots in an `assets/` directory. Add them to this README using standard GitHub Markdown, for example:

```markdown
![Visyst dashboard](assets/visyst-dashboard.png)
```

No screenshot files are included by this placeholder.

---

## License

The repository is currently **UNLICENSED**. An open-source license has not yet been selected or added.
