// ads.txt / app-ads.txt checker that runs in the browser. No network calls.
// A port of adstxt-manager's parse.py and validate.py (ads.txt 1.1): same rules, same finding codes,
// same wording. sellers.json cross-checks need the network, so they stay in the command-line tool.
(function (root) {
  "use strict";

  var KNOWN_VARIABLES = ["CONTACT", "SUBDOMAIN", "INVENTORYPARTNERDOMAIN", "OWNERDOMAIN", "MANAGERDOMAIN"];
  var RELATIONSHIPS = ["DIRECT", "RESELLER"];
  var TAG_ID = /^[0-9a-f]{16}$/i;
  var LINE_SPLIT = /\r\n|\r|\n/;
  var LABEL = /^(?!-)[a-z0-9-]{1,63}$/;
  var TYPOS = {
    DIRCT: "DIRECT", DIRECTS: "DIRECT", DIREC: "DIRECT", DRIECT: "DIRECT", DIRECTO: "DIRECT",
    RESELLERS: "RESELLER", RESSELLER: "RESELLER", RESELER: "RESELLER", RESALE: "RESELLER",
    RESELLLER: "RESELLER", REASELLER: "RESELLER", RESELL: "RESELLER", "RESELLER.": "RESELLER"
  };
  var ISO_COUNTRIES = (
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY " +
    "BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK " +
    "FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR " +
    "IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK " +
    "ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM " +
    "PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF " +
    "TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW"
  ).split(" ");
  var ORDER = { error: 0, warning: 1, info: 2 };

  // ---------- domains ----------
  var psl = null;
  function rules() {
    if (!psl) {
      psl = { normal: {}, wild: {}, except: {} };
      String(root.OPENADS_PSL || "").split(" ").forEach(function (r) {
        if (!r) return;
        if (r.charAt(0) === "!") psl.except[r.slice(1)] = true;
        else if (r.slice(0, 2) === "*.") psl.wild[r.slice(2)] = true;
        else psl.normal[r] = true;
      });
    }
    return psl;
  }

  function hostname(target) {
    var t = strip(target);
    var i = t.indexOf("://");
    t = i >= 0 ? t.slice(i + 3) : t.replace(/^\/\//, "");
    t = t.split(/[/?#]/)[0];
    var at = t.lastIndexOf("@");
    if (at >= 0) t = t.slice(at + 1);
    t = t.replace(/:\d*$/, "");
    return t.replace(/\.+$/, "").toLowerCase();
  }

  // Python's idea of whitespace, which differs from JavaScript's (\x1c-\x1f and \x85 yes, \uFEFF no).
  var WS = "\\t\\n\\v\\f\\r \\x1c-\\x1f\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
  var WS_ANY = new RegExp("[" + WS + "]");
  var WS_EDGES = new RegExp("^[" + WS + "]+|[" + WS + "]+$", "g");
  var VARIABLE = new RegExp("^([A-Za-z][A-Za-z0-9_-]*)[" + WS + "]*=[" + WS + "]*([\\s\\S]*)$");
  function strip(s) { return String(s).replace(WS_EDGES, ""); }
  function isPyspace(s) { return WS_ANY.test(s); }

  function isDomain(name) {
    var n = strip(name).replace(/\.+$/, "").toLowerCase();
    if (!n || n.length > 253 || n.indexOf(".") < 0) return false;
    if (/(^|\.)\d+$/.test(n)) return false; // an IP address: no top-level domain is a number
    return n.split(".").every(function (l) { return LABEL.test(l) && l.charAt(l.length - 1) !== "-"; });
  }

  // Public suffix + 1, using the Public Suffix List; null when the host is itself a public suffix.
  function privateSuffix(h) {
    var labels = h.split(".");
    if (labels.some(function (l) { return !l; })) return null;
    var p = rules();
    var suffixLen = 1; // the default rule "*"
    for (var i = 0; i < labels.length; i++) {
      var name = labels.slice(i).join(".");
      var n = labels.length - i;
      if (p.except[name]) { suffixLen = n - 1; break; }
      if (p.normal[name] && n > suffixLen) suffixLen = n;
      if (i > 0 && p.wild[name] && n + 1 > suffixLen) suffixLen = n + 1;
    }
    if (labels.length <= suffixLen) return null;
    return labels.slice(labels.length - suffixLen - 1).join(".");
  }

  function rootDomain(host) {
    var h = hostname(host);
    return privateSuffix(h) || h;
  }
  function isRoot(host) { return rootDomain(host) === hostname(host); }
  function isUnder(host, rootName) {
    var h = hostname(host), r = hostname(rootName);
    return h === r || h.slice(-(r.length + 1)) === "." + r;
  }

  // ---------- parse ----------
  function F(sev, code, msg, line, fix, assumption) {
    return { severity: sev, code: code, message: msg, line: line == null ? null : line, fix: fix || null, assumption: !!assumption };
  }

  // Python repr() of a short string, so messages read the same as the command-line tool's.
  function q(s) {
    s = String(s);
    var quote = s.indexOf("'") >= 0 && s.indexOf('"') < 0 ? '"' : "'";
    var body = s.replace(/\\/g, "\\\\");
    if (quote === "'") body = body.replace(/'/g, "\\'");
    body = body.replace(/[\p{C}\p{Z}]/gu, function (c) {
      if (c === " ") return c;
      if (c === "\t") return "\\t";
      if (c === "\n") return "\\n";
      if (c === "\r") return "\\r";
      var cp = c.codePointAt(0), h = cp.toString(16);
      if (cp < 0x100) return "\\x" + ("0" + h).slice(-2);
      if (cp < 0x10000) return "\\u" + ("000" + h).slice(-4);
      return "\\U" + ("0000000" + h).slice(-8);
    });
    return quote + body + quote;
  }

  function decode(data) {
    if (typeof data === "string") return { text: data.replace(/^﻿+/, ""), findings: [] };
    var bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
    try {
      return { text: new TextDecoder("utf-8", { fatal: true, ignoreBOM: false }).decode(bytes), findings: [] };
    } catch (err) {
      var s = "";
      for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
      return {
        text: s,
        findings: [F("warning", "not-utf8", "File is not valid UTF-8; read as Latin-1.", null,
          "Save the file as UTF-8 and serve it with 'Content-Type: text/plain; charset=utf-8'.")]
      };
    }
  }

  function parse(data, kind) {
    var d = decode(data);
    var findings = d.findings;
    var doc = { kind: kind || "ads.txt", records: [], variables: [], findings: findings, lines: 0, comment_lines: 0, text: d.text };
    var lines = d.text.split(LINE_SPLIT);
    if (lines.length && lines[lines.length - 1] === "") lines.pop();
    doc.lines = lines.length;
    for (var i = 0; i < lines.length; i++) {
      var n = i + 1, raw = lines[i];
      var content = strip(raw.split("#")[0]);
      if (!content) {
        if (strip(raw)) doc.comment_lines += 1;
        continue;
      }
      if (content.indexOf("\x00") >= 0) {
        findings.push(F("error", "binary-content", "Line contains NUL bytes (binary data, not text).", n));
        continue;
      }
      var m = VARIABLE.exec(content);
      if (m && content.split("=")[0].indexOf(",") < 0) {
        variable(doc, findings, n, raw, m[1], m[2]);
        continue;
      }
      record(doc, findings, n, raw, content);
    }
    return doc;
  }

  function variable(doc, findings, n, raw, name, value) {
    var key = name.toUpperCase();
    value = strip(value.split(";")[0]);
    doc.variables.push({ line: n, name: key, value: value, raw: raw });
    if (KNOWN_VARIABLES.indexOf(key) < 0) {
      findings.push(F("info", "unknown-variable", "Unknown variable " + q(name) + "; consumers will ignore it.", n,
        "Supported: " + KNOWN_VARIABLES.join(", ") + "."));
      return;
    }
    if (!value) {
      findings.push(F("warning", "empty-variable", key + " has no value.", n));
      return;
    }
    if ((key === "SUBDOMAIN" || key === "INVENTORYPARTNERDOMAIN" || key === "OWNERDOMAIN") && !isDomain(value)) {
      findings.push(F("error", "bad-variable-domain", key + "=" + q(value) + " is not a domain name.", n,
        "Use a bare domain such as example.com: no scheme, path or spaces."));
    } else if (key === "MANAGERDOMAIN") {
      var parts = value.split(",").map(function (p) { return strip(p); });
      if (!isDomain(parts[0])) {
        findings.push(F("error", "bad-managerdomain", "MANAGERDOMAIN domain " + q(parts[0]) + " is not a domain name.", n,
          "Syntax: MANAGERDOMAIN=<PSL+1 domain>[, <ISO country code>]"));
      }
      if (parts.length > 2) {
        findings.push(F("error", "bad-managerdomain", "MANAGERDOMAIN takes one domain and at most one country code.", n));
      } else if (parts.length === 2 && parts[1] && ISO_COUNTRIES.indexOf(parts[1].toUpperCase()) < 0) {
        findings.push(F("error", "bad-managerdomain-country", q(parts[1]) + " is not an ISO 3166-1 alpha-2 country code.", n,
          "Use a two-letter code such as US, GB or FR, or leave it out for global."));
      }
    }
  }

  function record(doc, findings, n, raw, content) {
    var semi = content.indexOf(";");
    var body = semi >= 0 ? content.slice(0, semi) : content;
    var ext = semi >= 0 ? content.slice(semi + 1) : "";
    var fields = body.split(",").map(function (f) { return strip(f); });
    if (fields.length < 3) {
      if (content.indexOf("=") >= 0) {
        findings.push(F("error", "bad-variable", "Not a valid variable line: " + q(content.slice(0, 60)) + ".", n,
          "Variables are NAME=value with no comma before the '='."));
      } else {
        findings.push(F("error", "too-few-fields", "Expected 3 or 4 comma-separated fields, found " + fields.length + ": " +
          q(content.slice(0, 60)) + ".", n, "Format: <ad system domain>, <account id>, <DIRECT|RESELLER>[, <cert id>]"));
      }
      return;
    }
    if (fields.length > 4) {
      findings.push(F("warning", "too-many-fields", fields.length + " fields; only 4 are defined. Strict crawlers drop this line.", n,
        "Put extension data after a ';' instead of extra commas."));
    }
    var domain = fields[0], account = fields[1], rel = fields[2].toUpperCase();
    var cert = fields.length > 3 && fields[3] ? fields[3] : null;
    var ok = true;
    if (!domain) {
      findings.push(F("error", "missing-domain", "Field #1 (ad system domain) is empty.", n));
      ok = false;
    } else if (domain.indexOf("://") >= 0 || domain.indexOf("/") >= 0) {
      findings.push(F("error", "domain-is-url", "Field #1 must be a bare domain, not a URL: " + q(domain) + ".", n,
        "Remove the scheme and path, e.g. 'ssp.example'."));
      ok = false;
    } else if (isPyspace(domain) || !isDomain(domain)) {
      findings.push(F("error", "bad-domain", "Field #1 " + q(domain) + " is not a valid domain name.", n));
      ok = false;
    }
    if (!account) {
      findings.push(F("error", "missing-account-id", "Field #2 (account / seller ID) is empty.", n));
      ok = false;
    } else if (isPyspace(account)) {
      findings.push(F("error", "account-id-whitespace", "Account ID " + q(account) + " contains whitespace.", n,
        "URL-encode spaces in the account ID, or fix the copy-paste."));
      ok = false;
    }
    if (RELATIONSHIPS.indexOf(rel) < 0) {
      var hint = TYPOS[rel];
      findings.push(F("error", "bad-relationship", "Field #3 must be DIRECT or RESELLER, found " + q(fields[2]) + ".", n,
        hint ? "Did you mean " + hint + "?" : "Use DIRECT or RESELLER."));
      ok = false;
    }
    if (cert && !TAG_ID.test(cert) && domain.toLowerCase() !== "placeholder.example.com") {
      findings.push(F("warning", "bad-cert-id", "Field #4 " + q(cert) + " does not look like a TAG ID (16 hex characters).", n,
        "Use the exchange's TAG-ID or leave field #4 empty.", true));
    }
    if (ok) {
      doc.records.push({ line: n, domain: domain.toLowerCase(), account_id: account, relationship: rel, cert_id: cert,
        extension: strip(ext) || null, raw: raw });
    }
  }

  // ---------- validate ----------
  function isPlaceholder(r) { return r.domain.toLowerCase() === "placeholder.example.com"; }
  function realRecords(doc) { return doc.records.filter(function (r) { return !isPlaceholder(r); }); }
  function recText(r) {
    var parts = [r.domain.toLowerCase(), r.account_id, r.relationship];
    if (r.cert_id) parts.push(r.cert_id);
    var out = parts.join(", ");
    return r.extension ? out + ";" + r.extension : out;
  }

  function validate(doc, host) {
    var out = [];
    if (!doc.records.length) {
      if (doc.findings.some(function (f) { return f.severity === "error" && f.line; })) {
        out.push(F("error", "no-valid-records", "No valid records: every data line is malformed, so buyers will treat the file as empty."));
      } else if (!doc.variables.length) {
        out.push(F("error", "empty-file", "The file has no records. Empty files are deprecated (ads.txt 1.0.2 §3.2.1) and read as " +
          "an error page by many crawlers.", null, "To authorise nobody, use: placeholder.example.com, placeholder, DIRECT, placeholder"));
      } else {
        out.push(F("warning", "no-records", "Only variables, no records: no seller is authorised.", null,
          "Add your sellers, or the placeholder line if you authorise nobody."));
      }
    }
    duplicates(doc, out);
    if (doc.records.length && doc.records.every(isPlaceholder)) {
      out.push(F("info", "placeholder-only", "Placeholder record only: no seller is authorised."));
    } else if (doc.records.some(isPlaceholder)) {
      var p = doc.records.filter(isPlaceholder)[0];
      out.push(F("warning", "placeholder-with-records",
        "The placeholder record is mixed with real records; it only belongs in otherwise empty files.", p.line, "Remove the placeholder line."));
    }
    variables(doc, host, out);
    var real = realRecords(doc);
    if (real.length && !real.some(function (r) { return r.relationship === "DIRECT"; })) {
      out.push(F("info", "no-direct", "No DIRECT lines: every authorised seller is a reseller.", null, null, true));
    }
    return out;
  }

  function duplicates(doc, out) {
    var seen = new Map();      // domain \x1f account \x1f rel -> first line
    var byLower = new Map();   // domain \x1f rel \x1f lower(account) -> [[account, first line], ...] in order seen
    var rels = new Map();      // domain \x1f account -> { rel: first line }
    var relOrder = [];
    doc.records.forEach(function (r) {
      var key = r.domain + "\x1f" + r.account_id + "\x1f" + r.relationship;
      if (seen.has(key)) {
        out.push(F("warning", "duplicate-line", "Duplicate of line " + seen.get(key) + ": " + recText(r) + ".", r.line, "Remove the repeated line."));
      } else {
        seen.set(key, r.line);
        var lk = r.domain + "\x1f" + r.relationship + "\x1f" + r.account_id.toLowerCase();
        if (!byLower.has(lk)) byLower.set(lk, []);
        byLower.get(lk).push([r.account_id, r.line]);
      }
      var rk = r.domain + "\x1f" + r.account_id;
      if (!rels.has(rk)) { rels.set(rk, {}); relOrder.push(rk); }
      var byRel = rels.get(rk);
      if (!(r.relationship in byRel)) byRel[r.relationship] = r.line;
      var variants = byLower.get(r.domain + "\x1f" + r.relationship + "\x1f" + r.account_id.toLowerCase()) || [];
      for (var i = 0; i < variants.length; i++) {
        if (variants[i][0] !== r.account_id && variants[i][1] < r.line) {
          out.push(F("info", "case-variant-id", "Account ID " + q(r.account_id) + " differs from line " + variants[i][1] +
            " only by case; IDs are case-sensitive at most exchanges.", r.line, null, true));
          break;
        }
      }
    });
    relOrder.forEach(function (rk) {
      var byRel = rels.get(rk);
      var ls = Object.keys(byRel).map(function (k) { return byRel[k]; });
      if (ls.length > 1) {
        var parts = rk.split("\x1f");
        ls.sort(function (a, b) { return a - b; });
        out.push(F("warning", "conflicting-relationship", parts[0] + ", " + parts[1] + " is listed as both DIRECT and RESELLER (lines " +
          ls.join(", ") + ").", ls[ls.length - 1], "Keep the one that matches the account's seller_type in the exchange's sellers.json."));
      }
    });
  }

  function variables(doc, host, out) {
    var owners = doc.variables.filter(function (v) { return v.name === "OWNERDOMAIN"; });
    if (owners.length > 1) {
      out.push(F("warning", "multiple-ownerdomain", owners.length + " OWNERDOMAIN lines; only the first (" + owners[0].value + ") is used.",
        owners[1].line, "Keep a single OWNERDOMAIN."));
    }
    if (owners.length && owners[0].value && !isRoot(owners[0].value)) {
      out.push(F("warning", "ownerdomain-not-root", "OWNERDOMAIN " + owners[0].value + " is not a root domain (public suffix + 1).",
        owners[0].line, "Use " + rootDomain(owners[0].value) + "."));
    }
    if (!owners.length && realRecords(doc).length) {
      out.push(F("info", "no-ownerdomain", "No OWNERDOMAIN. ads.txt 1.1 recommends it even when it equals this domain; buyers match it " +
        "to sellers.json and schain.", null, "Add OWNERDOMAIN=<your company's root domain>."));
    }
    var countries = {};
    doc.variables.filter(function (v) { return v.name === "MANAGERDOMAIN"; }).forEach(function (v) {
      var parts = v.value.split(",").map(function (p) { return strip(p); });
      var cc = parts.length > 1 && parts[1] ? parts[1].toUpperCase() : "global";
      if (Object.prototype.hasOwnProperty.call(countries, cc)) {
        out.push(F("warning", "duplicate-managerdomain", "More than one MANAGERDOMAIN for " + cc + " (lines " + countries[cc] + " and " + v.line + ").",
          v.line, "Declare one manager per country, plus at most one global."));
      }
      countries[cc] = v.line;
      if (parts.length && parts[0] && !isRoot(parts[0])) {
        out.push(F("warning", "managerdomain-not-root", "MANAGERDOMAIN " + parts[0] + " is not a root domain (public suffix + 1).", v.line));
      }
    });
    doc.variables.forEach(function (v) {
      if (v.name !== "SUBDOMAIN" || !v.value) return;
      if (doc.kind === "app-ads.txt") {
        out.push(F("info", "subdomain-in-app-ads", "SUBDOMAIN is unused in app-ads.txt and ignored by crawlers.", v.line));
        return;
      }
      if (host) {
        var r = rootDomain(host);
        if (!isRoot(host)) {
          out.push(F("warning", "subdomain-from-subdomain", "Only the root domain's ads.txt may declare SUBDOMAIN; crawlers ignore it here.", v.line));
        } else if (!isUnder(v.value, r) || hostname(v.value) === r) {
          out.push(F("error", "subdomain-outside-root", "SUBDOMAIN=" + v.value + " is not a subdomain of " + r + ".", v.line));
        }
      }
    });
  }

  // ---------- report ----------
  function check(data, opts) {
    opts = opts || {};
    var doc = parse(data, opts.kind || "ads.txt");
    var host = opts.host ? hostname(opts.host) : null;
    var findings = doc.findings.concat(validate(doc, host || null));
    findings = findings.map(function (f, i) { return [f, i]; }).sort(function (a, b) {
      return (ORDER[a[0].severity] - ORDER[b[0].severity]) || ((a[0].line || 0) - (b[0].line || 0)) || (a[1] - b[1]);
    }).map(function (x) { return x[0]; });
    var real = realRecords(doc);
    var exchanges = {};
    real.forEach(function (r) { exchanges[r.domain] = (exchanges[r.domain] || 0) + 1; });
    var vars = {};
    doc.variables.forEach(function (v) { (vars[v.name] = vars[v.name] || []).push(v.value); });
    var report = {
      kind: doc.kind, host: host, lines: doc.lines, comment_lines: doc.comment_lines,
      records: real.length,
      direct: real.filter(function (r) { return r.relationship === "DIRECT"; }).length,
      reseller: real.filter(function (r) { return r.relationship === "RESELLER"; }).length,
      exchanges: Object.keys(exchanges).length,
      by_exchange: exchanges,
      variables: vars,
      findings: findings,
      file: doc
    };
    var v = verdict(report);
    report.verdict = v[0];
    report.ok = v[1];
    report.status = count(report, "error") ? "fail" : count(report, "warning") ? "warn" : "ok";
    return report;
  }

  function count(r, sev) { return r.findings.filter(function (f) { return f.severity === sev; }).length; }

  function verdict(r) {
    var errors = count(r, "error"), warnings = count(r, "warning");
    var shape = r.records + " authorised line(s) (" + r.direct + " DIRECT, " + r.reseller + " RESELLER) across " + r.exchanges + " exchange(s)";
    var top = r.findings.filter(function (f) { return f.severity === "error" || f.severity === "warning"; })[0];
    if (errors) return ["Invalid: " + errors + " error(s), " + warnings + " warning(s). First: " + (top ? top.message : "") + " " + shape + ".", false];
    if (warnings) return ["Valid with " + warnings + " warning(s). Top one: " + (top ? top.message : "") + " " + shape + ".", true];
    if (r.records === 0 && r.file.records.some(isPlaceholder)) {
      return ["Looks good: placeholder file, so no seller is authorised for this " + (r.kind === "app-ads.txt" ? "app" : "site") + ".", true];
    }
    return ["Looks good: " + shape + ".", true];
  }

  root.AdsTxtCheck = {
    check: check, parse: parse, validate: validate, hostname: hostname, isDomain: isDomain,
    rootDomain: rootDomain, isRoot: isRoot, count: count
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
