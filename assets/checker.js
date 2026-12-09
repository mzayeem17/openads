// The ads.txt checker page. Everything happens in this tab: the file is never sent anywhere.
(function () {
  "use strict";
  var C = window.AdsTxtCheck;
  var form = document.getElementById("chk-form");
  if (!C || !form) return;

  var $ = function (id) { return document.getElementById(id); };
  var text = $("chk-text"), host = $("chk-host"), open = $("chk-open"), fileIn = $("chk-file");
  var out = $("chk-out"), drop = $("chk-drop"), example = $("chk-example"), clear = $("chk-clear");
  var SHOW = 200;
  var EXAMPLE = [
    "# ads.txt for acme-news.example (a made-up site, with planted problems)",
    "OWNERDOMAIN=acme-news.example",
    "MANAGERDOMAIN=northwind-media.example",
    "CONTACT=adops@acme-news.example",
    "",
    "ssp-one.example, pub-1001, DIRECT, f08c47fec0942fa0",
    "ssp-one.example, pub-1001, DIRECT, f08c47fec0942fa0",
    "ssp-two.example, 5521, RESELLER",
    "ssp-two.example, 5521, DIRECT",
    "https://ssp-three.example, 77, DIRECT",
    "ssp-four.example, 9001, RESELER",
    "ssp-five.example, AbC-1, RESELLER",
    "ssp-five.example, abc-1, RESELLER",
    "ssp-six.example, 42 1, DIRECT",
    "ssp-seven.example, 8, DIRECT, not-a-tag",
    "ssp-eight.example",
    ""
  ].join("\n");
  var LABEL = { error: "Error", warning: "Warning", info: "Note" };
  var STATUS = { fail: "Problem found", warn: "Needs attention", ok: "All clear" };
  var bytes = null; // the file as read from disk, until the text is edited

  function kind() { return form.querySelector('input[name="kind"]:checked').value; }

  function el(tag, cls, txt) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (txt != null) n.textContent = txt;
    return n;
  }

  function updateOpen() {
    var h = C.hostname(host.value);
    var ok = C.isDomain(h);
    open.hidden = !ok;
    if (ok) {
      var url = "https://" + h + "/" + kind();
      open.href = url;
      open.textContent = "Open " + h + "/" + kind();
    }
  }

  function plural(n, one, many) { return n.toLocaleString("en") + " " + (n === 1 ? one : many); }

  function render(r) {
    out.textContent = "";
    var errors = C.count(r, "error"), warnings = C.count(r, "warning"), notes = C.count(r, "info");

    var v = el("article", "verdict " + r.status);
    var st = el("p", "status");
    st.appendChild(el("span", "dot")).setAttribute("aria-hidden", "true");
    st.appendChild(document.createTextNode(STATUS[r.status]));
    v.appendChild(st);
    v.appendChild(el("p", "said", r.verdict));
    v.appendChild(el("p", "from", "Checked in your browser against ads.txt 1.1" + (r.host ? ", as served from " + r.host : "") +
      ". Seller IDs were not looked up in sellers.json."));
    out.appendChild(v);

    var kpis = el("div", "kpis chk-kpis");
    [["Lines", r.lines], ["Authorised sellers", r.records], ["DIRECT", r.direct], ["RESELLER", r.reseller], ["Exchanges", r.exchanges]]
      .forEach(function (k) {
        var d = el("div", "kpi");
        d.appendChild(el("p", "kpi-l", k[0]));
        d.appendChild(el("p", "kpi-v", k[1].toLocaleString("en")));
        kpis.appendChild(d);
      });
    out.appendChild(kpis);

    var head = el("div", "chk-head");
    head.appendChild(el("h2", null, r.findings.length ? "What to fix" : "Nothing to fix"));
    var counts = el("p", "chk-counts", plural(errors, "error", "errors") + " · " + plural(warnings, "warning", "warnings") + " · " + plural(notes, "note", "notes"));
    head.appendChild(counts);
    if (r.findings.length) {
      var copy = el("button", "btn quiet chk-copy", "Copy as text");
      copy.type = "button";
      copy.addEventListener("click", function () { copyReport(r, copy); });
      if (navigator.clipboard) head.appendChild(copy);
    }
    out.appendChild(head);
    if (!r.findings.length) {
      out.appendChild(el("p", "muted", "Every line parses, with no duplicates, conflicts or variable problems."));
    }

    var lines = r.file.text.split(/\r\n|\r|\n/);
    var list = el("ol", "chk-list");
    function add(from, to) {
      r.findings.slice(from, to).forEach(function (f) {
        var li = el("li", "chk-f " + f.severity);
        var top = el("p", "chk-f-top");
        top.appendChild(el("span", "chk-sev", LABEL[f.severity]));
        top.appendChild(el("span", "chk-where", f.line ? "Line " + f.line.toLocaleString("en") : "Whole file"));
        if (f.assumption) top.appendChild(el("span", "chk-judge", "Judgement call"));
        top.appendChild(el("code", "chk-code", f.code));
        li.appendChild(top);
        li.appendChild(el("p", "chk-msg", f.message));
        if (f.line && lines[f.line - 1] != null && lines[f.line - 1].trim()) {
          li.appendChild(el("pre", "chk-line")).appendChild(el("code", null, lines[f.line - 1].slice(0, 300)));
        }
        if (f.fix) {
          var fx = el("p", "chk-fix");
          fx.appendChild(el("strong", null, "Fix: "));
          fx.appendChild(document.createTextNode(f.fix));
          li.appendChild(fx);
        }
        list.appendChild(li);
      });
    }
    add(0, SHOW);
    out.appendChild(list);
    if (r.findings.length > SHOW) {
      var more = el("button", "btn quiet chk-more", "Show all " + r.findings.length.toLocaleString("en") + " findings");
      more.type = "button";
      more.addEventListener("click", function () { add(SHOW, r.findings.length); more.remove(); });
      out.appendChild(more);
    }

    var nx = el("div", "chk-next");
    nx.appendChild(el("h2", null, "Next: check every seller ID"));
    nx.appendChild(el("p", null, "A line can be perfectly formed and still be ignored by buyers if the exchange's sellers.json does not list that seller ID, or lists it with the other relationship. That check means downloading each exchange's sellers.json, which a web page cannot do for you. The free command-line tool does it:"));
    var code = el("div", "code");
    code.appendChild(el("pre")).appendChild(el("code", null, "uvx adstxt-manager check " + (r.host || "yoursite.com") + (r.kind === "app-ads.txt" ? " --app" : "") + " --lines"));
    nx.appendChild(code);
    out.appendChild(nx);
    out.hidden = false;
  }

  function reportText(r) {
    var rows = ["ads.txt check (OpenAds, in-browser, syntax only)", r.verdict, ""];
    r.findings.forEach(function (f) {
      rows.push((LABEL[f.severity] + "      ").slice(0, 8) + (f.line ? "line " + f.line : "file") + "  " + f.message + (f.fix ? "  Fix: " + f.fix : ""));
    });
    return rows.join("\n");
  }

  function copyReport(r, btn) {
    navigator.clipboard.writeText(reportText(r)).then(function () {
      btn.textContent = "Copied";
      setTimeout(function () { btn.textContent = "Copy as text"; }, 1600);
    });
  }

  function run() {
    var data = bytes || text.value;
    if (!bytes && !text.value.trim() && !text.value.length) {
      out.hidden = false;
      out.textContent = "";
      out.appendChild(el("p", "chk-empty", "Paste the contents of your ads.txt or app-ads.txt first, or choose the file."));
      return;
    }
    render(C.check(data, { kind: kind(), host: host.value.trim() || null }));
    out.focus({ preventScroll: true });
    out.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }

  function loadFile(f) {
    if (!f) return;
    if (f.size > 20 * 1024 * 1024) {
      out.hidden = false;
      out.textContent = "";
      out.appendChild(el("p", "chk-empty", "That file is over 20 MB, which is not an ads.txt file a crawler would read."));
      return;
    }
    if (!host.value.trim()) {
      var m = /^(app-)?ads\.txt$/i.exec(f.name);
      if (m) form.querySelector('input[value="' + (m[1] ? "app-ads.txt" : "ads.txt") + '"]').checked = true;
    }
    var rd = new FileReader();
    rd.onload = function () {
      bytes = new Uint8Array(rd.result);
      text.value = C.parse(bytes).text;
      run();
    };
    rd.readAsArrayBuffer(f);
  }

  form.addEventListener("submit", function (ev) { ev.preventDefault(); run(); });
  text.addEventListener("input", function () { bytes = null; });
  host.addEventListener("input", updateOpen);
  form.querySelectorAll('input[name="kind"]').forEach(function (i) { i.addEventListener("change", updateOpen); });
  fileIn.addEventListener("change", function () { loadFile(fileIn.files[0]); fileIn.value = ""; });
  example.addEventListener("click", function () {
    bytes = null;
    text.value = EXAMPLE;
    host.value = "acme-news.example";
    form.querySelector('input[value="ads.txt"]').checked = true;
    updateOpen();
    run();
  });
  clear.addEventListener("click", function () {
    bytes = null;
    text.value = "";
    out.hidden = true;
    out.textContent = "";
    text.focus();
  });
  ["dragenter", "dragover"].forEach(function (t) {
    drop.addEventListener(t, function (ev) { ev.preventDefault(); drop.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (t) {
    drop.addEventListener(t, function () { drop.classList.remove("over"); });
  });
  drop.addEventListener("drop", function (ev) {
    ev.preventDefault();
    if (ev.dataTransfer.files.length) loadFile(ev.dataTransfer.files[0]);
    else if (ev.dataTransfer.getData("text")) { bytes = null; text.value = ev.dataTransfer.getData("text"); }
  });
  updateOpen();
})();
