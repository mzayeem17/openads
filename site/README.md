# OpenAds website

**The home page for OpenAds: free, open-source tools for ad operations, yield and ad troubleshooting.** GitHub Pages serves it from `main` (`.github/workflows/pages.yml`) once this repository is public.

OpenAds by Zayeem is a family of ten tools. Each one answers with a verdict first, then the evidence, and each has a demo mode that needs no account.

| Tool | What it is for |
| --- | --- |
| [OpenAds GAM](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/openads-gam) | Google Ad Manager: revenue drops, trafficking QA, pacing, discrepancies, floors |
| [OpenAds SpringServe](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/openads-springserve) | SpringServe video and CTV: demand partners, pods, VAST errors, launch QA |
| [OpenAds Buy Side](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/openads-buyside) | Media buyers: supply paths, DSP pacing, stuck deals, Google Ads waste |
| [vast-inspector](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/vast-inspector) | Why a video ad will not play |
| [adstxt-manager](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/adstxt-manager) | ads.txt and app-ads.txt checks, monitoring and clean-up |
| [schain-validator](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/schain-validator) | sellers.json and supply chain validation |
| [ad-debugger-extension](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/ad-debugger-extension) | Chrome side panel: why an ad did or did not show on a page |
| [inapp-ad-debugger](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/inapp-ad-debugger) | Why ads in a mobile app are not earning |
| [creative-safety-scanner](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/creative-safety-scanner) | Run a creative in a sandbox and get a block list |
| [OpenAds core](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/openads-core) | The library the products are built on |

## How it is made

Run every command below from this folder. The words are in `content.py`, the pages are made by `build.py`, and the styles are in `assets/`.

```bash
python3 build.py        # writes the site to _site/
python3 check_links.py  # every internal link resolves
node serve.mjs          # preview at http://localhost:4180
```

## The ads.txt checker

`ads-txt-checker.html` checks a pasted ads.txt or app-ads.txt in the browser. The rules are a port of [adstxt-manager](https://github.com/mzayeem17/openads-core-v1/tree/main/packages/adstxt-manager)'s `parse.py` and `validate.py` (`assets/adstxt-check.js`), and the page's content security policy blocks every network connection, so the file never leaves the browser. sellers.json lookups stay in the command-line tool, because a page cannot fetch other sites' files.

```bash
node tests/checker.test.mjs                                         # must match adstxt-manager exactly
uv run --package adstxt-manager python scripts/make_expected.py        # refresh tests/expected.json after changing adstxt-manager's rules
python3 scripts/make_psl.py path/to/public_suffix_list.dat          # refresh assets/psl.js
```

The build uses the Python standard library only. The site uses system fonts, sets no cookies and loads nothing from other servers. Every tool example on it is synthetic. The research page (`research/`) uses public ads.txt and sellers.json files, in aggregate, and names no company.

## License

MIT.
