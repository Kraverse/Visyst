# Visyst

**A compact Windows desktop system monitor with evidence-based performance insights and an approval-first AI assistant.**

Visyst keeps essential system telemetry in a small, floating, always-on-top HUD. It combines live readings, deterministic performance warnings, and on-demand explanations from Groq—while keeping AI advice separate from actions that can affect running processes.

> **Project focus:** Windows desktop engineering · System telemetry · Applied AI · Safety-conscious automation

## What it does

- Monitors available CPU, RAM, disk, network, process, and GPU readings.
- Shows missing hardware readings as **unavailable** instead of inventing zero values.
- Detects sustained CPU and RAM pressure with a deterministic rules engine.
- Answers user questions using a live telemetry snapshot through an on-demand, read-only Groq assistant.
- In the main implementation, supports two narrowly scoped process actions only after an explicit user approval.
- Records applied actions locally and re-checks telemetry after 15 seconds. Before/after differences are observations, not proof that an action caused the change.

## Two implementations

| | Main branch | `visyst-lite` branch |
|---|---|---|
| Desktop framework | Electron | Tauri 2 |
| Backend | Python telemetry agent + FastAPI/WebSocket bridge | Rust, in-process |
| AI assistant | Read-only Groq assistant | Read-only Groq assistant |
| Process actions | Two approval-gated actions | No AI process-action tools |
| Python runtime | Required | Not bundled |
| Local telemetry server | Loopback-only | None |

The Lite implementation is a separate, smaller-footprint architecture. Its installer target is under 10 MB, but that is a target—not a guaranteed size.

## How it works

```mermaid
flowchart TD
    A[Windows and hardware collectors] --> B[Telemetry snapshot]
    B --> C[Deterministic rules engine]
    C --> D[Floating HUD]
    B --> E[On-demand Groq assistant]
    E --> F[Read-only explanation]
    F --> D
    B --> G[Process-action proposal]
    G --> H{User approval}
    H -->|Approved and revalidated| I[Apply permitted action]
    H -->|Rejected or cancelled| J[No action]
    I --> K[SQLite action history]
    I --> L[Telemetry re-check after 15 seconds]
```

## Safety by design

- The AI assistant is read-only; it cannot execute or approve process actions.
- Every supported process action requires explicit user approval and revalidation.
- The main implementation never force-kills a process.
- Protected Windows processes, Visyst itself, and processes owned by other users are rejected.
- The main local API binds only to `127.0.0.1`.
- Unsupported sensor readings remain unavailable rather than being estimated.

## Tech stack

**Main:** Electron, Node.js, HTML/CSS/JavaScript, Python, psutil, FastAPI, Uvicorn, WebSocket, Groq API, SQLite, pytest, PyInstaller, NSIS.

**Lite:** Tauri 2, Rust, HTML/CSS/JavaScript, Groq API, Cargo, NSIS.

## Run locally — main branch

Requirements: Node.js 22.12+ and Python 3.9+.

```bash
npm install
```

Create and activate a virtual environment in `agent/runtime`, then install dependencies and run tests:

```powershell
cd agent/runtime
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest
```

Start the desktop application from the repository root:

```bash
npm start
```

For the optional Groq assistant, copy `.env.example` to `.env` and add your API key. Never commit secrets.

## Run tests — Lite branch

```bash
cargo test --manifest-path src-tauri/Cargo.toml
```

## Windows installer

The main branch builds a Windows installer through GitHub Actions. Open the successful workflow run on `main` and download the `Visyst-Windows-Installer` artifact. The installer is currently unsigned, so Windows SmartScreen may show an unknown-publisher warning.

## Current status

**Implemented:** floating desktop HUD, telemetry collection, deterministic CPU/RAM pressure warnings, on-demand read-only Groq assistant, approval-gated process actions in the main implementation, local action history, and CI-based Windows packaging.

**Still open:** clean-machine installation testing, installer code signing, and selecting an open-source license.

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md), which documents the branch-specific workflows, setup, tests, and safety expectations. The repository is currently unlicensed; review the license note before contributing.

## Repository

[Source code](https://github.com/Kraverse/Visyst) · [Issues](https://github.com/Kraverse/Visyst/issues) · [GitHub Actions](https://github.com/Kraverse/Visyst/actions)

---
