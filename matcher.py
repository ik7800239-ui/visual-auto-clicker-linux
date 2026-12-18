"""Screen matching helpers for image template and pixel color targeting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np

try:
    import cv2  # type: ignore
except Exception:  # pragma: no cover - optional acceleration
    cv2 = None


@dataclass(frozen=True)
class MatchResult:
    """Result of searching a captured screen region for a target."""

    found: bool
    x: int = 0
    y: int = 0
    confidence: float = 0.0
    reason: str = ""


def _bgr_to_gray_f64(bgr: np.ndarray) -> np.ndarray:
    """Convert BGR uint8 image to float64 luminance without OpenCV."""
    return (
        0.114 * bgr[:, :, 0].astype(np.float64)
        + 0.587 * bgr[:, :, 1].astype(np.float64)
        + 0.299 * bgr[:, :, 2].astype(np.float64)
    )


def _match_template_numpy(
    screen_bgr: np.ndarray, template_bgr: np.ndarray
) -> Tuple[float, Tuple[int, int]]:
    """Compute exact normalized cross-correlation (TM_CCOEFF_NORMED) using NumPy FFT."""
    screen_gray = _bgr_to_gray_f64(screen_bgr)
    tmpl_gray = _bgr_to_gray_f64(template_bgr)

    sh, sw = screen_gray.shape
    th, tw = tmpl_gray.shape
    out_h = sh - th + 1
    out_w = sw - tw + 1

    tmpl_zm = tmpl_gray - float(np.mean(tmpl_gray))
    t_energy = float(np.sum(tmpl_zm * tmpl_zm))
    if t_energy <= 1e-9:
        return 0.0, (0, 0)

    corr_full = np.fft.irfft2(
        np.fft.rfft2(screen_gray, s=(sh, sw))
        * np.conj(np.fft.rfft2(tmpl_zm, s=(sh, sw))),
        s=(sh, sw),
    )
    corr = corr_full[:out_h, :out_w]

    integral = np.zeros((sh + 1, sw + 1), dtype=np.float64)
    integral[1:, 1:] = np.cumsum(np.cumsum(screen_gray, axis=0), axis=1)

    integral2 = np.zeros((sh + 1, sw + 1), dtype=np.float64)
    integral2[1:, 1:] = np.cumsum(np.cumsum(screen_gray * screen_gray, axis=0), axis=1)

    win_sum = (
        integral[th : th + out_h, tw : tw + out_w]
        - integral[0:out_h, tw : tw + out_w]
        - integral[th : th + out_h, 0:out_w]
        + integral[0:out_h, 0:out_w]
    )
    win_sum2 = (
        integral2[th : th + out_h, tw : tw + out_w]
        - integral2[0:out_h, tw : tw + out_w]
        - integral2[th : th + out_h, 0:out_w]
        + integral2[0:out_h, 0:out_w]
    )

    n = float(th * tw)
    var_w = np.maximum(win_sum2 - (win_sum * win_sum) / n, 0.0)
    denom = np.sqrt(var_w * t_energy)
    ncc = np.where(denom > 1e-6, corr / np.maximum(denom, 1e-6), 0.0)

    flat_idx = int(np.argmax(ncc))
    best_y, best_x = divmod(flat_idx, out_w)
    return float(ncc[best_y, best_x]), (int(best_x), int(best_y))


def find_image_target(
    screen_bgr: np.ndarray,
    template_bgr: np.ndarray,
    threshold: float = 0.90,
    offset_x: int = 0,
    offset_y: int = 0,
) -> MatchResult:
    """Locate a BGR template image inside a BGR screen capture.

    Verifies both normalized shape correlation and BGR color/brightness similarity
    so disabled/differently colored UI elements do not trigger false clicks.
    """
    if screen_bgr.size == 0 or template_bgr.size == 0:
        return MatchResult(found=False, reason="Empty image buffer")

    sh, sw = screen_bgr.shape[:2]
    th, tw = template_bgr.shape[:2]
    if th > sh or tw > sw:
        return MatchResult(
            found=False,
            reason="Target template is larger than the search region",
        )

    # TM_CCOEFF_NORMED divides by template variance; flat patches yield unstable scores.
    if float(np.std(template_bgr)) < 1.0:
        return MatchResult(
            found=False,
            reason="Template has almost no visual detail; use Color mode or a larger box",
        )

    if cv2 is not None:
        result = cv2.matchTemplate(screen_bgr, template_bgr, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(result)
        confidence = float(max_val)
    else:
        confidence, max_loc = _match_template_numpy(screen_bgr, template_bgr)

    if not np.isfinite(confidence):
        return MatchResult(found=False, reason="Non-finite match score")

    if confidence < threshold:
        return MatchResult(found=False, confidence=confidence)

    bx, by = int(max_loc[0]), int(max_loc[1])
    matched_patch = screen_bgr[by : by + th, bx : bx + tw]
    mean_diff = float(
        np.mean(np.abs(matched_patch.astype(np.int16) - template_bgr.astype(np.int16)))
    )
    max_mean_diff = max(14.0, (1.0 - threshold) * 180.0)
    if mean_diff > max_mean_diff:
        return MatchResult(
            found=False,
            confidence=confidence,
            reason=f"Shape matched but color/brightness differed (diff={mean_diff:.1f})",
        )

    center_x = offset_x + bx + tw // 2
    center_y = offset_y + by + th // 2
    return MatchResult(
        found=True,
        x=center_x,
        y=center_y,
        confidence=confidence,
    )


def find_color_target(
    screen_rgb: np.ndarray,
    target_rgb: Tuple[int, int, int],
    tolerance: int = 12,
    anchor_xy: Optional[Tuple[int, int]] = None,
    offset_x: int = 0,
    offset_y: int = 0,
    max_coverage_ratio: float = 0.15,
    cluster_radius: int = 24,
) -> MatchResult:
    """Locate an RGB pixel color inside an RGB screen capture.

    Rejects matches covering more than ``max_coverage_ratio`` of the search area
    to avoid clicking common background colors. When ``anchor_xy`` is provided
    (in global screen coordinates), picks the match nearest to it and returns
    the local cluster centroid around that match.
    """
    if screen_rgb.size == 0:
        return MatchResult(found=False, reason="Empty image buffer")

    target = np.asarray(target_rgb, dtype=np.int16)
    diff = np.abs(screen_rgb.astype(np.int16) - target)
    mask = np.all(diff <= int(tolerance), axis=-1)

    match_count = int(np.count_nonzero(mask))
    if match_count == 0:
        return MatchResult(found=False)

    coverage = match_count / float(mask.size)
    if coverage > max_coverage_ratio:
        return MatchResult(
            found=False,
            reason=(
                f"Color matched {coverage:.0%} of search area (likely background); "
                "lower tolerance or use Region/Image mode"
            ),
        )

    ys, xs = np.nonzero(mask)
    if anchor_xy is not None:
        local_ax = int(anchor_xy[0]) - offset_x
        local_ay = int(anchor_xy[1]) - offset_y
        dist_sq = (xs - local_ax) ** 2 + (ys - local_ay) ** 2
        idx = int(np.argmin(dist_sq))
    else:
        idx = 0

    seed_x = int(xs[idx])
    seed_y = int(ys[idx])

    # Average nearby matching pixels so clicks land inside the target button/icon.
    local_mask = ((xs - seed_x) ** 2 + (ys - seed_y) ** 2) <= (cluster_radius**2)
    cx = int(round(float(np.mean(xs[local_mask]))))
    cy = int(round(float(np.mean(ys[local_mask]))))

    return MatchResult(
        found=True,
        x=offset_x + cx,
        y=offset_y + cy,
        confidence=1.0,
    )
