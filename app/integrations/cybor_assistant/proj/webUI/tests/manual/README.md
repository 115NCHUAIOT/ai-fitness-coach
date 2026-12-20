# Manual browser checks

The manual Playwright checks under this directory exercise a live web UI and may use deployed URLs by default; set `AMY_URL` or `TUTOR_URL` to the intended environment before running them.

CyborAssistant checks that sign in (including the avatar end-to-end check) read `AMY_PASS` from the environment. The tutor-client check reads `TUTOR_PASS`. Avoid putting passwords directly in shell command arguments or committing them.

Run from the repository root, for example:

```bash
node proj/webUI/tests/manual/avatar-e2e-check.mjs
```

The scripts use Playwright from the WebUI's root `node_modules`. Some write screenshots or audio diagnostics under `/tmp`.
