"""Build the OpenAds site into ./_site. Standard library only: `python3 build.py`."""

from __future__ import annotations

import shutil
from html import escape as e
from pathlib import Path

from content import FINDER, GH, GROUPS, HERO, LINKEDIN, TOOLS, USE_CASES

ROOT = Path(__file__).parent
OUT = ROOT / "_site"
BY_SLUG = {t["slug"]: t for t in TOOLS}
STATUS = {"fail": "Problem found", "warn": "Needs attention", "ok": "All clear"}
REPOS = GH + "?tab=repositories"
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


def page(title: str, description: str, body: str, root: str, current: str) -> str:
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
<link rel="stylesheet" href="{root}assets/site.css">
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
      <a href="{REPOS}">GitHub</a>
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
      <li><a href="{root}tools/openads-core.html">OpenAds core</a></li>
      <li><a href="{REPOS}">All repositories</a></li>
    </ul></nav>
  </div>
  <div class="wrap foot-base">
    <p>© 2026 Mohttashim Zayeem Chekan. Open source under the MIT license.</p>
    <p>Every example on this site is synthetic. No cookies, no tracking, nothing loaded from other servers.</p>
  </div>
</footer>
<script src="{root}assets/site.js" defer></script>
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
  <p class="section-lede">Ten repositories. Use one, or several together: the platform products call the single-purpose tools when a question needs them.</p>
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
    links = [f'<a class="btn" href="{GH}/{t["slug"]}">{ICON_GH}<span>Open on GitHub</span></a>']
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
<p>The full feature list, every command and the limits are in the <a href="{GH}/{t["slug"]}#readme">README</a>.</p></section>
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
<p>Eight of the tools are on PyPI and run with one line, with nothing to clone:</p>
{code([BY_SLUG[s]["quickstart"][0] for s in ("openads-gam", "openads-springserve", "openads-buyside", "vast-inspector", "adstxt-manager", "schain-validator", "creative-safety-scanner")])}
<p>The in-app debugger and the Chrome extension are cloned from GitHub; their pages have the steps.</p>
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
<div><dt>Google Ad Manager</dt><dd>A service account added to your network as a user, and the network code, in a local <code>.env</code> file. Start with a read-only role. See the <a href="{GH}/openads-gam#readme">OpenAds GAM README</a>.</dd></div>
<div><dt>SpringServe</dt><dd>A read-only API user in a local <code>.env</code> file. The live connector is in beta. See the <a href="{GH}/openads-springserve#readme">OpenAds SpringServe README</a>.</dd></div>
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


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "tools").mkdir(parents=True)
    shutil.copytree(ROOT / "assets", OUT / "assets")
    (OUT / "index.html").write_text(home(), encoding="utf-8")
    (OUT / "use-cases.html").write_text(use_cases(), encoding="utf-8")
    (OUT / "install.html").write_text(install(), encoding="utf-8")
    for t in TOOLS:
        (OUT / "tools" / f"{t['slug']}.html").write_text(tool_page(t), encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"Built {3 + len(TOOLS)} pages into {OUT}")


if __name__ == "__main__":
    main()
