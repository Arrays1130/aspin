from __future__ import annotations

from typing import Any

from aspin.bus import emit


def respond(
    op: str,
    *,
    request_id: str | None = None,
    status: str = "ok",
    error: str | None = None,
    **data: Any,
) -> None:
    """Emit a uniform daemon response envelope for HUD requests."""
    fields: dict[str, Any] = {"op": op, "status": status}
    if request_id:
        fields["id"] = request_id
    if error:
        fields["error"] = error
    fields.update(data)
    emit("response", **fields)
