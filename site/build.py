"""Build the OpenAds site into ./_site. Standard library only: `python3 build.py`."""

from __future__ import annotations

import json
import shutil
from html import escape as e
from pathlib import Path

from content import FINDER, GH, GROUPS, HERO, LINKEDIN, REPO, TOOLS, USE_CASES

ROOT = Path(__file__).parent
OUT = ROOT / "_site"
BY_SLUG = {t["slug"]: t for t in TOOLS}
STATUS = {"fail": "Problem found", "warn": "Needs attention", "ok": "All clear"}
ICON_GH = '<svg viewBox="0 0 16 16" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M8 0a8 8 0 0 0-2.53 15.59c.4.07.55-.17.55-.38v-1.34c-2.23.48-2.7-1.07-2.7-1.07-.36-.93-.89-1.17-.89-1.17-.73-.5.05-.49.05-.49.8.06 1.23.83 1.23.83.72 1.22 1.87.87 2.33.66.07-.52.28-.87.5-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.22 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.28.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48v2.19c0 .21.15.46.55.38A8 8 0 0 0 8 0Z"/></svg>'
ICON_IN = '<svg viewBox="0 0 16 16" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M1.6 0h12.8A1.6 1.6 0 0 1 16 1.6v12.8a1.6 1.6 0 0 1-1.6 1.6H1.6A1.6 1.6 0 0 1 0 14.4V1.6A1.6 1.6 0 0 1 1.6 0Zm3.2 13.4V6.2H2.5v7.2h2.3ZM3.65 5.2a1.33 1.33 0 1 0 0-2.66 1.33 1.33 0 0 0 0 2.66Zm9.85 8.2V9.45c0-2.1-1.13-3.42-2.9-3.42-.86 0-1.6.42-2 1.05V6.2H6.4v7.2h2.3V9.6c0-.9.5-1.5 1.25-1.5s1.25.55 1.25 1.5v3.8h2.3Z"/></svg>'


def author_links(cls: str = "btn quiet") -> str:
    out = [f'<a class="{cls}" href="{GH}" rel="me noopener" target="_blank">{ICON_GH}<span>GitHub</span></a>']
    if LINKEDIN:
        out.append(f'<a class="{cls}" href="{LINKEDIN}" rel="me noopener" target="_blank">{ICON_IN}<span>LinkedIn</span></a>')
    return "".join(out)


def runs_as(t: dict) -> str:
    if t["slug"] == "ad-debugger-extension":
        return "Chrome side panel"
    if t["serve"]:
        return "Command line, Python library, MCP server for Claude"
    return "Python library"


def page(title: str, description: str, body: str, root: str, current: str, scripts: tuple[str, ...] = (), head: str = "") -> str:
    def nav(href: str, label: str, key: str) -> str:
        cur = ' aria-current="page"' if key == current else ""
        return f'<a href="{root}{href}"{cur}>{label}</a>'

    def foot_list(group: str) -> str:
        return "".join(f'<li><a href="{root}tools/{t["slug"]}.html">{e(t["name"])}</a></li>' for t in TOOLS if t["group"] == group)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:type" content="website">
<link rel="icon" href="{root}assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{root}assets/site.css">{head}
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top">
  <div class="wrap top-row">
    <a class="brand" href="{root}index.html"><span class="mark" aria-hidden="true"></span>OpenAds <span class="by">by Zayeem</span></a>
    <nav aria-label="Main">
      {nav("index.html#tools", "Tools", "tools")}
      {nav("use-cases.html", "Use cases", "use-cases")}
      {nav("install.html", "Install", "install")}
      {nav("state-of-ads-txt.html", "Research", "research")}
      <a href="{REPO}">GitHub</a>
    </nav>
  </div>
</header>
<main id="main">
{body}
</main>
<footer class="foot">
  <div class="wrap foot-grid">
    <div class="foot-about">
      <a class="brand" href="{root}index.html"><span class="mark" aria-hidden="true"></span>OpenAds <span class="by">by Zayeem</span></a>
      <p>Free, open-source tools for ad operations, yield and ad troubleshooting. Built and maintained by Mohttashim Zayeem Chekan.</p>
      <p class="foot-social">{author_links("social")}</p>
    </div>
    <nav aria-label="Platform products"><p class="foot-h">Platform products</p><ul>{foot_list("platform")}</ul></nav>
    <nav aria-label="Single-purpose tools"><p class="foot-h">Single-purpose tools</p><ul>{foot_list("single")}</ul></nav>
    <nav aria-label="Site"><p class="foot-h">Site</p><ul>
      <li><a href="{root}use-cases.html">Use cases</a></li>
      <li><a href="{root}install.html">Install</a></li>
      <li><a href="{root}state-of-ads-txt.html">State of ads.txt</a></li>
      <li><a href="{root}ads-txt-checker.html">ads.txt checker</a></li>
      <li><a href="{root}tools/openads-core.html">OpenAds core</a></li>
      <li><a href="{REPO}">All the code</a></li>
    </ul></nav>
  </div>
  <div class="wrap foot-base">
    <p>Open source under the MIT license.</p>
    <p>Every tool example on this site is synthetic. The research uses public ads.txt and sellers.json files and names no company. No cookies, no tracking, nothing loaded from other servers.</p>
  </div>
</footer>
{"".join(f'<script src="{root}assets/{js}" defer></script>' for js in scripts)}<script src="{root}assets/site.js" defer></script>
</body>
</html>
"""


def code(lines: list[str]) -> str:
    text = "\n".join(lines)
    return f'<div class="code"><button type="button" class="copy" data-copy>Copy</button><pre><code>{e(text)}</code></pre></div>'


def verdict(tool: dict, root: str, link: bool = True) -> str:
    st = tool["sample_status"]
    more = f'<a href="{root}tools/{tool["slug"]}.html">See {e(tool["name"])}</a>' if link else ""
    return f"""<article class="verdict {st}">
  <p class="asked">{e(tool["sample_q"])}</p>
  <p class="status"><span class="dot" aria-hidden="true"></span>{STATUS[st]}</p>
  <p class="said">{e(tool["sample"])}</p>
  <p class="from">Answered by {e(tool["name"])}, on its built-in demo data. {more}</p>
</article>"""


def home() -> str:
    hero_tools = [BY_SLUG[s] for s in HERO]
    def tab(i: int, t: dict) -> str:
        sel = "true" if i == 0 else "false"
        idx = "" if i == 0 else ' tabindex="-1"'
        return f'<button type="button" role="tab" id="q-{i}" aria-controls="a-{i}" aria-selected="{sel}"{idx}>{e(t["sample_q"])}</button>'

    def panel(i: int, t: dict) -> str:
        hid = "" if i == 0 else " hidden"
        return f'<div role="tabpanel" id="a-{i}" aria-labelledby="q-{i}"{hid}>{verdict(t, "")}</div>'

    tabs = "\n".join(tab(i, t) for i, t in enumerate(hero_tools))
    panels = "\n".join(panel(i, t) for i, t in enumerate(hero_tools))
    finder = "\n".join(
        f'<tr><th scope="row">{e(p)}</th><td><a href="tools/{s}.html">{e(BY_SLUG[s]["name"])}</a></td><td><code>{e(c)}</code></td></tr>'
        for p, s, c in FINDER
    )
    groups = []
    for key, title, blurb in GROUPS:
        mine = [t for t in TOOLS if t["group"] == key]
        if key == "platform":
            cards = "\n".join(
                f"""<a class="card" href="tools/{t["slug"]}.html">
  <span class="tool-name">{e(t["name"])}</span>
  <span class="tool-kind">{e(t["kind"])}</span>
  <span class="tool-pitch">{e(t["pitch"])}</span>
  <span class="card-asks">{"".join(f"<span>{e(q)}</span>" for q, _ in t["answers"][:3])}</span>
  <span class="card-go">Open {e(t["name"])}</span>
</a>"""
                for t in mine
            )
            inner = f'<div class="cards">{cards}</div>'
        else:
            items = "\n".join(
                f"""<li><a class="tool" href="tools/{t["slug"]}.html">
  <span class="tool-name">{e(t["name"])}</span>
  <span class="tool-kind">{e(t["kind"])}</span>
  <span class="tool-pitch">{e(t["pitch"])}</span>
</a></li>"""
                for t in mine
            )
            inner = f'<ul class="tools">{items}</ul>'
        groups.append(f'<section class="group group-{key}"><div class="group-head"><h3>{e(title)}</h3><p>{e(blurb)}</p></div>{inner}</section>')
    body = f"""
<section class="hero">
  <div class="wrap hero-grid">
    <div class="hero-copy">
      <h1>The ad ops question you were about to spend an hour on.</h1>
      <p class="lede">OpenAds is a family of free, open-source tools for ad operations, yield and ad troubleshooting. Ask a question from the command line or from Claude. Each tool answers with a verdict first, then the evidence.</p>
      <p class="actions"><a class="btn" href="install.html">Try it in demo mode</a><a class="btn quiet" href="#tools">See the ten tools</a></p>
      <ul class="facts">
        <li><strong>10</strong> open-source tools</li>
        <li><strong>0</strong> accounts needed to try</li>
        <li><strong>MIT</strong> licensed</li>
      </ul>
    </div>
    <div class="ask">
      <div class="ask-bar"><p id="ask-label">Pick a question to see the answer</p><span class="ask-tag">Demo data</span></div>
      <div class="questions" role="tablist" aria-labelledby="ask-label">
{tabs}
      </div>
      <div class="answers">
{panels}
      </div>
    </div>
  </div>
</section>

<section class="band">
  <div class="wrap three">
    <div><h2>Verdict first</h2><p>Every answer opens with what is wrong and where, in a sentence you can forward. The numbers and the reasoning follow, along with anything the tool had to assume.</p></div>
    <div><h2>Safe by default</h2><p>The tools read. Anything that could change an ad server is switched off until you turn it on, shows you a preview first, and needs a confirm token to apply.</p></div>
    <div><h2>Nothing to sign up for</h2><p>Every tool has a demo mode with a made-up publisher and planted problems, so you can try it with no account, no credentials and no network.</p></div>
  </div>
</section>

<section class="wrap section" id="find">
  <h2>Start from the problem</h2>
  <p class="section-lede">Find the row that sounds like your day. The last column is the command or tool name to run.</p>
  <div class="table-scroll">
  <table class="finder">
    <thead><tr><th scope="col">What is happening</th><th scope="col">Use</th><th scope="col">Run</th></tr></thead>
    <tbody>
{finder}
    </tbody>
  </table>
  </div>
</section>

<section class="wrap section" id="tools">
  <h2>The tools</h2>
  <p class="section-lede">Ten tools. Use one, or several together: the platform products call the single-purpose tools when a question needs them.</p>
  {"".join(groups)}
</section>

<section class="band">
  <div class="wrap closing">
    <h2>Who it is for</h2>
    <ul class="people">
      <li><strong>Ad ops and trafficking.</strong> Launch checks, pacing, delivery problems, discrepancies.</li>
      <li><strong>Yield and revenue analysts.</strong> Revenue changes, floors, demand partners, morning summaries.</li>
      <li><strong>Video and CTV teams.</strong> VAST chains, pods, demand tags, device macros.</li>
      <li><strong>Troubleshooters and support.</strong> Empty slots, app captures, bad creatives, supply chains.</li>
      <li><strong>Media buyers.</strong> Supply paths, deal problems, wasted spend.</li>
    </ul>
    <p class="actions"><a class="btn" href="use-cases.html">Read the use cases</a></p>
  </div>
</section>

<section class="wrap author">
  <div class="author-card">
    <div>
      <h2>OpenAds by Zayeem</h2>
      <p>Built and maintained by Mohttashim Zayeem Chekan. Free to use, change and share under the MIT license. Bug reports, ideas and pull requests are welcome on GitHub.</p>
    </div>
    <p class="actions">{author_links()}</p>
  </div>
</section>
"""
    return page(
        "OpenAds: open-source tools for ad ops, yield and ad troubleshooting",
        "Free, open-source tools for ad operations: Google Ad Manager and SpringServe analysis, VAST and CTV debugging, ads.txt, sellers.json and supply chain checks, creative safety, and buy-side audits. Command line, Python and Claude (MCP).",
        body,
        "",
        "tools",
    )


def tool_page(t: dict) -> str:
    root = "../"
    is_core = t["slug"] == "openads-core"
    answers = "\n".join(f"<div><dt>{e(q)}</dt><dd>{e(a)}</dd></div>" for q, a in t["answers"])
    who = "\n".join(f"<li>{e(w)}</li>" for w in t["who"])
    notes = "\n".join(f"<li>{e(n)}</li>" for n in t["notes"])
    why = "\n".join(f"<p>{e(p)}</p>" for p in t["why"])
    sample = "" if not t["sample_q"] else f'<section class="section" id="sample"><h2>What an answer looks like</h2>{verdict(t, root, link=False)}</section>'
    after = f"<p>{e(t['after_quickstart'])}</p>" if t.get("after_quickstart") else ""
    if t["slug"] == "adstxt-manager":
        after += f'<p>No install at all: paste a file into the <a href="{root}ads-txt-checker.html">in-browser ads.txt checker</a> for the same line-by-line syntax checks, without the sellers.json lookups.</p>'
    if t["pypi"] and not is_core:
        qs_intro = "It is on PyPI, so with <a href=\"https://docs.astral.sh/uv/\">uv</a> installed there is nothing to clone:"
    elif is_core:
        qs_intro = "It is on PyPI:"
    elif t["slug"] == "ad-debugger-extension":
        qs_intro = "Build it and load it into Chrome:"
    else:
        qs_intro = "Clone it and run the demo. You need <a href=\"https://docs.astral.sh/uv/\">uv</a>."
    claude = ""
    if t["serve"]:
        s = t["serve"]
        if t["pypi"] and t.get("extra"):
            pkg = f'{s}[{t["extra"]}]'
            cc = [f"claude mcp add {s} -- uvx --from '{pkg}' {s} serve"]
            desk = ["{", '  "mcpServers": {', f'    "{s}": {{ "command": "uvx", "args": ["--from", "{pkg}", "{s}", "serve"] }}', "  }", "}"]
        elif t["pypi"]:
            cc = [f"claude mcp add {s} -- uvx {s} serve"]
            desk = ["{", '  "mcpServers": {', f'    "{s}": {{ "command": "uvx", "args": ["{s}", "serve"] }}', "  }", "}"]
        else:
            cc = [f"claude mcp add {s} -- uv run --directory /absolute/path/to/{s} {s} serve"]
            desk = [
                "{",
                '  "mcpServers": {',
                f'    "{s}": {{',
                '      "command": "uv",',
                f'      "args": ["run", "--directory", "/absolute/path/to/{s}", "{s}", "serve"]',
                "    }",
                "  }",
                "}",
            ]
        claude = f"""<section class="section" id="claude"><h2>Use it from Claude</h2>
<p>In Claude Code, run this once:</p>{code(cc)}
<p>In Claude Desktop, add this to <code>claude_desktop_config.json</code> (Settings, Developer, Edit Config) and restart:</p>{code(desk)}
<p>Then ask in plain words. <a href="{root}install.html">More on setup</a>.</p></section>"""
    links = [f'<a class="btn" href="{REPO}/tree/main/packages/{t["slug"]}">{ICON_GH}<span>Open on GitHub</span></a>']
    if t["pypi"]:
        links.append(f'<a class="btn quiet" href="https://pypi.org/project/{t["slug"]}/">PyPI</a>')
    head_a = "What you get" if is_core else "What it answers"
    toc = [("why", "Why it exists")]
    if t["sample_q"]:
        toc.append(("sample", "Sample answer"))
    toc += [("answers", head_a), ("who", "Who it is for"), ("try", "Try it")]
    if t["serve"]:
        toc.append(("claude", "Use it from Claude"))
    toc.append(("notes", "Good to know"))
    toc_html = "".join(f'<li><a href="#{i}">{e(label)}</a></li>' for i, label in toc)
    if t["pypi"]:
        get = f"<code>pip install {e(t['slug'])}</code>"
    elif t["slug"] == "ad-debugger-extension":
        get = "Build from source"
    else:
        get = "Clone from GitHub"
    body = f"""
<section class="tool-hero">
  <div class="wrap">
    <p class="crumb"><a href="{root}index.html#tools">Tools</a> / {e(t["name"])}</p>
    <h1>{e(t["name"])}</h1>
    <p class="kind">{e(t["kind"])}</p>
    <p class="lede">{e(t["pitch"])}</p>
    <p class="actions">{"".join(links)}</p>
  </div>
</section>
<div class="wrap doc">
<div class="doc-main">
<section class="section" id="why"><h2>Why it exists</h2>{why}</section>
{sample}
<section class="section" id="answers"><h2>{head_a}</h2><dl class="qa">{answers}</dl></section>
<section class="section" id="who"><h2>Who it is for</h2><ul class="plain">{who}</ul></section>
<section class="section" id="try"><h2>Try it in a minute</h2><p>{qs_intro}</p>{code(t["quickstart"])}{after}</section>
{claude}
<section class="section" id="notes"><h2>Good to know</h2><ul class="plain">{notes}</ul>
<p>The full feature list, every command and the limits are in the <a href="{REPO}/tree/main/packages/{t["slug"]}#readme">README</a>.</p></section>
</div>
<aside class="doc-side" aria-label="About this tool">
  <dl class="glance">
    <div><dt>Runs as</dt><dd>{runs_as(t)}</dd></div>
    <div><dt>Get it</dt><dd>{get}</dd></div>
    <div><dt>Demo mode</dt><dd>{"Sample data included, no account needed" if not is_core else "A demo connector with synthetic data"}</dd></div>
    <div><dt>License</dt><dd>MIT</dd></div>
  </dl>
  <nav aria-label="On this page"><p class="side-h">On this page</p><ul>{toc_html}</ul></nav>
</aside>
</div>
"""
    return page(f"{t['name']}: {t['kind']} | OpenAds", t["pitch"], body, root, "tools")


def use_cases() -> str:
    blocks = []
    for u in USE_CASES:
        t = BY_SLUG[u["tool"]]
        steps = "\n".join(f"<li>{e(s)}</li>" for s in u["steps"])
        blocks.append(f"""<article class="case">
  <header><h2>{e(u["title"])}</h2><p class="case-who">{e(u["who"])}</p></header>
  <p>{e(u["situation"])}</p>
  <p class="you-ask"><span>You ask</span> “{e(u["ask"])}”</p>
  <h3>What happens</h3>
  <ol>{steps}</ol>
  <p class="you-get"><strong>You get:</strong> {e(u["result"])}</p>
  <p><a href="tools/{t["slug"]}.html">Start with {e(t["name"])}</a></p>
</article>""")
    body = f"""
<section class="tool-hero"><div class="wrap narrow">
  <h1>Use cases</h1>
  <p class="lede">Six ordinary days in ad operations, and what each tool does with them. The steps are in the order the tool takes them.</p>
</div></section>
<div class="wrap narrow cases">{"".join(blocks)}</div>
"""
    return page(
        "Use cases | OpenAds",
        "How ad ops, yield, CTV, ad quality and buying teams use OpenAds: revenue drops, launch QA, VAST errors, ads.txt problems, bad creatives and stuck deals.",
        body,
        "",
        "use-cases",
    )


def install() -> str:
    rows = "\n".join(
        f'<tr><th scope="row"><a href="tools/{t["slug"]}.html">{e(t["name"])}</a></th>'
        f'<td>{"<code>uvx " + e(t["slug"]) + "</code> or <code>pip install " + e(t["slug"]) + "</code>" if t["pypi"] and t["slug"] != "openads-core" else ("<code>pip install openads-core</code>" if t["pypi"] else ("Build from source (Node)" if t["slug"] == "ad-debugger-extension" else "Clone from GitHub, then <code>uv sync</code>"))}</td>'
        f'<td>{"Yes" if t["serve"] else "No"}</td></tr>'
        for t in TOOLS
    )
    body = f"""
<section class="tool-hero"><div class="wrap narrow">
  <h1>Install</h1>
  <p class="lede">Start in demo mode. It needs no account and no credentials, and it shows you exactly what the tool will say about a real setup.</p>
</div></section>
<div class="wrap narrow">

<section class="section"><h2>1. Get uv</h2>
<p>The Python tools run with <a href="https://docs.astral.sh/uv/">uv</a>, which installs Python and the dependencies for you. Python 3.11 or newer is used.</p>
{code(["curl -LsSf https://astral.sh/uv/install.sh | sh"])}
</section>

<section class="section"><h2>2. Run a demo</h2>
<p>Every Python tool is on PyPI and runs with one line, with nothing to clone:</p>
{code([BY_SLUG[s]["quickstart"][0] for s in ("openads-gam", "openads-springserve", "openads-buyside", "vast-inspector", "adstxt-manager", "schain-validator", "inapp-ad-debugger", "creative-safety-scanner")])}
<p>The Chrome extension is built from GitHub; <a href="tools/ad-debugger-extension.html">its page</a> has the steps.</p>
<div class="table-scroll"><table class="finder">
<thead><tr><th scope="col">Tool</th><th scope="col">How to get it</th><th scope="col">Works in Claude</th></tr></thead>
<tbody>{rows}</tbody></table></div>
</section>

<section class="section"><h2>3. Add it to Claude</h2>
<p>Every tool marked above is an MCP server, so Claude can call it for you. In Claude Code, run one line per tool:</p>
{code(["claude mcp add vast-inspector -- uvx vast-inspector serve", "claude mcp add openads-gam -- uvx openads-gam serve"])}
<p>In Claude Desktop, open Settings, Developer, Edit Config, add the server and restart:</p>
{code(["{", '  "mcpServers": {', '    "openads-gam": { "command": "uvx", "args": ["openads-gam", "serve"] }', "  }", "}"])}
<p>Then ask: “Why did revenue drop yesterday?”</p>
<p>The platform products can show a smaller set of tools for a role. Add <code>--profile adops</code>, <code>--profile yield</code> or <code>--profile troubleshoot</code> after <code>serve</code>.</p>
</section>

<section class="section"><h2>4. Connect a real account (optional)</h2>
<dl class="qa">
<div><dt>Google Ad Manager</dt><dd>A service account added to your network as a user, and the network code, in a local <code>.env</code> file. Start with a read-only role. See the <a href="{REPO}/tree/main/packages/openads-gam#readme">OpenAds GAM README</a>.</dd></div>
<div><dt>SpringServe</dt><dd>A read-only API user in a local <code>.env</code> file. The live connector is in beta. See the <a href="{REPO}/tree/main/packages/openads-springserve#readme">OpenAds SpringServe README</a>.</dd></div>
<div><dt>Buy side</dt><dd>Nothing to connect. Give it the report you already export from your DSP or Google Ads.</dd></div>
<div><dt>The single-purpose tools</dt><dd>Nothing to connect. They read a tag, a file, a capture or a public URL.</dd></div>
</dl>
</section>

<section class="section"><h2>How changes are kept safe</h2>
<ul class="plain">
<li>Every tool is read-only until you set <code>OPENADS_ENABLE_WRITES=1</code>.</li>
<li>A change is first shown as a preview of exactly what would be different.</li>
<li>It is applied only when you pass back the confirm token from that preview. The token works once, for that exact change.</li>
<li>Credentials stay in a local file that is never committed. Nothing is sent anywhere except the ad platform you connected.</li>
<li>There is no telemetry.</li>
</ul>
</section>
</div>
"""
    return page(
        "Install | OpenAds",
        "Install OpenAds tools, run them in demo mode with no credentials, and add them to Claude Desktop or Claude Code as MCP servers.",
        body,
        "",
        "install",
    )


RESEARCH = ROOT / "research" / "state-of-ads-txt-2026-12.json"


def pct(x: float | None) -> str:
    return "—" if x is None else f"{round(x * 100):d}%"


def num(x: float | int | None) -> str:
    return "—" if x is None else f"{x:,.0f}"


def bars(rows: list[dict], label: str, kind: str = "") -> str:
    items = []
    for r in rows:
        w = max(0.0, min(1.0, float(r["share"]))) * 100
        items.append(
            f'<li><span class="bar-label">{e(str(r[label]))}</span>'
            f'<span class="bar-track" aria-hidden="true"><span class="bar-fill {kind}" style="width:{w:.1f}%"></span></span>'
            f'<span class="bar-val"><strong>{pct(r["share"])}</strong> · {num(r["sites"])} sites</span></li>'
        )
    return f'<ul class="bars">{"".join(items)}</ul>'


def histogram(rows: list[dict]) -> str:
    W, H, ml, mb, mt = 640, 230, 44, 40, 22
    top = max(r["sites"] for r in rows)
    step = 200 if top > 400 else 100
    ymax = -(-top // step) * step
    bw = (W - ml - 8) / len(rows)
    y = lambda v: mt + (H - mt - mb) * (1 - v / ymax)
    parts = []
    for v in range(0, ymax + 1, step):
        parts.append(f'<line class="grid" x1="{ml}" x2="{W - 8}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                     f'<text class="tick" x="{ml - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:,}</text>')
    for i, r in enumerate(rows):
        x = ml + i * bw + bw * 0.1
        parts.append(f'<rect class="hist" x="{x:.1f}" y="{y(r["sites"]):.1f}" width="{bw * 0.8:.1f}" height="{y(0) - y(r["sites"]):.1f}" rx="2"><title>{e(r["bucket"])}: {r["sites"]:,} sites</title></rect>'
                     f'<text class="val" x="{x + bw * 0.4:.1f}" y="{y(r["sites"]) - 5:.1f}" text-anchor="middle">{r["sites"]:,}</text>'
                     f'<text class="tick" x="{x + bw * 0.4:.1f}" y="{H - mb + 16}" text-anchor="middle">{e(r["bucket"].split("–")[0])}%</text>')
    parts.append(f'<text class="tick" x="{(ml + W) / 2:.0f}" y="{H - 4}" text-anchor="middle">Share of the site\'s lines that are unlisted</text>')
    label = "Sites by share of lines unlisted: " + ", ".join(f'{r["bucket"]} {r["sites"]}' for r in rows)
    return f'<svg class="histogram" viewBox="0 0 {W} {H}" role="img" aria-label="{e(label)}">{"".join(parts)}</svg>'


def research() -> str:
    d = json.loads(RESEARCH.read_text(encoding="utf-8"))
    h = d["headline"]
    rep = {r["min_sites"]: r for r in d["repeat_unlisted"]}
    cov = "".join(
        f'<span class="seg seg-{i}" style="flex-grow:{r["share"]:.4f}"></span>' for i, r in enumerate(d["coverage"])
    )
    cov_legend = "".join(
        f'<li><span class="sw seg-{i}" aria-hidden="true"></span><span>{e(r["outcome"])}</span>'
        f'<span class="n">{num(r["domains"])}</span><span class="n muted">{pct(r["share"])}</span></li>'
        for i, r in enumerate(d["coverage"])
    )
    ex_rows = "".join(
        f'<tr><th scope="row">{e(r["exchange"])}</th><td>{num(r["sites"])}</td><td>{pct(r["median_unlisted"])}</td>'
        f'<td>{pct(r["sites_with_unlisted"])}</td><td>{pct(r["median_mismatch"])}</td>'
        f'<td>{e(r["sellers_listed"] or "—")}</td><td>{e(r["sellers_json"])}</td></tr>'
        for r in d["exchanges"]
    )
    band_rows = "".join(
        f'<tr><th scope="row">{e(r["band"])}</th><td>{num(r["sites"])}</td><td>{pct(r["unlisted"])}</td><td>{pct(r["verified"])}</td></tr>'
        for r in d["rank_bands"]
    )
    kpis = [
        ("Sites with a usable ads.txt", num(h["sites"])),
        ("Lines checked", f'{h["lines"] / 1e6:.1f}M'),
        ("Lines that verify, median site", pct(h["verified"])),
        ("Wrong DIRECT or RESELLER, median site", pct(h["mismatch"])),
        ("Files with no errors or warnings", num(h["clean_sites"])),
    ]
    kpi_html = "".join(f'<div class="kpi"><p class="kpi-l">{e(a)}</p><p class="kpi-v">{b}</p></div>' for a, b in kpis)
    body = f"""
<section class="tool-hero"><div class="wrap narrow">
  <p class="eyebrow">Research · December 2026</p>
  <h1>State of ads.txt: 10,000 sites</h1>
  <p class="lede">We crawled the {num(h["domains"])} most visited domains and checked every ads.txt line against the exchange's own sellers.json. On the median site, <strong>{pct(h["unlisted"])}</strong> of lines name a seller ID that the exchange does not list, and only <strong>{pct(h["verified"])}</strong> verify cleanly.</p>
</div></section>
<div class="wrap narrow report">

<div class="kpis">{kpi_html}</div>

<section class="section" id="coverage"><h2>What the 10,000 domains returned</h2>
<p class="section-lede">Many top domains are infrastructure with no ads to sell. "Refused this tool" is inconclusive: a bot filter may still let a buyer's crawler through.</p>
<div class="stack" role="img" aria-label="{e(", ".join(r["outcome"] + " " + pct(r["share"]) for r in d["coverage"]))}">{cov}</div>
<ul class="legend">{cov_legend}</ul>
</section>

<section class="section" id="problems"><h2>Problems found</h2>
<p class="section-lede">Share of the {num(h["sites"])} sites with a usable file that have each problem at least once.</p>
{bars(d["problems"], "problem")}
</section>

<section class="section" id="distribution"><h2>How much of each file points at unlisted sellers</h2>
<p class="section-lede">Number of sites in each band. The spike at 90–100% is mostly files with a single line whose one seller the exchange doesn't list.</p>
<div class="chart-box">{histogram(d["unlisted_hist"])}</div>
</section>

<section class="section" id="repeats"><h2>The same unlisted IDs turn up everywhere</h2>
<p><strong>{num(rep[100]["ids"])}</strong> unlisted seller IDs each appear on 100 or more sites, and <strong>{num(rep[500]["ids"])}</strong> on 500 or more. The most widespread appears on <strong>{num(rep[1]["most_sites_for_one_id"])}</strong> sites. That points at a small number of resellers and exchanges whose records don't match, not at thousands of careless publishers.</p>
</section>

<section class="section" id="exchanges"><h2>The 20 exchanges listed on the most sites</h2>
<p class="section-lede">Exchanges are labelled by how many sites list them, not named. "Unlisted" and "wrong relationship" are medians across the sites that list the exchange. An exchange whose sellers.json holds few sellers will show many unlisted IDs whatever publishers do, so a high rate can be a gap on either side.</p>
<div class="table-scroll"><table class="finder report-table">
<thead><tr><th scope="col">Exchange</th><th scope="col">Sites listing it</th><th scope="col">Lines unlisted, median site</th><th scope="col">Sites with any unlisted</th><th scope="col">Wrong relationship, median site</th><th scope="col">Sellers in its sellers.json</th><th scope="col">sellers.json</th></tr></thead>
<tbody>{ex_rows}</tbody></table></div>
</section>

<section class="section" id="dead"><h2>Exchanges that no longer answer, still listed</h2>
<p class="section-lede">Share of sites with a usable file that still carry at least one line for an exchange whose sellers.json did not answer during the crawl.</p>
{bars(d["dead_exchanges"], "exchange", "muted")}
</section>

<section class="section" id="rank"><h2>By rank</h2>
<p class="section-lede">Higher-ranked sites are only slightly tidier.</p>
<div class="table-scroll"><table class="finder report-table">
<thead><tr><th scope="col">Rank</th><th scope="col">Sites with a usable file</th><th scope="col">Lines unlisted, median site</th><th scope="col">Lines that verify, median site</th></tr></thead>
<tbody>{band_rows}</tbody></table></div>
</section>

<section class="section" id="check-yours"><h2>Check your own file</h2>
<p>Paste your ads.txt or app-ads.txt into the <a href="ads-txt-checker.html">in-browser checker</a>: nothing to install, and the file never leaves your browser. It runs the same ads.txt 1.1 checks as the crawl.</p>
<p class="actions cta"><a class="btn" href="ads-txt-checker.html">Check your own file</a></p>
<p>To also look up every seller ID in the exchanges' sellers.json, as the crawl did, use <a href="tools/adstxt-manager.html">adstxt-manager</a>, which is free and open source:</p>
{code(["uvx adstxt-manager check yoursite.com --lines"])}
</section>

<section class="section" id="method"><h2>Method and caveats</h2>
<ul class="plain">
<li><strong>Sites.</strong> The first 10,000 domains of the <a href="https://tranco-list.eu/">Tranco</a> top-sites list, crawled on 9 December 2026. Each /ads.txt was fetched over HTTPS (HTTP only when HTTPS could not connect), following redirects as ads.txt 1.1 allows.</li>
<li><strong>Checks.</strong> Each line was parsed against ads.txt 1.1, then looked up in the exchange's sellers.json: does the seller ID exist, and does DIRECT or RESELLER match the seller type the exchange gives. Each sellers.json was fetched once for the whole crawl.</li>
<li><strong>Medians, not totals.</strong> A few very large files hold a large share of all lines, so totals would mostly describe those files. Figures are medians per site unless they say otherwise.</li>
<li><strong>"Unlisted" is not always the publisher's fault.</strong> The ID may belong to a closed account, or the exchange's sellers.json may be incomplete.</li>
<li><strong>Refused and unanswered.</strong> Domains that refused this tool (HTTP 401, 403, 405, 406 or 429) count as inconclusive, not as missing a file. Some timeouts may come from the crawl's own load.</li>
<li><strong>Unreadable sellers.json.</strong> Lines for exchanges without a readable sellers.json count as neither verified nor unlisted.</li>
<li><strong>No company is named.</strong> The report gives aggregate figures only. The data behind every chart is in <a href="{REPO}/blob/main/site/research/state-of-ads-txt-2026-12.json">the site's repository</a>.</li>
</ul>
</section>
</div>
"""
    return page(
        "State of ads.txt: 10,000 sites | OpenAds",
        f"On the median top site, {pct(h['unlisted'])} of ads.txt lines name a seller ID the exchange's sellers.json does not list. A crawl of 10,000 domains, December 2026.",
        body,
        "",
        "research",
    )


# The checker page may run only this site's own scripts and may not open any connection.
CHECKER_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'none'; form-action 'none'; base-uri 'none'"
)


def checker() -> str:
    unlisted = pct(json.loads(RESEARCH.read_text(encoding="utf-8"))["headline"]["unlisted"])
    body = """
<section class="tool-hero"><div class="wrap narrow">
  <p class="eyebrow">Free tool · Runs in your browser</p>
  <h1>ads.txt checker</h1>
  <p class="lede">Paste your ads.txt or app-ads.txt and see every line a buyer's crawler would reject or doubt, with the fix for each. Nothing is uploaded: the check runs on this page, and the page is not allowed to connect to anything.</p>
</div></section>
<div class="wrap narrow chk">

<form id="chk-form" class="chk-form" novalidate>
  <div class="chk-row">
    <fieldset class="chk-kind">
      <legend>File</legend>
      <label><input type="radio" name="kind" value="ads.txt" checked> ads.txt</label>
      <label><input type="radio" name="kind" value="app-ads.txt"> app-ads.txt</label>
    </fieldset>
    <div class="chk-host">
      <label for="chk-host">Your domain <span class="muted">(optional)</span></label>
      <input id="chk-host" type="text" inputmode="url" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="yoursite.com">
      <p class="chk-hint muted">Gives you a link to your live file: open it, copy everything and paste it below. Also used for the SUBDOMAIN check.</p>
      <p class="chk-hint"><a id="chk-open" href="#chk-host" target="_blank" rel="noopener noreferrer" hidden>Open your file</a></p>
    </div>
  </div>
  <div id="chk-drop" class="chk-drop">
    <label for="chk-text">File contents</label>
    <textarea id="chk-text" rows="14" spellcheck="false" autocomplete="off" autocapitalize="off" wrap="off" placeholder="ssp.example, 12345, DIRECT, f08c47fec0942fa0"></textarea>
    <input id="chk-file" class="chk-file" type="file" accept=".txt,text/plain">
    <p class="chk-hint muted">Paste the text, drop the file here, or <label class="chk-pick" for="chk-file">choose a file</label>.</p>
  </div>
  <p class="actions chk-actions">
    <button class="btn" type="submit">Check file</button>
    <button class="btn quiet" type="button" id="chk-example">Try an example</button>
    <button class="btn quiet" type="button" id="chk-clear">Clear</button>
  </p>
</form>

<section id="chk-out" class="chk-out" aria-live="polite" tabindex="-1" hidden></section>
<noscript><p class="chk-empty">The checker needs JavaScript. It runs entirely on this page and sends nothing anywhere.</p></noscript>

<section class="section" id="checks"><h2>What it checks</h2>
<ul class="plain">
<li><strong>Every line against ads.txt 1.1.</strong> Three or four fields, a bare domain in field 1 (not a URL), no spaces in the seller ID, DIRECT or RESELLER spelled right, and a 16-character TAG-ID in field 4.</li>
<li><strong>Duplicates and conflicts.</strong> Repeated lines, the same seller marked both DIRECT and RESELLER, and seller IDs that differ only by capital letters.</li>
<li><strong>Variables.</strong> OWNERDOMAIN and MANAGERDOMAIN present, well formed and on a root domain; country codes valid; SUBDOMAIN pointing under your own domain.</li>
<li><strong>The whole file.</strong> Empty files, files with no valid line (often an HTML error page served as ads.txt), a placeholder mixed with real sellers, and text that is not UTF-8.</li>
</ul>
<p>The rules, finding codes and wording are the same as <a href="tools/adstxt-manager.html">adstxt-manager</a>'s, and both give the same results on the same file. Findings marked "Judgement call" are good practice rather than the spec.</p>
</section>

<section class="section" id="not-checked"><h2>What it cannot check</h2>
<p>Whether each seller ID is real. That needs each exchange's sellers.json, and a web page is not allowed to download files from other sites. The <a href="state-of-ads-txt.html">State of ads.txt</a> research found that on the median site, """ + unlisted + """ of lines name a seller ID the exchange does not list, so this second check is worth running:</p>
""" + code(["uvx adstxt-manager check yoursite.com --lines"]) + """
<p>It also fetches the file itself, the way a buyer's crawler does: following redirects, and reading app-ads.txt from the developer domain in the store listing.</p>
</section>

<section class="section" id="privacy"><h2>Privacy</h2>
<ul class="plain">
<li>The file is read and checked by code on this page. It is not uploaded, stored or logged.</li>
<li>The page's content security policy blocks every network connection, so it could not send the file even by mistake.</li>
<li>No cookies, no analytics. The code is open source in <a href="https://github.com/mzayeem17/openads-core-v1/tree/main/site">the site's repository</a>.</li>
</ul>
</section>
</div>
"""
    return page(
        "ads.txt checker: check your ads.txt or app-ads.txt in your browser | OpenAds",
        "Free ads.txt and app-ads.txt checker. Paste your file and see every line buyers would reject, with the fix. Runs in your browser; nothing is uploaded.",
        body,
        "",
        "checker",
        scripts=("psl.js", "adstxt-check.js", "checker.js"),
        head=f'\n<meta http-equiv="Content-Security-Policy" content="{CHECKER_CSP}">',
    )


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "tools").mkdir(parents=True)
    shutil.copytree(ROOT / "assets", OUT / "assets")
    (OUT / "index.html").write_text(home(), encoding="utf-8")
    (OUT / "use-cases.html").write_text(use_cases(), encoding="utf-8")
    (OUT / "install.html").write_text(install(), encoding="utf-8")
    (OUT / "state-of-ads-txt.html").write_text(research(), encoding="utf-8")
    (OUT / "ads-txt-checker.html").write_text(checker(), encoding="utf-8")
    for t in TOOLS:
        (OUT / "tools" / f"{t['slug']}.html").write_text(tool_page(t), encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"Built {5 + len(TOOLS)} pages into {OUT}")


if __name__ == "__main__":
    main()
