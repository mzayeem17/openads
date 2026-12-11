import json
from pathlib import Path

from typer.testing import CliRunner

from inapp_ad_debugger import __version__
from inapp_ad_debugger.cli import app
from inapp_ad_debugger.demo import GAID

from .conftest import bid, har

runner = CliRunner()


def test_version_and_demo_list() -> None:
    assert __version__ in runner.invoke(app, ["--version"]).output
    out = runner.invoke(app, ["demo"]).output
    assert "demo:broken" in out and "demo:healthy" in out


def test_inspect_demo_broken_text() -> None:
    res = runner.invoke(app, ["inspect", "demo:broken"])
    assert res.exit_code == 1
    out = res.output
    assert out.startswith("5 errors, 8 warnings") and "Ad opportunities (2)" in out
    assert (
        "[IDs]" in out and "[Consent]" in out and "[Bundle]" in out and "[app-ads.txt]" in out and "[Delivery]" in out
    )
    assert "bid under floor" in out and "response from Harborview Network is not in a readable format" in out
    assert "waterfall (one after another)" in out and "Not in the file: Harborview Network" in out
    assert "Demo mode" in out and GAID not in out and "(http)" in out and "nbr 2" in out


def test_inspect_demo_healthy_and_options() -> None:
    res = runner.invoke(app, ["inspect", "demo:healthy", "--no-requests"])
    assert res.exit_code == 0 and res.output.startswith("Looks healthy")
    assert "in-app bidding" in res.output and "Ad requests\n" not in res.output
    shown = runner.invoke(app, ["inspect", "demo:broken", "--show-ids", "--json"])
    doc = json.loads(shown.output)
    assert doc["ok"] is False and doc["calls"][0]["signals"]["ifa"] == GAID and doc["app_ads"]["records"] == 4


def test_inspect_a_file_stdin_and_expected_bundle(tmp_path: Path) -> None:
    f = tmp_path / "capture.har"
    f.write_bytes(har(bid()))
    ok = runner.invoke(app, ["inspect", str(f)])
    assert ok.exit_code == 0 and "capture.har" not in ok.output.splitlines()[0]
    wrong = runner.invoke(app, ["inspect", str(f), "--bundle", "com.acme.other", "--platform", "Android"])
    assert wrong.exit_code == 1 and "com.acme.other" in wrong.output
    piped = runner.invoke(app, ["inspect", "-", "--json"], input=har(bid()).decode())
    assert json.loads(piped.output)["ad_requests"] == 1


def test_inspect_with_a_catalogue_and_local_app_ads(tmp_path: Path) -> None:
    f = tmp_path / "capture.har"
    f.write_bytes(har(bid(url="https://bid.fabrikam-rtb.example/auction")))
    cat = tmp_path / "cat.json"
    cat.write_text(
        json.dumps(
            [
                {
                    "name": "Fabrikam Bidder",
                    "role": "exchange",
                    "hosts": ["fabrikam-rtb.example"],
                    "ads_txt_domain": "fabrikam-rtb.example",
                }
            ]
        )
    )
    ads = tmp_path / "app-ads.txt"
    ads.write_text("fabrikam-rtb.example, tw-5501, DIRECT\n")
    res = runner.invoke(app, ["inspect", str(f), "--catalog", str(cat), "--app-ads", str(ads)])
    assert res.exit_code == 0, res.output
    assert "Fabrikam Bidder" in res.output and "In the file: Fabrikam Bidder" in res.output


def test_inspect_errors(tmp_path: Path) -> None:
    assert runner.invoke(app, ["inspect", "missing.har"]).exit_code == 2
    assert runner.invoke(app, ["inspect", "demo:nope"]).exit_code == 2
    f = tmp_path / "capture.har"
    f.write_bytes(har(bid()))
    assert runner.invoke(app, ["inspect", str(f), "--platform", "symbian"]).exit_code == 2
    bad = tmp_path / "cat.json"
    bad.write_text("{}")
    assert runner.invoke(app, ["inspect", str(f), "--catalog", str(bad)]).exit_code == 2
    native = tmp_path / "s.chls"
    native.write_bytes(b"\xac\xed\x00\x05")
    res = runner.invoke(app, ["inspect", str(native)])
    assert res.exit_code == 1 and res.output.startswith("Not read") and "Export Session" in res.output


def test_appads_command() -> None:
    res = runner.invoke(app, ["appads", "demo:com.acme.puzzle"])
    assert res.exit_code == 0 and "acme-puzzle.example/app-ads.txt (4 lines)" in res.output
    doc = json.loads(runner.invoke(app, ["appads", "demo:1234567890", "--json"]).output)
    assert doc["developer_url"] == "https://northwind-solitaire.example" and doc["findings"] == []
    missing = runner.invoke(app, ["appads", "demo:https://nothing.example"])
    assert missing.exit_code == 1 and "ERROR" in missing.output
    ios = runner.invoke(app, ["appads", "com.northwind.solitaire", "--platform", "ios"])
    assert ios.exit_code == 2 and "numeric App Store ID" in ios.output


def test_demo_save(tmp_path: Path) -> None:
    out = tmp_path / "demo.har"
    assert runner.invoke(app, ["demo", "--save", str(out), "--name", "healthy"]).exit_code == 0
    assert json.loads(out.read_text())["log"]["entries"]
    assert runner.invoke(app, ["inspect", str(out)]).exit_code == 0
    assert runner.invoke(app, ["demo", "--save", str(out), "--name", "nope"]).exit_code == 2
