"""The worker service: runs queued jobs (grid analysis, fixes, previews, restores).

Separate from the API on purpose: the API only reads/writes the catalog and enqueues; the
worker does the heavy audio work. `djpipe serve` starts one alongside the API; `djpipe worker`
runs one on its own (e.g. in its own container).
"""
