"""Non-disclosing summary of two in-memory, validated workspace snapshots."""
from collections import Counter
from collections.abc import Mapping

from csv_tools import STATUSES


def summarize_backup(candidate: Mapping, current: Mapping) -> dict:
    """Summarize decoded snapshots. Does not read untrusted paths or change state."""
    counts = Counter(item["status"] for item in candidate["items"])
    left, right = candidate.get("workspace_id"), current.get("workspace_id")
    return {
        "version": candidate["version"],
        "revision": candidate["revision"],
        "total": len(candidate["items"]),
        "historyCount": len(candidate["history"]),
        "profileCount": len(candidate.get("profiles", ())),
        "statusCounts": {status: counts[status] for status in sorted(STATUSES)},
        "sameWorkspace": left == right if left is not None and right is not None else None,
        "sameSnapshot": candidate == current,
    }
