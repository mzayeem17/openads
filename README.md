# OpenAds

**The home page for OpenAds: free, open-source tools for ad operations, yield and ad troubleshooting.**

Site: https://mzayeem17.github.io/openads/

OpenAds by Zayeem is a family of ten tools. Each one answers with a verdict first, then the evidence, and each has a demo mode that needs no account.

| Tool | What it is for |
| --- | --- |
| [OpenAds GAM](https://github.com/mzayeem17/openads-gam) | Google Ad Manager: revenue drops, trafficking QA, pacing, discrepancies, floors |
| [OpenAds SpringServe](https://github.com/mzayeem17/openads-springserve) | SpringServe video and CTV: demand partners, pods, VAST errors, launch QA |
| [OpenAds Buy Side](https://github.com/mzayeem17/openads-buyside) | Media buyers: supply paths, DSP pacing, stuck deals, Google Ads waste |
| [vast-inspector](https://github.com/mzayeem17/vast-inspector) | Why a video ad will not play |
| [adstxt-manager](https://github.com/mzayeem17/adstxt-manager) | ads.txt and app-ads.txt checks, monitoring and clean-up |
| [schain-validator](https://github.com/mzayeem17/schain-validator) | sellers.json and supply chain validation |
| [ad-debugger-extension](https://github.com/mzayeem17/ad-debugger-extension) | Chrome side panel: why an ad did or did not show on a page |
| [inapp-ad-debugger](https://github.com/mzayeem17/inapp-ad-debugger) | Why ads in a mobile app are not earning |
| [creative-safety-scanner](https://github.com/mzayeem17/creative-safety-scanner) | Run a creative in a sandbox and get a block list |
| [OpenAds core](https://github.com/mzayeem17/openads-core) | The library the products are built on |

## This repository

It holds only the website. The words are in `content.py`, the pages are made by `build.py`, and the styles are in `assets/`.

```bash
python3 build.py        # writes the site to _site/
node serve.mjs          # preview at http://localhost:4180
```

## The ads.txt checker

`ads-txt-checker.html` checks a pasted ads.txt or app-ads.txt in the browser. The rules are a port of [adstxt-manager](https://github.com/mzayeem17/adstxt-manager)'s `parse.py` and `validate.py` (`assets/adstxt-check.js`), and the page's content security policy blocks every network connection, so the file never leaves the browser. sellers.json lookups stay in the command-line tool, because a page cannot fetch other sites' files.

```bash
node tests/checker.test.mjs                                         # must match adstxt-manager exactly
uv run --with adstxt-manager python scripts/make_expected.py        # refresh tests/expected.json from the Python tool
python3 scripts/make_psl.py path/to/public_suffix_list.dat          # refresh assets/psl.js
```

The build uses the Python standard library only. The site uses system fonts, sets no cookies and loads nothing from other servers. Every tool example on it is synthetic. The research page (`research/`) uses public ads.txt and sellers.json files, in aggregate, and names no company.

## License

MIT. © Mohttashim Zayeem Chekan.
