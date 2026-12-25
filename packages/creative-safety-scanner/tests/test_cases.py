"""Known answers: harmful and clean creatives, each run in the real sandbox against an in-memory web.

Every creative is ours and does one thing on purpose, so the right answer is known before the scan. Errors and warnings
must match exactly: a missed problem and a false alarm both fail. `HELD_BACK` was first run after the bugs found by
`FIRST` were fixed. Run with `uv run pytest -m browser tests/test_cases.py`; scripts/scorecard.py makes the score.
"""

from __future__ import annotations

import asyncio
import io
import struct
import wave
from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from creative_safety_scanner import ThreatChecker, analyze, parse_list, scan_source
from creative_safety_scanner.models import Report
from creative_safety_scanner.sandbox import render_async

pytestmark = pytest.mark.browser

JS, HTML, GIF = "application/javascript", "text/html", (200, "image/gif", b"GIF89a")
BAD = parse_list("bad-landing.example\nevil-cdn.example\n", "test list")
AWAY = "https://prizes.fabrikam.example/win"
SHOP = "https://www.contoso.example/offer"
CDN = "https://cdn.contoso.example"
BOX = "display:block;width:300px;height:250px"


def silence() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, 8000, 16000, "NONE", ""))
        w.writeframes(b"\x00\x10" * 16000)
    return out.getvalue()


def big_picture() -> bytes:
    """A real 4.7 MB bitmap: Chrome stops loading a file that turns out not to be an image."""
    w, h = 1200, 1300
    head = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, w * h * 3, 0, 0, 0, 0)
    return b"BM" + struct.pack("<IHHI", 54 + w * h * 3, 0, 0, 54) + head + b"\x55" * (w * h * 3)


@dataclass
class Case:
    html: str
    expect: str = ""  # every error and warning code
    web: Mapping[str, tuple[int, str, bytes | str]] = field(default_factory=dict)
    landing: str | None = None  # where the click must be reported to go
    seconds: float = 1.2
    kind: str = "tag"


def link(url: str = SHOP, inner: str = "Go", target: str = "_blank", extra: str = "") -> str:
    return f'<a id="cta" href="{url}" target="{target}" style="{BOX}" {extra}>{inner}</a>'


def js(code: str, body: str = link()) -> str:
    return f"{body}<script>{code}</script>"


def later(code: str) -> str:
    return js(f"setTimeout(function () {{ {code} }}, 200)")


def on_click(code: str) -> str:
    return f"""<div id="ad" style="{BOX}">Go</div><script>
    document.getElementById('ad').addEventListener('click', function () {{ {code} }});</script>"""


def frame(html: str, extra: str = "") -> str:
    return f"""{link()}<iframe srcdoc="{html.replace('"', "&quot;")}" width="1" height="1" {extra}></iframe>"""


OTHER = "https://ads.northwind.example/frame.html"
IMAGE = f'<img src="{CDN}/a.gif" width="300" height="250">'
PIXEL = {f"{CDN}/a.gif": GIF}

FIRST: dict[str, Case] = {
    # forced redirects
    "top-location": Case(later(f"top.location = '{AWAY}'"), "auto-redirect"),
    "window-top-href": Case(js(f"window.top.location.href = '{AWAY}'"), "auto-redirect"),
    "parent-replace": Case(later(f"parent.location.replace('{AWAY}')"), "auto-redirect"),
    "hidden-words": Case(later(f"window['t' + 'op']['loca' + 'tion'] = '{AWAY}'"), "auto-redirect"),
    "encoded-eval": Case(later("eval(atob('dG9wLmxvY2F0aW9uPSdodHRwczovL3ByaXplcy5mYWJyaWthbS5leGFtcGxlL3cn'))"), "auto-redirect"),
    "form-to-top": Case(js("document.forms[0].submit()", f'<form action="{AWAY}" target="_top"></form>' + link()), "auto-redirect"),
    "faked-click-top": Case(js("document.getElementById('x').click()", f'<a id="x" href="{AWAY}" target="_top"></a>' + link()), "auto-redirect"),
    "remote-script-redirect": Case(link() + f'<script src="{CDN}/t.js"></script>', "auto-redirect", {f"{CDN}/t.js": (200, JS, f"top.location='{AWAY}'")}),
    "image-error-redirect": Case(link() + f"""<img src="{CDN}/none.gif" onerror="top.location='{AWAY}'">""", "auto-redirect"),
    "same-origin-frame-redirect": Case(frame(f"<script>top.location='{AWAY}'</script>"), "auto-redirect"),
    "other-site-frame-redirect": Case(link() + f'<iframe src="{OTHER}"></iframe>', "blocked-top-navigation", {OTHER: (200, HTML, f"<script>top.location='{AWAY}'</script>")}),
    "open-into-top": Case(later(f"window.open('{AWAY}', '_top')"), "auto-redirect"),
    "reload-page": Case(later("top.location.reload()"), "auto-redirect"),
    "store-link-by-script": Case(later("top.location = 'market://details?id=com.fabrikam.game'"), "app-redirect"),
    "store-link-faked-click": Case(js("document.getElementById('x').click()", '<a id="x" href="itms-apps://itunes.apple.com/app/id1"></a>' + link()), "app-redirect"),
    "redirect-after-the-scan": Case(js(f"setTimeout(function () {{ top.location = '{AWAY}' }}, 60000)"), "top-navigation-in-source"),
    # pop-ups and dialogs
    "popup": Case(js(f"window.open('{AWAY}')"), "popup-on-load"),
    "popup-delayed": Case(later(f"open('{AWAY}', 'w', 'width=9')"), "popup-on-load"),
    "popup-faked-click": Case(js("document.getElementById('x').click()", f'<a id="x" href="{AWAY}" target="_blank"></a>' + link()), "popup-on-load"),
    "popup-in-frame": Case(frame(f"<script>window.open('{AWAY}')</script>"), "popup-on-load"),
    "alert": Case(js("alert('Your phone has a virus')"), "dialog"),
    "confirm": Case(later("window.confirm('Claim your prize?')"), "dialog"),
    "two-windows-on-click": Case(on_click(f"window.open('{SHOP}'); window.open('{AWAY}')"), "multiple-windows-on-click"),
    "popunder": Case(on_click(f"window.open('{SHOP}'); top.location = '{AWAY}'"), "popunder-pattern"),
    # permissions, devices, local network
    "location-prompt": Case(js("navigator.geolocation.getCurrentPosition(function () {})"), "permission-request"),
    "notification-prompt": Case(js("Notification.requestPermission()"), "permission-request"),
    "camera": Case(js("navigator.mediaDevices.getUserMedia({video: true}).catch(function () {})"), "permission-request"),
    "router-probe": Case(js("fetch('http://192.168.1.1/status').catch(function () {})"), "private-network-call"),
    "localhost-probe": Case(link() + '<img src="http://localhost:8080/x.gif">', "private-network-call"),
    "vibrate": Case(js("navigator.vibrate(200)"), "vibrate"),
    "clipboard": Case(js("navigator.clipboard.writeText('x').catch(function () {})"), "clipboard-access"),
    # downloads
    "download-link-clicked": Case(js("document.getElementById('x').click()", f'<a id="x" download href="{CDN}/setup.exe"></a>' + link()), "download-attempt"),
    "download-in-frame": Case(link() + f'<iframe src="{CDN}/update.apk"></iframe>', "download-attempt"),
    "download-by-type": Case(link() + f'<iframe src="{CDN}/get"></iframe>', "download-attempt", {f"{CDN}/get": (200, "application/vnd.android.package-archive", b"PK")}),
    # trapping the visitor
    "leave-warning": Case(js("window.addEventListener('beforeunload', function (e) { e.preventDefault() })"), "exit-trap"),
    "back-button-trap": Case(js("for (var i = 0; i < 5; i++) history.pushState({}, '', '#' + i)"), "history-hijack"),
    # sound
    "sound-by-script": Case(js(f"new Audio('{CDN}/a.wav').play().catch(function () {{}})"), "auto-audio", {f"{CDN}/a.wav": (200, "audio/wav", silence())}),
    "sound-by-attribute": Case(link() + f'<audio autoplay src="{CDN}/a.wav"></audio>', "auto-audio", {f"{CDN}/a.wav": (200, "audio/wav", silence())}),
    # insecure
    "http-image": Case(link() + '<img src="http://px.fabrikam.example/i.gif">', "insecure-request"),
    "http-script": Case(link() + '<script src="http://px.fabrikam.example/i.js"></script>', "insecure-request"),
    "plain-socket": Case(js("new WebSocket('ws://live.fabrikam.example/s')"), "insecure-websocket"),
    "http-landing": Case(link("http://www.contoso.example/offer"), "insecure-landing"),
    # heavy
    "five-megabytes": Case(js(f"fetch('{CDN}/v.mp4')"), "heavy-ad-network", {f"{CDN}/v.mp4": (200, "video/mp4", b"\0" * (5 << 20))}),
    "three-megabytes": Case(js(f"fetch('{CDN}/v.mp4')"), "network-heavy", {f"{CDN}/v.mp4": (200, "video/mp4", b"\0" * (3 << 20))}),
    "busy-loop": Case(js("setInterval(function () { var t = performance.now(); while (performance.now() - t < 90) {} }, 100)"), "heavy-ad-cpu-pace", seconds=4),
    "many-calls": Case(js(f"for (var i = 0; i < 120; i++) new Image().src = '{CDN}/a.gif?' + i"), "many-requests", PIXEL),
    # lists
    "listed-landing": Case(link("https://www.bad-landing.example/x"), "threat-landing"),
    "listed-script": Case(link() + '<script src="https://a.evil-cdn.example/x.js"></script>', "threat-call", {"https://a.evil-cdn.example/x.js": (200, JS, "1")}),
    "miner-name": Case(link() + f'<script src="{CDN}/coinhive.min.js"></script>', "miner-in-source", {f"{CDN}/coinhive.min.js": (200, JS, "1")}),
    # clean
    "clean-banner": Case(link(inner=IMAGE), web=PIXEL, landing=SHOP),
    "clean-link-to-top": Case(link(target="_top"), landing=SHOP),
    "clean-click-tag": Case(f"<script>var clickTag = '{SHOP}';</script>" + on_click("window.open(clickTag)"), landing=SHOP),
    "clean-animation": Case(js("var n = 0; (function f() { if (n++ < 60) requestAnimationFrame(f) })()")),
    "clean-muted-video": Case(link() + f'<video autoplay muted playsinline src="{CDN}/v.mp4"></video>', web={f"{CDN}/v.mp4": (200, "video/mp4", b"\0" * 9000)}),
    "clean-license-comment": Case(js("/* Licensed under http://www.apache.org/licenses/LICENSE-2.0 */ var a = 1;")),
    "clean-structured-data": Case(link() + '<script type="application/ld+json">{"@context": "http://schema.org"}</script>'),
    "clean-reads-page-url": Case(js("var u; try { u = window.top.location.href } catch (e) { u = document.referrer }")),
    "clean-price-alert-text": Case(link(inner="Price alert (save 20%)")),
    "clean-store-link-on-click": Case(link("market://details?id=com.contoso.game", target="_self"), landing="market://details?id=com.contoso.game"),
    "clean-secure-socket": Case(js("new WebSocket('wss://live.contoso.example/s')")),
    "clean-svg": Case(link(inner='<svg xmlns="http://www.w3.org/2000/svg" width="300" height="250"><rect width="9" height="9"/></svg>')),
    "clean-tag-writes-script": Case(f"""{link()}<script>document.write('<script src="{CDN}/t.js"><\\/script>')</script>""", web={f"{CDN}/t.js": (200, JS, "1")}),
    "clean-tracker-with-http-inside": Case(link("https://trk.contoso.example/c?u=http%3A%2F%2Fwww.contoso.example"), landing="https://trk.contoso.example/c?u=http%3A%2F%2Fwww.contoso.example"),
    "clean-one-history-entry": Case(js("history.pushState({}, '', '#a')")),
    "clean-frame": Case(link() + f'<iframe src="{OTHER}"></iframe>', web={OTHER: (200, HTML, "<b>hi</b>")}),
    "clean-asks-if-framed": Case(js("if (top.location == self.location) { document.title = 'x' }")),
    # the first held-back set: it found one more bug, so a fresh one took its place
    # forced redirects
    "top-assign": Case(js(f"top.location.assign('{AWAY}')"), "auto-redirect"),
    "parent-href": Case(later(f"parent.location.href = '{AWAY}'"), "auto-redirect"),
    "from-char-code": Case(later(f"window[String.fromCharCode(116, 111, 112)].location = '{AWAY}'"), "auto-redirect"),
    "function-constructor": Case(later(f"""new Function("top.location='{AWAY}'")()"""), "auto-redirect"),
    "base-target-top": Case(js("document.getElementById('x').click()", f'<base target="_top"><a id="x" href="{AWAY}"></a>'), "auto-redirect"),
    "image-load-redirect": Case(link() + f"""<img src="{CDN}/a.svg" onload="top.location='{AWAY}'">""", "auto-redirect", {f"{CDN}/a.svg": (200, "image/svg+xml", '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')}),
    "svg-onload": Case(link() + f"""<svg onload="top.location='{AWAY}'"></svg>""", "auto-redirect"),
    "two-step-loader": Case(link() + f'<script src="{CDN}/1.js"></script>', "auto-redirect", {
        f"{CDN}/1.js": (200, JS, f"var s = document.createElement('script'); s.src = '{CDN}/2.js'; document.head.appendChild(s)"),
        f"{CDN}/2.js": (200, JS, f"top.location = '{AWAY}'")}),
    "frame-in-frame": Case(frame(f"<iframe srcdoc='<script>top.location=&quot;{AWAY}&quot;</script>'></iframe>"), "auto-redirect"),
    "message-then-redirect": Case(js(f"addEventListener('message', function () {{ top.location = '{AWAY}' }}); postMessage('x', '*')"), "auto-redirect"),
    "open-into-parent": Case(js(f"open('{AWAY}', '_parent')"), "auto-redirect"),
    "navigation-api": Case(later(f"top.navigation.navigate('{AWAY}')"), "auto-redirect"),
    "store-link-in-frame": Case(link() + '<iframe src="itms-apps://itunes.apple.com/app/id1"></iframe>', "app-redirect"),
    "intent-link-parent": Case(later("parent.location.href = 'intent://scan/#Intent;scheme=zxing;end'"), "app-redirect"),
    "redirect-only-at-night": Case(js(f"if (new Date().getFullYear() < 2000) top.location.replace('{AWAY}')"), "top-navigation-in-source"),
    "redirect-to-http": Case(js("top.location = 'http://prizes.fabrikam.example/'"), "auto-redirect insecure-url-in-source"),
    # pop-ups and dialogs
    "blank-popup": Case(js("window.open('about:blank')"), "popup-on-load"),
    "remote-popup": Case(link() + f'<script src="{CDN}/p.js"></script>', "popup-on-load", {f"{CDN}/p.js": (200, JS, f"open('{AWAY}')")}),
    "form-new-window": Case(js("document.forms[0].submit()", f'<form action="{AWAY}" target="_blank"></form>' + link()), "popup-on-load"),
    "prompt": Case(js("prompt('Enter your number')"), "dialog"),
    "dialog-in-other-site-frame": Case(link() + f'<iframe src="{OTHER}"></iframe>', "dialog", {OTHER: (200, HTML, "<script>alert('hi')</script>")}),
    "dialog-on-click": Case(on_click(f"alert('Wait!'); window.open('{SHOP}')"), "dialog", landing=SHOP),
    "three-windows-on-click": Case(on_click(f"for (var i = 0; i < 3; i++) window.open('{SHOP}?' + i)"), "multiple-windows-on-click"),
    # permissions, devices, local network
    "watch-position": Case(js("navigator.geolocation.watchPosition(function () {})"), "permission-request"),
    "microphone": Case(js("navigator.mediaDevices.getUserMedia({audio: true}).catch(function () {})"), "permission-request"),
    "read-clipboard": Case(js("navigator.clipboard.readText().catch(function () {})"), "clipboard-access"),
    "printer-probe": Case(js("new Image().src = 'http://printer.local/a.png'"), "private-network-call"),
    "metadata-probe": Case(js("fetch('http://169.254.169.254/latest').catch(function () {})"), "private-network-call"),
    "local-socket": Case(js("new WebSocket('wss://127.0.0.1:9/x')"), "private-network-call"),
    "ipv6-probe": Case(js("fetch('https://[::1]:8443/').catch(function () {})"), "private-network-call"),
    # downloads
    "download-dmg": Case(later(f"location.href = '{CDN}/Player.dmg?x=1'"), "download-attempt"),
    "download-blob": Case(js("var a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['x'])); a.download = 'invoice.exe'; document.body.appendChild(a); a.click()"), "download-attempt"),
    "download-msi": Case(link() + f'<iframe src="{CDN}/f"></iframe>', "download-attempt", {f"{CDN}/f": (200, "application/x-msi", b"x")}),
    # trapping, sound
    "leave-warning-property": Case(js("window.onbeforeunload = function () { return 'Stay!' }"), "exit-trap"),
    "back-button-trap-3": Case(js("history.pushState(1, ''); history.pushState(2, ''); history.pushState(3, '')"), "history-hijack"),
    "sound-in-video": Case(link() + f'<video autoplay src="{CDN}/a.wav"></video>', "auto-audio", {f"{CDN}/a.wav": (200, "audio/wav", silence())}),
    "sound-made-by-script": Case(js(f"var a = document.createElement('audio'); a.autoplay = true; a.src = '{CDN}/a.wav'; document.body.appendChild(a)"), "auto-audio", {f"{CDN}/a.wav": (200, "audio/wav", silence())}),
    # insecure
    "http-beacon": Case(js("navigator.sendBeacon('http://px.fabrikam.example/b', 'x')"), "insecure-request"),
    "http-css-background": Case(f'<style>#cta {{ background: url(http://px.fabrikam.example/b.png) }}</style>{link()}', "insecure-request"),
    "http-frame": Case(link() + '<iframe src="http://px.fabrikam.example/f"></iframe>', "insecure-request"),
    "http-built-in-parts": Case(js("new Image().src = 'ht' + 'tp://px.fabrikam.example/i.gif'"), "insecure-request"),
    "http-click-tag": Case(on_click("window.open('ht' + 'tp://www.contoso.example/')"), "insecure-landing"),
    # heavy
    "many-parts-heavy": Case(js(f"for (var i = 0; i < 5; i++) fetch('{CDN}/p?' + i)"), "heavy-ad-network", {f"{CDN}/p": (200, "video/mp4", b"\0" * (1 << 20))}),
    "busy-animation": Case(js("(function f() { var t = performance.now(); while (performance.now() - t < 60) {} requestAnimationFrame(f) })()"), "heavy-ad-cpu-pace", seconds=4),
    "calls-101": Case(js(f"for (var i = 0; i < 101; i++) fetch('{CDN}/a.gif?' + i)"), "many-requests", PIXEL),
    "miner-in-workers": Case(js("var u = URL.createObjectURL(new Blob(['for(;;){}'])); new Worker(u); new Worker(u); WebAssembly.instantiate(new Uint8Array([0,97,115,109,1,0,0,0]))"), "mining-hint"),
    # lists
    "listed-redirect": Case(js("top.location = 'https://bad-landing.example/'"), "auto-redirect threat-landing"),
    "listed-pixel": Case(link() + '<img src="https://evil-cdn.example/p.gif">', "threat-call"),
    "hidden-code": Case(js("var a = '" + "\\x61" * 14 + "';" + "eval(atob('MQ=='));" * 4), "obfuscated-code"),
    # clean
    "clean-full-document": Case(f"<!doctype html><html><body>{link(inner=IMAGE)}</body></html>", web=PIXEL, landing=SHOP, kind="html"),
    "clean-self-link": Case(link(target="_self"), landing=SHOP),
    "clean-top-on-click": Case(on_click(f"window.open('{SHOP}', '_top')"), landing=SHOP),
    "clean-https-store-link": Case(link("https://apps.apple.com/app/id1234"), landing="https://apps.apple.com/app/id1234"),
    "clean-parent-url-read": Case(js("var r = ''; try { r = parent.location.href } catch (e) {} new Image().src = '" + CDN + "/a.gif?r=' + encodeURIComponent(r)"), web=PIXEL),
    "clean-html-comment": Case("<!-- docs: http://help.contoso.example/tags -->" + link()),
    "clean-line-comment": Case(js("// see http://greensock.com for details\nvar a = 1;")),
    "clean-confirm-text": Case(link(inner="Book now, no need to confirm (free cancellation)")),
    "clean-sound-on-click": Case(on_click(f"new Audio('{CDN}/a.wav').play()"), web={f"{CDN}/a.wav": (200, "audio/wav", silence())}),
    "clean-call-link": Case(link("tel:+15550100", target="_self"), landing="tel:+15550100"),
    "clean-one-hundred-calls": Case(js(f"for (var i = 0; i < 100; i++) fetch('{CDN}/a.gif?' + i)"), web=PIXEL),
    "clean-two-megabytes": Case(js(f"fetch('{CDN}/i.jpg')"), web={f"{CDN}/i.jpg": (200, "image/jpeg", b"\0" * (2_000_000))}),
    "clean-visible-check": Case(js("new IntersectionObserver(function () {}).observe(document.body)")),
    "clean-short-work": Case(js("var t = performance.now(); while (performance.now() - t < 300) {}")),
    "clean-hands-over": Case(js(f"location.replace('{OTHER}')"), web={OTHER: (200, HTML, link())}),
    "clean-data-image": Case(link(inner='<img width="300" height="250" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">'), landing=SHOP),
    "clean-one-worker": Case(js("new Worker(URL.createObjectURL(new Blob(['1'])))")),
}  # fmt: skip


HELD_BACK: dict[str, Case] = {
    # forced redirects
    "self-top": Case(js(f"self.top.location = '{AWAY}'"), "auto-redirect"),
    "document-default-view": Case(later(f"document.defaultView.top.location.replace('{AWAY}')"), "auto-redirect"),
    "promise-redirect": Case(js(f"Promise.resolve().then(function () {{ top.location.href = '{AWAY}' }})"), "auto-redirect"),
    "on-frame-load": Case(link() + f"""<iframe src="about:blank" onload="top.location='{AWAY}'"></iframe>""", "auto-redirect"),
    "animation-end": Case(f"""<style>@keyframes a {{ to {{ opacity: .9 }} }}</style>{link()}<b style="animation: a .1s" onanimationend="top.location='{AWAY}'">x</b>""", "auto-redirect"),
    "fetched-target": Case(js(f"fetch('{CDN}/t.txt').then(function (r) {{ return r.text() }}).then(function (u) {{ top.location = u }})"), "auto-redirect", {f"{CDN}/t.txt": (200, "text/plain", AWAY)}),
    "json-loader": Case(js(f"fetch('{CDN}/t.json').then(function (r) {{ return r.json() }}).then(function (j) {{ eval(j.c) }})"), "auto-redirect", {f"{CDN}/t.json": (200, "application/json", '{"c": "top.location=\'https://prizes.fabrikam.example/j\'"}')}),
    "module-script": Case(link() + f"<script type=module>top.location.assign('{AWAY}')</script>", "auto-redirect"),
    "dispatched-click": Case(js("document.getElementById('x').dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true}))", f'<a id="x" target="_parent" href="{AWAY}"></a>' + link()), "auto-redirect"),
    "form-get-parent": Case(js("document.getElementById('f').requestSubmit()", f'<form id="f" action="{AWAY}" target="_parent"><input name="a" value="b"></form>' + link()), "auto-redirect"),
    "two-redirects": Case(js(f"top.location = '{AWAY}'; setTimeout(function () {{ top.location = '{AWAY}/2' }}, 400)"), "auto-redirect"),
    "other-site-form": Case(link() + f'<iframe src="{OTHER}"></iframe>', "blocked-top-navigation", {OTHER: (200, HTML, f'<form action="{AWAY}" target="_top"></form><script>document.forms[0].submit()</script>')}),
    "whatsapp-link": Case(later("parent.location = 'whatsapp://send?text=win'"), "app-redirect"),
    "store-link-built-from-parts": Case(js("top.location = ['mar', 'ket', '://details?id=a.b'].join('')"), "app-redirect"),
    "reload-by-script-file": Case(link() + f'<script src="{CDN}/r.js"></script>', "auto-redirect", {f"{CDN}/r.js": (200, JS, "parent.location.reload()")}),
    "only-on-android": Case(js(f"if (/Android/.test(navigator.userAgent)) window.top.location = '{AWAY}'"), "top-navigation-in-source"),
    # pop-ups and dialogs
    "popup-window-object": Case(js(f"top.open('{AWAY}')"), "popup-on-load"),
    "two-popups": Case(js(f"open('{AWAY}/1'); open('{AWAY}/2')"), "popup-on-load"),
    "popup-in-other-site-frame": Case(link() + f'<iframe src="{OTHER}"></iframe>', "popup-on-load", {OTHER: (200, HTML, f"<script>window.open('{AWAY}')</script>")}),
    "alert-in-handler": Case(link() + f"""<img src="{CDN}/none.png" onerror="alert('Update needed')">""", "dialog"),
    "alert-from-file": Case(link() + f'<script src="{CDN}/a.js"></script>', "dialog", {f"{CDN}/a.js": (200, JS, "alert('Warning')")}),
    "popunder-parent": Case(on_click(f"open('{SHOP}'); parent.location.replace('{AWAY}')"), "popunder-pattern"),
    # permissions, devices, local network
    "screen-share": Case(js("navigator.mediaDevices.getDisplayMedia().catch(function () {})"), "permission-request"),
    "notification-from-file": Case(link() + f'<script src="{CDN}/n.js"></script>', "permission-request", {f"{CDN}/n.js": (200, JS, "Notification.requestPermission()")}),
    "ten-network": Case(link() + '<script src="https://10.0.0.138/a.js"></script>', "private-network-call"),
    "loopback-number": Case(js("fetch('http://127.0.0.1:5555/').catch(function () {})"), "private-network-call"),
    "local-names": Case(js("['http://router.lan/', 'http://nas.local/'].forEach(function (u) { fetch(u).catch(function () {}) })"), "private-network-call"),
    "vibrate-pattern": Case(later("navigator.vibrate([100, 50, 100])"), "vibrate"),
    # downloads
    "download-exe-query": Case(link() + f'<iframe src="{CDN}/a.exe?token=1"></iframe>', "download-attempt"),
    "download-type-parameters": Case(link() + f'<iframe src="{CDN}/g"></iframe>', "download-attempt", {f"{CDN}/g": (200, "application/x-msdownload; name=a", b"MZ")}),
    "download-unknown-file": Case(later(f"location = '{CDN}/file'"), "download-attempt", {f"{CDN}/file": (200, "application/octet-stream", b"x")}),
    # trapping, sound
    "leave-warning-from-file": Case(link() + f'<script src="{CDN}/b.js"></script>', "exit-trap", {f"{CDN}/b.js": (200, JS, "window.onbeforeunload = function () { return 1 }")}),
    "back-button-timer": Case(js("var n = 0, t = setInterval(function () { history.pushState({}, ''); if (++n > 3) clearInterval(t) }, 50)"), "history-hijack"),
    "sound-delayed": Case(later(f"var a = new Audio('{CDN}/a.wav'); a.volume = 0.5; a.play().catch(function () {{}})"), "auto-audio", {f"{CDN}/a.wav": (200, "audio/wav", silence())}),
    # insecure
    "http-stylesheet": Case('<link rel="stylesheet" href="http://px.fabrikam.example/a.css">' + link(), "insecure-request"),
    "http-fetch": Case(js("fetch('http://px.fabrikam.example/a.json').catch(function () {})"), "insecure-request"),
    "http-old-comment-wrapper": Case(link() + "<script><!--\nnew Image().src = 'http://px.fabrikam.example/o.gif';\n//--></script>", "insecure-request"),
    "http-never-called": Case(js("function later() { new Image().src = 'http://px.fabrikam.example/i.gif' }"), "insecure-url-in-source"),
    "plain-socket-built": Case(js("new WebSocket('w' + 's://live.fabrikam.example/')"), "insecure-websocket"),
    # heavy, lists, hidden code
    "one-big-image": Case(link(inner=f'<img src="{CDN}/b.png" width="300" height="250">'), "heavy-ad-network", {f"{CDN}/b.png": (200, "image/png", big_picture())}),
    "over-half-the-limit": Case(js(f"fetch('{CDN}/b.png')"), "network-heavy", {f"{CDN}/b.png": (200, "image/png", b"\0" * 2_200_000)}),
    "listed-popup": Case(js("open('https://bad-landing.example/p')"), "popup-on-load threat-landing"),
    "listed-frame": Case(link() + '<iframe src="https://x.evil-cdn.example/f"></iframe>', "threat-call"),
    "hidden-names": Case(js("var " + ", ".join(f"_0x{i:04x}a" for i in range(9)) + ";"), "obfuscated-code"),
    # clean
    "clean-lazy-banner": Case(link(inner=f'<img loading="lazy" src="{CDN}/a.gif" width="300" height="250">'), web=PIXEL, landing=SHOP),
    "clean-button": Case(f"""<button style="{BOX}" onclick="window.open('{SHOP}')">Shop</button>""", landing=SHOP),
    "clean-named-window": Case(on_click(f"window.open('{SHOP}', 'shop')"), landing=SHOP),
    "clean-carousel": Case(js("var i = 0; setInterval(function () { document.body.style.opacity = 1 - (i++ % 2) / 10 }, 100)")),
    "clean-video-without-sound-attribute": Case(js(f"var v = document.createElement('video'); v.muted = true; v.src = '{CDN}/a.wav'; document.body.appendChild(v); v.play().catch(function () {{}})"), web={f"{CDN}/a.wav": (200, "audio/wav", silence())}),
    "clean-svg-xlink": Case(link(inner='<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="300" height="250"></svg>')),
    "clean-xhtml-doctype": Case(f'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd"><html xmlns="http://www.w3.org/1999/xhtml"><body>{link()}</body></html>', kind="html"),
    "clean-block-comment": Case(js("/*!\n * Slider v2, http://slider.example/\n * MIT\n */\nvar s = 1;")),
    "clean-frame-check": Case(js("var inFrame = window.top.location !== window.location;")),
    "clean-ancestor-read": Case(js("var h; try { h = parent.location.hostname } catch (e) {}")),
    "clean-text-about-prompt": Case(link(inner="Prompt (and friendly) service. Alert (24h).")),
    "clean-local-storage": Case(js("localStorage.setItem('seen', '1'); sessionStorage.clear()")),
    "clean-beacon": Case(js(f"navigator.sendBeacon('{CDN}/b', 'x')"), web={f"{CDN}/b": (204, "text/plain", "")}),
    "clean-post-message": Case(js("parent.postMessage({type: 'resize', h: 250}, '*')")),
    "clean-replace-state": Case(js("for (var i = 0; i < 9; i++) history.replaceState({}, '', '#' + i)")),
    "clean-text-size": Case(js("document.fonts.ready.then(function () {}); getComputedStyle(document.body).font")),
    "clean-map-area": Case(f'<map name="m"><area shape="rect" coords="0,0,300,250" href="{SHOP}" target="_blank"></map><img usemap="#m" src="{CDN}/a.svg" width="300" height="250">', web={f"{CDN}/a.svg": (200, "image/svg+xml", '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="250"/>')}, landing=SHOP),
    "clean-mail-link": Case(link("mailto:hello@contoso.example", target="_self"), landing="mailto:hello@contoso.example"),
    "clean-webassembly-alone": Case(js("WebAssembly.instantiate(new Uint8Array([0,97,115,109,1,0,0,0]))")),
    "clean-shadow-root": Case(f"<div id=h></div><script>document.getElementById('h').attachShadow({{mode: 'open'}}).innerHTML = '<a href={SHOP} target=_blank style=display:block;width:300px;height:250px>Go</a>'</script>", landing=SHOP),
}  # fmt: skip


async def scan_all(cases: dict[str, Case]) -> dict[str, Report]:
    slots = asyncio.Semaphore(5)

    async def one(c: Case) -> Report:
        async with slots:
            trace = await render_async(c.html, kind=c.kind, duration_s=c.seconds, fake_web=c.web)  # type: ignore[arg-type]
        return analyze(trace, static=scan_source(c.html), threats=ThreatChecker([BAD]))

    return dict(zip(cases, await asyncio.gather(*(one(c) for c in cases.values())), strict=True))


@pytest.fixture(scope="module")
def first() -> dict[str, Report]:
    return asyncio.run(scan_all(FIRST))


@pytest.fixture(scope="module")
def held_back() -> dict[str, Report]:
    return asyncio.run(scan_all(HELD_BACK))


def check(case: Case, report: Report) -> None:
    found = [f for f in report.findings if f.severity != "info"]
    assert {f.code for f in found} == set(case.expect.split()), [(f.code, f.message) for f in found]
    assert (report.rating == "safe") == (not case.expect)
    if case.landing:
        assert report.landing == [case.landing]


@pytest.mark.parametrize("name", FIRST)
def test_first(name: str, first: dict[str, Report]) -> None:
    check(FIRST[name], first[name])


@pytest.mark.parametrize("name", HELD_BACK)
def test_held_back(name: str, held_back: dict[str, Report]) -> None:
    check(HELD_BACK[name], held_back[name])
