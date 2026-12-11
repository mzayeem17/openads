# Contributing

Thanks for helping. These rules keep the project safe to use.

## Setup

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy src
```

## Rules

1. **No real data.** Never commit real bid requests, ad tags, sellers.json or ads.txt files, or the names, seller IDs or domains of real clients, publishers or partners. Use synthetic data with fictional names ("Acme Media", "Northwind Sports", "Contoso Streaming") on `*.example` hosts.
2. **No secrets.** The tool needs no credentials. Settings come only from environment variables or `.env`, which is git-ignored.
3. **Read-only.** The tool only GETs public files. Never add anything that uploads or publishes a file.
4. **Live tests are opt-in.** Mark them `@pytest.mark.live`. CI never touches the network.
5. **Findings lead with a verdict.** Give every new rule a stable `code`, a node number where there is one, and a `fix`. Set `assumption=True` if the rule is a judgement call rather than the spec, and add a test.
6. Use conventional commits (`feat:`, `fix:`, `test:`, `docs:`) and one branch per feature.
