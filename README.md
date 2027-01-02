# Visyst Lite

**A native Windows system monitor built with Tauri 2 + Rust.** This branch is a clean rebuild of Visyst: the shipped app has no Electron runtime, no bundled Python interpreter and no local FastAPI/WebSocket server.

## What is included

- Floating, always-on-top Windows HUD with Cooling and Insights panels.
- CPU, RAM, disk, network throughput and sampled process telemetry.
- Windows GPU Engine and Adapter Memory counter fallback. On integrated graphics, memory is identified as shared system RAM rather than dedicated VRAM.
- Optional LibreHardwareMonitor JSON support for CPU/GPU temperature and fan RPM. Missing sensors remain unavailable; readings are never guessed.
- Sustained CPU/RAM pressure warnings.
- On-demand Groq assistant using the latest local telemetry snapshot. AI is read-only and cannot execute process actions.
- Approval-first Windows process actions: normal WM_CLOSE request or lowering Normal/AboveNormal process priority to BelowNormal. Every proposal expires, and PID/name/start-time/owner checks run again before applying.
- SQLite action history in the current Windows user's local app-data directory, with a 15-second follow-up snapshot for applied priority changes.
- Compact NSIS installer using the system WebView2 runtime where available.

## Windows prerequisites

- Windows 10 version 1803 or later / Windows 11.
- Microsoft Edge WebView2 Runtime. It is included with supported Windows versions. The small Tauri installer uses the downloaded WebView2 bootstrapper if it is missing; installation therefore needs internet access in that case.
- For development: Rust stable, Microsoft Visual Studio C++ Build Tools (Desktop development with C++), and Node.js 22+ for the Tauri CLI command.

## Build and test

From the repository root:

~~~powershell
cargo test --manifest-path src-tauri/Cargo.toml
npx --yes @tauri-apps/cli@2 dev
npx --yes @tauri-apps/cli@2 build --bundles nsis
~~~

The Windows installer is created under:

~~~text
src-tauri/target/release/bundle/nsis/
~~~

GitHub Actions runs Rust tests and builds an NSIS installer for the \`visyst-lite\` branch. It reports the compressed installer size in the workflow summary. The under-10-MB goal is a measured target, not a promise; release size depends on the final Rust dependency graph and toolchain.

## Configure Groq

1. Open **Insights → Ask Visyst → Local setup**.
2. Create a key at [Groq Console](https://console.groq.com/keys).
3. Paste the key into the password field and choose **Save settings**.
4. Keep the LibreHardwareMonitor JSON URL as \`http://localhost:8085/data.json\` if that is the address shown by its Remote Web Server.

Settings are written to the current user's Tauri application configuration folder, not the installation directory or browser storage. The API key is never committed. Groq is called only when the user submits a question.

## Hardware sensor setup

For temperature and fan RPM, start LibreHardwareMonitor (administrator mode may expose more sensors), enable **Options → Remote Web Server**, and confirm its JSON endpoint opens locally. GPU utilization and GPU memory use can fall back to Windows Performance Counters; CPU/GPU temperatures still require a real sensor exposed by the hardware provider.

Intel Iris Xe uses shared system memory. Visyst reports that as shared memory, not dedicated VRAM. If Windows does not expose a trustworthy total capacity, the dashboard shows used MB/GB instead of a fabricated percentage.

## Process-action safety

- A process must appear in the current sample before a proposal can be created.
- Protected Windows processes and Visyst itself are rejected.
- The current Windows user must own the target process.
- Process name and start time are revalidated immediately before approval to reduce PID-reuse risk.
- Close requests post WM_CLOSE to visible windows; Visyst never calls TerminateProcess or force-kills an app.
- Priority lowering supports only Normal or AboveNormal → BelowNormal and stores the previous priority for restoration.
- The AI assistant has no process-action tools. Only the explicit UI approval flow can request a change.

## Project layout

- \`src-tauri/\`: Rust telemetry, Groq integration, approval-gated actions, SQLite history and Tauri configuration.
- \`src/renderer/\`: the existing HTML/CSS dashboard with a lightweight Tauri command bridge.
- \`.github/workflows/visyst-lite.yml\`: Windows Rust tests and NSIS packaging.

The previous Electron/Python implementation remains on the repository's \`main\` branch. This \`visyst-lite\` branch is the independent replacement for testing; it does not modify or merge into \`main\`.
