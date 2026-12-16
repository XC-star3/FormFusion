"""Fusion owns the lifecycle of this package."""

import adsk.core

from . import server


def run(context):
    try:
        server.start(adsk.core.Application.get())
    except Exception as exc:
        adsk.core.Application.get().log("FusionDesignBridge startup: " + str(exc))
        raise


def stop(context):
    server.stop()
