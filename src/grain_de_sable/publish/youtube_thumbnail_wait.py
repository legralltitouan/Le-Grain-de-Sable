"""P1 — Attente de processingStatus YouTube avant thumbnails.set.

Utilisation dans src/grain_de_sable/publish/youtube_client.py :
    from youtube_thumbnail_wait import wait_for_processing_then_set_thumbnail
    ok, mode = wait_for_processing_then_set_thumbnail(youtube, video_id, thumb_path)

Si le token OAuth n'a pas encore le scope `youtube.readonly`, la requete
`videos().list(part="processingDetails,status")` renvoie 403 : la fonction
bascule proprement sur un delai de grace configurable puis tente `thumbnails.set`.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any


def wait_for_video_processing(
    youtube: Any,
    video_id: str,
    *,
    timeout_s: float = 180.0,
    initial_delay_s: float = 5.0,
    max_delay_s: float = 20.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
) -> tuple[bool, str]:
    """Attend `processingStatus == 'succeeded'` avant l'upload de la miniature.

    Retourne (ready, status_detail).
    """
    start = clock_fn()
    delay = initial_delay_s
    last_status = "unknown"

    while True:
        try:
            resp = (
                youtube.videos()
                .list(part="processingDetails,status", id=video_id)
                .execute()
            )
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "403" in msg or "insufficient" in msg.lower() or "scope" in msg.lower():
                # Token sans youtube.readonly : courte attente puis tentative directe.
                sleep_fn(min(initial_delay_s, 10.0))
                return True, "scope_missing_grace_wait"
            return False, f"processing_check_error:{exc}"

        items = resp.get("items") if isinstance(resp, dict) else None
        if isinstance(items, list) and items:
            item = items[0]
            pdetails = item.get("processingDetails") or {}
            status_obj = item.get("status") or {}
            pstatus = str(pdetails.get("processingStatus") or "").lower()
            ustatus = str(status_obj.get("uploadStatus") or "").lower()
            last_status = pstatus or ustatus or "unknown"

            if pstatus == "succeeded":
                return True, "succeeded"
            if pstatus in ("failed", "terminated") or ustatus in ("failed", "rejected", "deleted"):
                return False, f"failed:{last_status}"
            if not pstatus and ustatus == "processed":
                return True, "processed"
        else:
            last_status = "video_not_visible_yet"

        elapsed = clock_fn() - start
        if elapsed >= timeout_s:
            return False, f"timeout:{last_status}"

        sleep_fn(min(delay, max(0.0, timeout_s - elapsed)))
        delay = min(max_delay_s, delay * 1.5)


def set_thumbnail_with_processing_wait(
    youtube: Any,
    video_id: str,
    set_thumbnail_fn: Callable[[], dict[str, Any]],
    *,
    timeout_s: float = 180.0,
    initial_delay_s: float = 5.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Attend le traitement YouTube puis execute `set_thumbnail_fn` avec retry court."""
    ready, pstatus = wait_for_video_processing(
        youtube,
        video_id,
        timeout_s=timeout_s,
        initial_delay_s=initial_delay_s,
        sleep_fn=sleep_fn,
        clock_fn=clock_fn,
    )
    if not ready and pstatus.startswith("failed:"):
        return {"ok": False, "processing_status": pstatus, "thumbnail_set": False, "attempts": 0}

    last_err: str | None = None
    for attempt in range(1, 4):
        try:
            resp = set_thumbnail_fn()
            return {
                "ok": True,
                "processing_status": pstatus,
                "thumbnail_set": True,
                "attempts": attempt,
                "response": resp,
            }
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
            if attempt < 3:
                sleep_fn(5.0 * attempt)

    return {
        "ok": False,
        "processing_status": pstatus,
        "thumbnail_set": False,
        "attempts": 3,
        "error": last_err,
    }
