import json
from pathlib import Path

from typer.testing import CliRunner

from adstxt_manager import __version__
from adstxt_manager.cli import app
from adstxt_manager.demo import ACME_PREVIOUS

runner = CliRunner()


def run(*args: str, input: str | None = None):  # type: ignore[no-untyped-def]
    return runner.invoke(app, list(args), input=input)


def test_version_and_demo_list() -> None:
    assert __version__ in run("--version").output
    out = run("demo").output
    assert "demo:acme-news.example" in out and "Try:" in out


def test_check_text_and_exit_codes() -> None:
    r = run("check", "demo:acme-news.example", "--lines")
    assert r.exit_code == 1
    assert "Invalid: 3 error(s)" in r.output and "Lines vs sellers.json" in r.output
    assert "Demo mode" in r.output
    r = run("check", "demo:northwind-sports.example", "-q")
    assert r.exit_code == 0 and r.output.startswith("Looks good")


def test_check_json_many() -> None:
    r = run("check", "northwind-sports.example", "wingtip-toys.example", "--demo", "--json")
    data = json.loads(r.output)
    assert [d["ok"] for d in data] == [True, True]
    one = json.loads(run("check", "demo:northwind-sports.example", "--json").output)
    assert one["verdict"].startswith("Looks good")


def test_check_options(tmp_path: Path) -> None:
    f = tmp_path / "ads.txt"
    f.write_text("ssp-one.example, 1001, DIRECT\n", encoding="utf-8")
    r = run("check", str(f), "--no-sellers", "--no-cache", "--timeout", "2")
    assert r.exit_code == 0, r.output
    r = run("check", "demo:acme-news.example", "--sellers-url", "bad")
    assert r.exit_code != 0


def test_bulk(tmp_path: Path) -> None:
    csv_path = tmp_path / "out.csv"
    r = run("bulk", "--demo", "--csv", str(csv_path))
    assert r.exit_code == 1
    assert "4/9 file(s) valid" in r.output and "Top issues" in r.output
    assert csv_path.read_text().startswith("target,ok,verdict")
    targets = tmp_path / "t.txt"
    targets.write_text("demo:northwind-sports.example\n", encoding="utf-8")
    r = run("bulk", str(targets), "--json")
    assert r.exit_code == 0
    assert json.loads(r.output)["summary"]["valid"] == 1
    r = run("bulk", "-", input="# nothing\n")
    assert r.exit_code != 0


def test_diff(tmp_path: Path) -> None:
    old, new = tmp_path / "old.txt", tmp_path / "new.txt"
    old.write_text("a.example, 1, DIRECT\nb.example, 2, RESELLER\n", encoding="utf-8")
    new.write_text("a.example, 1, RESELLER\n", encoding="utf-8")
    r = run("diff", str(old), str(new))
    assert r.exit_code == 1
    assert "- b.example, 2, RESELLER" in r.output and "~ a.example, 1: DIRECT → RESELLER" in r.output
    assert run("diff", str(old), str(old)).exit_code == 0
    assert json.loads(run("diff", str(old), str(new), "--json").output)["changed"] is True


def test_monitor(tmp_path: Path) -> None:
    store = tmp_path / "snap"
    req = tmp_path / "req.txt"
    req.write_text("ssp-four.example, 333\n", encoding="utf-8")
    r = run("monitor", "--demo", "--store", str(store), "--required", str(req))
    assert r.exit_code == 2, r.output
    assert "ssp-four.example, 333" in r.output
    targets = tmp_path / "t.txt"
    targets.write_text("demo:northwind-sports.example\n", encoding="utf-8")
    r = run("monitor", f"@{targets}", "--store", str(store), "--json")
    assert r.exit_code == 0
    assert json.loads(r.output)[0]["target"] == "demo:northwind-sports.example"
    assert run("monitor", "--store", str(store)).exit_code != 0
    assert ACME_PREVIOUS  # seed used by --demo


def test_cleanup(tmp_path: Path) -> None:
    out = tmp_path / "clean.txt"
    usage = tmp_path / "usage.csv"
    usage.write_text("ssp-one.example,1001,10\n", encoding="utf-8")
    r = run("cleanup", "demo:acme-news.example", "--out", str(out), "--usage", str(usage))
    assert r.exit_code == 0
    assert "unused-reseller" in r.output and out.exists()
    data = json.loads(run("cleanup", "demo:acme-news.example", "--json").output)
    assert data["removed"] == 2
    assert run("cleanup", "demo:tailspin-travel.example").exit_code != 0


def test_build(tmp_path: Path) -> None:
    partners = tmp_path / "p.csv"
    partners.write_text("ssp-one.example,1001,DIRECT\nbad,1,DIRECT\n", encoding="utf-8")
    out = tmp_path / "ads.txt"
    r = run(
        "build",
        str(partners),
        "--owner",
        "acme-media.example",
        "--manager",
        "sales.example, US",
        "--contact",
        "ops@acme-media.example",
        "--subdomain",
        "news.acme-media.example",
        "--inventory-partner",
        "contoso.example",
        "--fill-cert-ids",
        "--demo",
        "--out",
        str(out),
    )
    assert r.exit_code == 0, r.output
    text = out.read_text()
    assert "ssp-one.example, 1001, DIRECT, a1b2c3d4e5f60718" in text
    assert "bad-partner-row" in r.output
    r = run("build", "-", "--app", input="ssp.example,1,RESELLER\n")
    assert "# app-ads.txt" in r.output


def test_app_path() -> None:
    r = run("app-path", "https://www.games.dev.example/x")
    assert r.output.splitlines() == ["https://games.dev.example/app-ads.txt", "then https://dev.example/app-ads.txt"]
