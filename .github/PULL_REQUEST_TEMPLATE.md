## Summary

<!-- Describe what this PR changes and why it is needed. -->

- Closes #

## Verification

Run the local checks that match CI before requesting review:

- [ ] `pytest -q` passes (add or update unit/API tests for new behaviour)
- [ ] `ruff check src tests examples` passes with 0 errors
- [ ] If `web/` changed: `cd web && npm run typecheck && npm run build && npm run build:demo` passes
- [ ] Human-only boundaries remain enforced in `datum.service.Datum` (never bypassed in CLI, HTTP API, or MCP)
- [ ] If `docs/` or `site/` changed: relative links and media paths verified

## Clean-room & Hygiene Checklist

- [ ] No client, employer, or real programme names, files, or private data in code, fixtures, or screenshots
- [ ] Any new dependency uses a permissive license (MIT, BSD, Apache-2.0, ISC, MPL-2.0) and is recorded in `THIRD_PARTY_NOTICES.md`
- [ ] Commits are signed off (`git commit -s`) under the Developer Certificate of Origin
