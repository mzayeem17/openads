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

1. **No real data.** Never commit real ads.txt files, sellers.json files, or the names, seller IDs, domains or usage exports of real clients, publishers or partners. Use synthetic files with fictional names ("Acme Media", "Northwind Sports", "Contoso Streaming") on `*.example` hosts.
2. **No secrets.** Credentials and webhook URLs come only from environment variables or `.env`, which is git-ignored.
3. **Read-only.** The tool only GETs public files and, if you ask it to, posts alerts to your webhook. Never add anything that uploads or publishes a file.
4. **Live tests are opt-in.** Mark them `@pytest.mark.live`. CI never touches the network.
5. **Findings lead with a verdict.** Give every new rule a stable `code`, a line number where there is one, and a `fix`. Set `assumption=True` if the rule is a judgement call rather than the spec, and add a test.
6. Use conventional commits (`feat:`, `fix:`, `test:`, `docs:`) and one branch per feature.
