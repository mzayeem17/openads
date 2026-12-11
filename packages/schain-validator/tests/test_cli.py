import json
from pathlib import Path

from typer.testing import CliRunner

from schain_validator import __version__
from schain_validator.cli import app
from schain_validator.demo import SAMPLES

runner = CliRunner()


def run(*args: str, input: str | None = None):  # type: ignore[no-untyped-def]
    return runner.invoke(app, list(args), input=input)


def test_version_and_demo_list() -> None:
    assert __version__ in run("--version").output
    out = run("demo").output
    assert "demo:unauthorized" in out and "demo:sloppy-exchange.example" in out and "Try:" in out


def test_chain_text_and_exit_codes() -> None:
    r = run("chain", "demo:clean")
    assert r.exit_code == 0 and r.output.startswith("Verified: 2 hops")
    assert "[ Acme Media ]" in r.output and "As a URL parameter: schain=1.0,1!" in r.output
    assert "Demo mode" in r.output and "sellers.json:" in r.output
    r = run("chain", "demo:unauthorized")
    assert r.exit_code == 1 and "✗ ERROR seller-not-authorized" in r.output and "(judgement call)" in r.output
    assert "fix: If the path is real" in r.output
    r = run("chain", "demo:ctv", "-q")
    assert r.exit_code == 0 and "legacy-location" not in r.output and "[ Buyer ]" not in r.output
    assert run("chain", "demo:nope").exit_code == 2


def test_chain_json_mermaid_and_svg(tmp_path: Path) -> None:
    data = json.loads(run("chain", "demo:clean", "--json", "--mermaid").output)
    assert data["ok"] and data["diagram"].startswith("flowchart LR") and len(data["hops"]) == 2
    out = tmp_path / "path.svg"
    r = run("chain", "demo:spliced", "--svg", str(out))
    assert r.exit_code == 1 and out.read_text().startswith("<svg") and f"Diagram written to {out}" in r.output
    run("chain", "demo:clean", "--json", "--svg", str(out))
    assert "Acme Media" in out.read_text()


def test_chain_from_file_stdin_and_options(tmp_path: Path) -> None:
    ads = tmp_path / "ads.txt"
    ads.write_text("exchange1.com, 1234, DIRECT\n")
    req = tmp_path / "request.json"
    req.write_text(SAMPLES["clean"].source)
    common = ("--no-sellers", "--no-cache", "--ads-txt", str(ads))
    r = run("chain", "1.0,1!exchange1.com,1234,1", *common)
    assert r.exit_code == 0 and "ads.txt DIRECT" in r.output and "sellers.json lookups were skipped" in r.output
    r = run(
        "chain",
        "-",
        *common,
        input='{"ver": "1.0", "complete": 1, "nodes": [{"asi": "exchange1.com", "sid": "1234", "hp": 1}]}',
    )
    assert r.exit_code == 0 and "found at schain object" in r.output
    r = run("chain", str(req), "--no-sellers", "--no-ads-txt", "--no-cache")
    assert r.exit_code == 0 and "found at source.schain" in r.output and "ads.txt was not checked." in r.output
    assert run("chain", "demo:clean", "--sellers-url", "oops").exit_code == 2
    assert (
        run(
            "chain", "demo:clean", "--sellers-url", "a.example=https://a.example/s.json", "--site", "acme-news.example"
        ).exit_code
        == 0
    )


def test_sellers_command(tmp_path: Path) -> None:
    r = run("sellers", "demo:brightpath-ssp.example")
    assert r.exit_code == 0 and r.output.startswith("Valid: 4 sellers")
    assert "Sellers: 4 (3 PUBLISHER, 1 INTERMEDIARY); 0 confidential, 0 passthrough" in r.output
    assert "Identifiers: TAG-ID=a1b2c3d4e5f60718" in r.output
    r = run("sellers", "demo:sloppy-exchange.example", "demo:brightpath-ssp.example", "-q")
    assert r.exit_code == 1 and "fix: Use 'northwind-sports.example'." in r.output and "unknown-field" not in r.output
    many = json.loads(run("sellers", "demo:sloppy-exchange.example", "demo:quietbox-ssp.example", "--json").output)
    assert [m["ok"] for m in many] == [False, False]
    one = json.loads(run("sellers", "demo:brightpath-ssp.example", "--json").output)
    assert one["sellers"] == 4
    f = tmp_path / "sellers.json"
    f.write_text(
        json.dumps(
            {
                "version": "1.0",
                "contact_email": "a@b.example",
                "sellers": [{"seller_id": str(i), "seller_type": "X"} for i in range(5)],
            }
        )
    )
    r = run("sellers", str(f), "--examples", "2")
    assert "(5 findings of this kind in total)" in r.output and "Note: Showing the first 2 findings" in r.output


def test_parse_command(tmp_path: Path) -> None:
    r = run("parse", "1.0,1!exchange1.com,123%2CB,1")
    assert r.exit_code == 0 and json.loads(r.stdout)["nodes"][0]["sid"] == "123,B"
    r = run(
        "parse",
        '{"ver": "1.0", "complete": 1, "nodes": [{"asi": "exchange1.com", "sid": "1234", "hp": 1}]}',
        "--to",
        "param",
    )
    assert r.stdout.strip() == "1.0,1!exchange1.com,1234,1,,,"
    r = run("parse", "https://ads.example/tag?schain=2.0,1!exchange1.com,1234,0")
    assert r.exit_code == 1 and "ERROR bad-ver" in r.stderr and "WARNING hp-not-1" in r.stderr
    assert run("parse", "https://ads.example/tag").exit_code == 1
