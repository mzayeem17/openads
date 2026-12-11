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

1. **No real data.** Never commit a real capture, or the bundle, publisher ID, advertising ID or consent string of a real app or person. Captures also hold cookies and login tokens. Tests build their captures in memory from fictional apps ("Acme Puzzle", "Northwind Solitaire") on `*.example` hosts. `*.har` and `*.chlsj` are git-ignored on purpose.
2. **No secrets.** The tool needs no credentials. Settings come only from environment variables or `.env`, which is git-ignored.
3. **Read-only.** The tool reads a local file and GETs public store pages and app-ads.txt files. Never add anything that uploads a capture or replays a request from it.
4. **Mask by default.** Advertising IDs are masked unless the user asks, and consent strings never appear in output. Keep new fields to the same rule.
5. **Live tests are opt-in.** Mark them `@pytest.mark.live`. CI never touches the network.
6. **Findings lead with a verdict.** Give every new rule a stable `code`, the request number, and a `fix` where there is one. Set `assumption=True` if the rule is a judgement call rather than a spec, and add a test.
7. **SDK hosts** go in `src/inapp_ad_debugger/sdks.py` with a public source for the host in the pull request. One company per entry.
8. Use conventional commits (`feat:`, `fix:`, `test:`, `docs:`) and one branch per feature.
