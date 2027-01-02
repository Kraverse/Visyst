# Contributing to Visyst

Thanks for your interest in contributing. Visyst has two implementations on separate branches, so the first step is to choose the correct target.

## Before you start

- For the **Electron + Python** application, work from `main`.
- For **Visyst Lite (Tauri 2 + Rust)**, work from `visyst-lite`.
- Keep pull requests focused. A change to one implementation should not silently change the other.
- For a larger change, open an issue first so the scope and intended branch can be discussed.
- Do not include API keys, `.env` files, personal data, machine-specific secrets, or private logs in commits or issue attachments.
- Submit only code, documentation, and assets that you created or are authorized to contribute.

## License status

The repository is currently **UNLICENSED**; no open-source license has been selected. A public GitHub repository should not be treated as permission to reuse, modify, or distribute its contents. Bug reports, questions, and issue discussion are welcome. Before preparing a substantial code contribution, open an issue to discuss it with the maintainer. Pull requests containing third-party contributions may be held until a license decision is made.

## Find or propose a task

1. Browse [open issues](https://github.com/Kraverse/Visyst/issues).
2. Issues labelled `good first issue` are intended to be approachable starting points.
3. Issues labelled `help wanted` are areas where additional help is useful.
4. If you have found a bug or have an idea that is not listed, create an issue using the matching template.
5. For substantial changes, wait for agreement on the approach and target branch before investing significant time.

## Development setup and tests

### Main — Electron + Python (`main`)

Requirements:

- Node.js 22.12+
- Python 3.9+

From the repository root:

```bash
npm install
```

Create the Python environment and install the agent requirements:

```powershell
cd agent/runtime
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest
```

Return to the repository root and launch the application:

```powershell
cd ../..
npm start
```

For the Groq assistant, copy `.env.example` to `.env` and add your own key locally. Never commit `.env` or paste API keys into issues or pull requests.

### Visyst Lite — Tauri 2 + Rust (`visyst-lite`)

Run the Rust test suite from the repository root:

```bash
cargo test --manifest-path src-tauri/Cargo.toml
```

Run the application in development mode:

```bash
npx @tauri-apps/cli@2 dev
```

Build the NSIS installer:

```bash
npx @tauri-apps/cli@2 build --bundles nsis
```

The installer output is written under `src-tauri/target/release/bundle/nsis/`.

## Project-specific engineering and safety expectations

- Missing hardware readings must remain unavailable. Do not replace missing sensor values with zero or estimates.
- On Intel integrated graphics, shared GPU memory must not be described as dedicated VRAM.
- Reported network latency is TCP connection setup time, not ICMP ping.
- Keep performance warnings deterministic and grounded in collected telemetry.
- The Groq assistant is read-only. It must not gain the ability to execute or approve system actions.
- In the main implementation, process actions are limited to the existing approval-gated actions: sending a normal `WM_CLOSE` request to visible windows of a user-owned process, or lowering Normal/Above Normal priority to Below Normal. Do not add force-kill behaviour or calls to `TerminateProcess`.
- Preserve proposal expiry, target revalidation, protected-process rejection, explicit approval, local history, and the follow-up telemetry check when changing the main action workflow.
- Visyst Lite has no process-action tools in its AI assistant. Do not add them as part of a routine Lite change.
- Avoid collecting or transmitting more process or device information than a feature requires.

## Pull request workflow

1. Fork the repository.
2. Create a branch from the correct implementation branch. Suggested names:
   - `docs/short-description`
   - `fix/short-description`
   - `feature/short-description`
3. Make the smallest coherent change.
4. Run the relevant test command above.
5. Update documentation when behaviour, setup, or supported readings change.
6. Open a pull request against the same branch you started from:
   - Main changes → base `main`
   - Lite changes → base `visyst-lite`
7. Describe what changed, why it changed, how it was tested, and any hardware/runtime limitations.

## Pull request checklist

- [ ] The pull request targets the correct branch (`main` or `visyst-lite`).
- [ ] The change has a clear scope and description.
- [ ] I ran the relevant test command, or explained why it could not be run.
- [ ] I updated documentation where needed.
- [ ] I did not commit API keys, `.env`, personal data, or machine-specific secrets.
- [ ] Missing sensor data is not fabricated or silently converted to zero.
- [ ] The change preserves the safety boundaries relevant to the target implementation.
- [ ] UI changes include screenshots when practical.
- [ ] I have identified any hardware or Windows-version limitations.

The maintainer may request changes, ask for additional testing, or close a pull request that does not fit the project's scope or safety model. Thank you for helping improve Visyst.
