"""CTV and SSAI readiness checks on the ads at the end of the chain."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from vast_inspector.models import Finding, MediaFile, ResolvedAd
from vast_inspector.rules import is_vpaid, mime

STANDARD_LENGTHS = (6, 10, 15, 20, 30, 45, 60, 90, 120)
HLS = {"application/x-mpegurl", "application/vnd.apple.mpegurl"}


@dataclass
class CtvOptions:
    break_seconds: float | None = None
    max_ads: int | None = None
    min_width: int = 1280
    min_height: int = 720
    min_kbps: int = 2000
    ssai: bool = True


def _kbps(mf: MediaFile) -> int | None:
    return mf.bitrate or mf.max_bitrate or mf.min_bitrate


def check_ctv(ads: list[ResolvedAd], opts: CtvOptions | None = None) -> list[Finding]:
    opts = opts or CtvOptions()
    out: list[Finding] = []
    durations: list[float] = []
    ids: list[str] = []
    for ra in ads:
        where = f"hop {ra.hop} Ad {ra.ad.id or ''}".strip()
        linear = ra.ad.linear

        def f(
            sev: str,
            code: str,
            msg: str,
            fix: str | None = None,
            err: int | None = None,
            assumption: bool = False,
            _where: str = where,
        ) -> None:
            out.append(
                Finding(
                    severity=sev,
                    code=code,
                    message=msg,
                    fix=fix,
                    vast_error=err,
                    where=_where,
                    assumption=assumption,
                )
            )

        if linear is None:
            f(
                "warning",
                "ctv-no-linear",
                "No linear video creative: CTV breaks only play linear ads "
                "(VAST 4.4 CTV formats like pause ads need a player that supports them).",
                None,
                200,
            )
            continue
        if linear.duration_s:
            durations.append(linear.duration_s)
            if not any(abs(linear.duration_s - s) <= 0.5 for s in STANDARD_LENGTHS):
                f(
                    "info",
                    "ctv-odd-duration",
                    f"Duration {linear.duration_s:g} s is not a standard spot length "
                    f"({', '.join(map(str, STANDARD_LENGTHS))} s); some SSAI pods only accept standard lengths.",
                    assumption=True,
                )

        files = linear.media_files
        vpaid = [m for m in files if is_vpaid(m)]
        mp4 = [m for m in files if not is_vpaid(m) and mime(m) == "video/mp4"]
        hls = [
            m for m in files if not is_vpaid(m) and (mime(m) in HLS or m.url.lower().split("?")[0].endswith(".m3u8"))
        ]
        playable = mp4 + hls
        if files and not playable:
            if vpaid and len(vpaid) == len(files):
                f(
                    "error",
                    "ctv-vpaid-only",
                    "Only VPAID / JavaScript media: CTV devices and SSAI cannot run it, so the ad will not play.",
                    "Ask the buyer for a video/mp4 (H.264 + AAC) rendition; use SIMID/OMID instead of VPAID.",
                    901,
                )
            else:
                f(
                    "error",
                    "ctv-no-playable",
                    "No video/mp4 or HLS rendition: CTV players and SSAI will find nothing they can play.",
                    "Add a progressive video/mp4 (H.264 + AAC) rendition.",
                    403,
                )
        elif vpaid:
            f(
                "info",
                "ctv-vpaid-ignored",
                f"{len(vpaid)} VPAID media file(s) will be ignored on CTV/SSAI; "
                "an MP4/HLS rendition is present, so the ad can still play.",
            )

        if playable:
            top = max(playable, key=lambda m: (m.width or 0) * (m.height or 0))
            if top.width and top.height:
                if top.width < opts.min_width or top.height < opts.min_height:
                    f(
                        "warning",
                        "ctv-low-resolution",
                        f"Best rendition is {top.width}×{top.height}; TV screens want at least "
                        f"{opts.min_width}×{opts.min_height} (1920×1080 ideally).",
                        "Ask for an HD (1080p) rendition or a mezzanine.",
                        203,
                        assumption=True,
                    )
                ratio = top.width / top.height
                if not 1.70 <= ratio <= 1.82:
                    f(
                        "warning",
                        "ctv-aspect",
                        f"Best rendition is {top.width}×{top.height} (aspect {ratio:.2f}); TV is 16:9 (1.78). "
                        "Expect letterboxing or rejection.",
                        None,
                        203,
                    )
            rates = [r for r in (_kbps(m) for m in mp4) if r]
            if rates and max(rates) < opts.min_kbps:
                f(
                    "warning",
                    "ctv-low-bitrate",
                    f"Highest MP4 bitrate is {max(rates):,} kbps; HD on TV usually needs ≥ {opts.min_kbps:,} kbps.",
                    "Ask for a higher-bitrate rendition or a mezzanine.",
                    None,
                    assumption=True,
                )
            elif mp4 and not rates:
                f(
                    "info",
                    "ctv-no-bitrate",
                    "MP4 renditions do not state a bitrate; quality cannot be checked.",
                )

        if opts.ssai:
            if not linear.mezzanines:
                f(
                    "warning",
                    "ctv-no-mezzanine",
                    "No mezzanine file: SSAI vendors that require one will skip the ad with error 406.",
                    "Add <Mezzanine> (VAST 4.x) or the Mezzanine extension (VAST 2.0/3.x, CTV addendum 2024).",
                    406,
                )
            uaids = [u for u in linear.universal_ad_ids if u.value]
            if not uaids:
                f(
                    "warning",
                    "ctv-no-universaladid",
                    "No UniversalAdId: SSAI cannot cache the transcode, so the ad may be skipped (407) or "
                    "re-transcoded every time, and frequency caps / competitive separation break.",
                    "Add the registered ad ID (Ad-ID, ARPP…) or 'unknown'.",
                )
            elif all(u.value.lower() == "unknown" for u in uaids):
                f(
                    "info",
                    "ctv-universaladid-unknown",
                    "UniversalAdId is 'unknown' (allowed, but no registry ID).",
                )
            for u in uaids:
                if u.value.lower() != "unknown":
                    ids.append(u.value)
            if not uaids and playable:
                ids.append(playable[0].url.split("?")[0])

        if linear.interactive_files:
            f(
                "info",
                "ctv-interactive",
                "Has an InteractiveCreativeFile (e.g. SIMID): runs only on players "
                "that support it; others play the plain video (or report 409).",
            )
        if ra.verifications:
            f(
                "info",
                "ctv-verification",
                f"{len(ra.verifications)} verification script(s) (OMID): many CTV "
                "apps and SSAI cannot execute them and will report 410.",
            )

    dupes = [i for i, n in Counter(ids).items() if n > 1]
    if dupes:
        out.append(
            Finding(
                severity="warning",
                code="pod-duplicate-creative",
                where="pod",
                message=f"The same creative appears {max(Counter(ids).values())}× in this break ({dupes[0][:60]}).",
                fix="Dedupe by UniversalAdId / creative across demand in the pod.",
            )
        )
    if len(ads) > 1 or opts.break_seconds or opts.max_ads:
        total = sum(durations)
        if opts.break_seconds is not None and total > opts.break_seconds + 0.5:
            out.append(
                Finding(
                    severity="error",
                    code="pod-too-long",
                    where="pod",
                    vast_error=202,
                    message=f"Ads add up to {total:g} s but the break is {opts.break_seconds:g} s.",
                    fix="Pass break duration / max ad duration in the request; drop the last ad.",
                )
            )
        if opts.max_ads is not None and len(ads) > opts.max_ads:
            out.append(
                Finding(
                    severity="warning",
                    code="pod-too-many-ads",
                    where="pod",
                    message=f"{len(ads)} ads returned for a break that takes {opts.max_ads}.",
                    fix="Pass the pod size in the request (e.g. [BREAKMAXADS]).",
                )
            )
    return out
