The changelog can be found on the [Konex releases page](https://github.com/gujunxiang/codex/releases).

## Unreleased

- Point Konex self-update, installers, and doctor at Konex releases, with
  verified latest-only updates and explicit installer rollback. Legacy
  `packages/standalone` and `packages/app-server-daemon` installs are left
  untouched, and Konex daemon state/control sockets are isolated under
  `<Konex home>/konex/`; rerun the Konex installer and use `konex` to enter the
  new channel.
- Fix missing command lifecycle events when unified exec cannot create a process, preserving approval rejection and sandbox retry behavior. Thanks @Marvinthebored ([#44557](https://github.com/openai/codex/issues/44557)).
