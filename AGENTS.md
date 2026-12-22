# Project development rules

<!-- spannercg-repo:start -->
## Codegraph-First (SpannerCG: `Ranktotop/modelarkapi`)
- **Repo ID & Branch:** `Ranktotop/modelarkapi` (default branch `main`, synced read-only in the central SpannerCG Hub on Valhalla).
- **When to use first:** For architecture questions, symbol/function/class lookup, call chains, dependencies, pre-refactoring blast-radius analysis, affected tests, and cross-repository analysis, call `spannercg_explore` with `repo="Ranktotop/modelarkapi"` **first** (and `spannercg_list_repos` if needed) **before** running broad `grep`/file searches or reading many files. Open only the relevant local files/lines afterward.
- **When to work locally directly:** When the exact file path for a small, isolated single-file edit is already known.
- **Feature branches & local changes:** SpannerCG reflects the last synced state of `main`. When working on feature branches, in git worktrees, or with uncommitted changes, also inspect affected or newly created files locally via `git diff` / file reads.
<!-- spannercg-repo:end -->

## Documentation (`docs/`)

- **`docs/` is the current-state documentation** for contracts, workflows, API reference, configuration, and design tokens (entry points: [`docs/SPEC.md`](docs/SPEC.md) and [`docs/dokumentation.md`](docs/dokumentation.md)). It describes only what exists in the code now — no history, changelog, or roadmap.
- **Keep docs in sync:** Read the relevant `docs/` sections before changing contracts, APIs, workflows, or configuration, and update affected docs in the same change (replacing or removing outdated descriptions).
- **Boundary with SpannerCG:** Live code structure, call chains, dependencies, blast-radius analysis, and affected tests come from **SpannerCG** (`spannercg_explore`) — do not manually duplicate code-graph details in `docs/`.

## Local development servers

- Start development servers locally through the checked-in VS Code launch
  configurations in `.vscode/launch.json`.
- Use the compound configuration **Local Full Stack** when the complete
  application is needed. Use the individual launch configurations only when a
  single component is sufficient.
- Do not use `docker compose up`, `docker compose run`, `docker run`, or a
  directly invoked `uvicorn`/Vite process to start a development server.
- Docker is reserved for image/build validation and later deployment. Only
  start a Docker container when the user explicitly requests a Docker or
  deployment test.
- Local development ports are fixed by the launch file: proxy `8081`, studio
  backend `3000`, and Vite frontend `5173`. The proxy intentionally avoids port
  `8080`, which is used by another local project.
- Development launch configurations load repository secrets from `.env`.
  Never copy secret values into `.vscode/launch.json` or commit them.

## Live API safety

- A local server start does not authorize a paid Seedance generation.
- Prefer health checks and the read-only
  `/v1/real-human/configuration` endpoint before any asset or generation test.
- Run a paid or biometric live test only when the user explicitly requests it.

## Proactive model freshness check

- Before starting a new revision or feature round, check `last_checked_at` in
  `tasks/model_catalog_check.yaml`.
- If the last check was **more than 7 days ago** (or when adding/touching a
  provider), run a free, read-only model catalog check across the configured
  providers (video, image, and prompt-optimizer LLMs) via official primary
  documentation and/or free `GET /models` endpoints.
- Always default lightweight helper tasks (such as UI prompt optimization) to
  the **newest lightweight tier** of each provider's current generation (e.g.,
  OpenAI's latest **Luna** tier, Google's latest **Hydrogen** / lightweight
  Gemini tier, Anthropic's latest **Haiku** tier).
- Proactively propose concrete model upgrades to the user whenever newer
  generations or versions are found, and update `tasks/model_catalog_check.yaml`
  in the same commit so subsequent sessions know when the catalog was last
  verified.

## Pre-redeploy pricing freshness check

- Before every build/redeploy, check `last_price_checked_at` in
  `tasks/model_catalog_check.yaml`.
- If `last_price_checked_at` is **not today's date (`YYYY-MM-DD`)** (i.e. prices
  have not yet been verified on the same day), run a free, read-only live
  pricing check across all configured providers via
  `LivePricingStore.refresh_all()` (official provider Markdown pricing docs,
  Alibaba live model pricing API where configured, and ECB USD/EUR FX rate).
- If any provider baseline rates or formulas changed, update
  `model_prices.yaml` (keeping LiteLLM's `prices:` section valid and updating
  `estimates:`), verify `pytest tests/test_pricing.py` and `npm test`, and
  update `last_price_checked_at` to today's date in the same commit before
  building and redeploying.
