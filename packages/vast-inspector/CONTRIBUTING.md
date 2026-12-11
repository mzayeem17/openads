# Contributing

Thanks for helping. A few rules keep this project safe to use.

## Setup

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy src
```

## Rules

1. **No real data.** Never commit real tags, client, advertiser, publisher or partner names, IDs, domains, ad responses or screenshots. Use synthetic XML with fictional names ("Acme Ads", "Northwind Video", "Contoso Streaming") and `*.example` hosts.
2. **No secrets.** Credentials only via environment variables or `.env`, which is git-ignored.
3. **Read-only.** The inspector only GETs tags and, when asked, pixels. Never add anything that changes an ad server.
4. **Live tests are opt-in.** Mark them `@pytest.mark.live`; CI never has network credentials.
5. **Findings lead with a verdict.** Give every new rule a stable `code`, a `fix`, the VAST error code a player would report where there is one, and `assumption=True` if it rests on a judgement-call threshold. Add a test for it.
6. Use conventional commits (`feat:`, `fix:`, `test:`, `docs:`) and one branch per feature.
