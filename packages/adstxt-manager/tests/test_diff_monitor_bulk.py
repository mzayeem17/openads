import json
from pathlib import Path

import httpx

from adstxt_manager.bulk import COLUMNS, check_many, read_targets, row, summary, to_csv
from adstxt_manager.check import Context
from adstxt_manager.demo import ACME_PREVIOUS
from adstxt_manager.diff import diff
from adstxt_manager.monitor import Alert, monitor, post_webhook, read_required
from adstxt_manager.parse import parse_ads_txt
from tests.conftest import TEXT

OLD = "a.example, 1, DIRECT, abc\nB.example, 2, RESELLER\nc.example, 3, DIRECT\nCONTACT=x@y.example\n"
NEW = "# reordered, comments added\nc.example, 3, RESELLER\na.example, 1, DIRECT, ABD\nd.example, 4, DIRECT\n"


def test_diff() -> None:
    d = diff(parse_ads_txt(OLD), parse_ads_txt(NEW))
    assert d.changed
    assert [c.domain for c in d.added] == ["d.example"]
    assert [(c.domain, c.before) for c in d.removed] == [("b.example", "RESELLER")]
    assert [(c.before, c.after) for c in d.relationship_changed] == [("DIRECT", "RESELLER")]
    assert [(c.before, c.after) for c in d.cert_changed] == [("abc", "abd")]
    assert d.variables_removed == ["CONTACT=x@y.example"]
    assert d.verdict.startswith("Changed: 1 added, 1 removed")


def test_diff_ignores_order_and_comments() -> None:
    a = parse_ads_txt("a.example, 1, DIRECT\nb.example, 2, RESELLER\n")
    b = parse_ads_txt("# hi\nB.EXAMPLE ,2, reseller\na.example, 1, DIRECT # c\n")
    d = diff(a, b)
    assert not d.changed
    assert d.verdict.startswith("No change")


def test_read_required() -> None:
    req = read_required("# must stay\nSSP.example, 1, direct\nssp.example, 2\n\njunk\n")
    assert [(r.domain, r.account_id, r.relationship) for r in req] == [
        ("ssp.example", "1", "DIRECT"),
        ("ssp.example", "2", None),
    ]


def test_monitor_cycle(tmp_path: Path) -> None:
    state = {"text": "ssp.example, 1, DIRECT\nssp.example, 2, RESELLER\n"}

    def serve(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=state["text"], headers={"content-type": TEXT})

    from tests.conftest import make_client

    ctx = Context.create(
        client=make_client({"https://pub.example/ads.txt": serve, "https://gone.example/ads.txt": None})
    )
    req = read_required("ssp.example, 2, RESELLER\n")
    first = monitor(["pub.example", "gone.example"], tmp_path, required=req, ctx=ctx)
    assert first[0].alerts == [] and first[0].diff is None
    assert Path(first[0].snapshot or "").exists()
    assert first[1].alerts[0].level == "critical" and not first[1].fetched

    again = monitor(["pub.example"], tmp_path, required=req, ctx=ctx)
    assert again[0].diff is not None and not again[0].diff.changed and again[0].alerts == []

    state["text"] = "ssp.example, 1, RESELLER\nnew.example, 9, DIRECT\nCONTACT=a@b.example\n"
    third = monitor(["pub.example"], tmp_path, required=req, ctx=ctx)
    levels = sorted(a.level for a in third[0].alerts)
    assert levels == ["critical", "info", "info", "warning", "warning"]
    assert third[0].missing_required[0].account_id == "2"
    snaps = list((tmp_path / "pub.example").glob("2*.json"))
    assert len(snaps) >= 1
    ctx.close()


def test_monitor_seed(tmp_path: Path) -> None:
    ctx = Context.create(demo=True)
    res = monitor(["demo:acme-news.example"], tmp_path, ctx=ctx, seed={"demo:acme-news.example": ACME_PREVIOUS})
    msgs = " ".join(a.message for a in res[0].alerts)
    assert "ssp-four.example, 333" in msgs and "res-9 DIRECT→RESELLER" in msgs
    ctx.close()


def test_post_webhook() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    status = post_webhook("https://hooks.example/x", [Alert(target="t", level="warning", message="m")], client)
    assert status == 200
    assert "[WARNING] t: m" in seen["body"]["text"]  # type: ignore[index]


def test_read_targets() -> None:
    text = "domain,notes\nacme.example, big\n# skip\n\nacme.example\nhttps://x.example/ads.txt\nb=https://dev.example\n"
    assert read_targets(text) == ["acme.example", "https://x.example/ads.txt", "b=https://dev.example"]


def test_check_many_and_reports() -> None:
    ctx = Context.create(demo=True)
    seen: list[int] = []
    targets = ["demo:acme-news.example", "demo:northwind-sports.example", "demo:tailspin-travel.example"]
    reports = check_many(targets, ctx=ctx, workers=3, progress=lambda d, t, r: seen.append(d))
    ctx.close()
    assert [r.target for r in reports] == targets
    assert sorted(seen) == [1, 2, 3]
    s = summary(reports)
    assert s["checked"] == 3 and s["valid"] == 1 and s["broken"] == ["demo:tailspin-travel.example"]
    assert str(s["verdict"]).startswith("1/3 file(s) valid")
    r = row(reports[0])
    assert set(r) == set(COLUMNS)
    csv_text = to_csv(reports)
    assert csv_text.splitlines()[0] == ",".join(COLUMNS)
    assert len(csv_text.splitlines()) == 4
