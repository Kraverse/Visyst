## Summary

Describe what this pull request changes and why.

## Target implementation

- [ ] Main (`main`, Electron + Python)
- [ ] Visyst Lite (`visyst-lite`, Tauri 2 + Rust)

## Related issue

Closes #

## Changes

- 
- 

## Testing

- [ ] Main: `pytest` (run from `agent/runtime`)
- [ ] Lite: `cargo test --manifest-path src-tauri/Cargo.toml`
- [ ] Manual Windows testing (describe below)
- [ ] Not run (explain why)

Testing notes, Windows version, and hardware where relevant:

## Safety and data handling

- [ ] No API keys, `.env`, personal data, or machine-specific secrets are included.
- [ ] Missing sensors remain unavailable; no values are fabricated.
- [ ] The Groq assistant remains read-only.
- [ ] Main process-action safety boundaries are preserved, if applicable.
- [ ] No process-action tools have been added to the Lite assistant.

## UI / documentation

- [ ] Documentation updated where needed.
- [ ] Screenshots attached for visible UI changes, when practical.

## Contributor checklist

- [ ] This PR targets the correct base branch.
- [ ] The change is focused and ready for review.
