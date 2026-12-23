# Konex Updates

This context defines how Konex receives and installs its own releases without confusing them with changes imported from Upstream Codex.

## Language

**Upstream Codex**:
The OpenAI Codex project from which Konex imports source changes.
_Avoid_: Codex, upstream

**Upstream Sync**:
Importing source changes from **Upstream Codex** into Konex.
_Avoid_: update, Konex update

**Konex Release**:
An immutable, strictly versioned release published by Konex.
_Avoid_: build, nightly

**Update Source**:
The repository and release channel from which **Konex Self-Update** obtains **Konex Releases**.
_Avoid_: mirror, upstream

**Konex-Managed Installation**:
A Konex executable installed and replaced by Konex's own installation tooling.
_Avoid_: standalone install, auto-install

**Konex Self-Update**:
Replacing a **Konex-Managed Installation** with a newer **Konex Release**.
_Avoid_: upstream update, sync
