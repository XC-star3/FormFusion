"""Execute only the fixed plate recipe. Never dispatch user-supplied rows."""

import math

from ..plate_recipe import plate_steps
from ..segments import cancel_marker


def run(params, document_id, execute, home=None):
    if not document_id:
        raise ValueError("Expected document_id for the plate recipe")
    marker = cancel_marker(params.get("task_id"), home)
    plate, plan = params["plate"], params["plan"]
    size, centers = plan["size_mm"], plan["hole_centers_mm"]
    if (
        len(size) != 3
        or any(
            type(x) not in (int, float) or not math.isfinite(x) or x <= 0 for x in size
        )
        or len(centers) != (4 if "hole_diameter" in plate else 0)
        or any(
            len(pt) != 2
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in pt)
            for pt in centers
        )
    ):
        raise ValueError("Invalid plate recipe plan")

    steps = plate_steps(plate, plan)
    advance, value = steps.send, None
    failed_at = "planning"
    try:
        while True:
            request = advance(value)
            grouped = isinstance(request, list)
            replies = []
            for tool, action, args in request if grouped else [request]:
                if marker is not None and marker.is_file():
                    return {"cancelled": True}
                failed_at = f"{tool}.{action}"
                try:
                    result = execute(tool, action, args, document_id)
                    if isinstance(result, dict) and result.get("health") == 2:
                        raise ValueError(result.get("message") or "Feature failed")
                except Exception as exc:
                    # Match the primitive Bridge API, which serializes SDK errors and
                    # presents them to the client as ValueError.
                    advance, value = (
                        steps.throw,
                        ValueError(str(exc) or type(exc).__name__),
                    )
                    break
                replies.append(result)
            else:
                advance, value = steps.send, replies if grouped else replies[0]
    except StopIteration as done:
        return {"body": done.value}
    except Exception as exc:
        raise ValueError(f"Plate recipe stopped at {failed_at}: {exc}") from exc
    finally:
        steps.close()
