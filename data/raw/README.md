# data/raw/

Archived source pulls, one folder per month (`YYYY-MM/`), written by
`tools/ingest.py` and never edited by hand.

Each file has a `.meta.json` sidecar beside it recording the URL it came from,
the UTC time it was fetched, its SHA-256 and the response status. Files are
archived *before* anything is extracted from them, so a reading can be
reproduced after the source revises or removes its data.

A few large sources are stored as an extract or gzipped rather than in full;
`data/README.md` and `docs/sources.md` say which and why.
`gta_usage.json` holds only timestamps and counts from Global Trade Alert's
daily records counter, no Global Trade Alert data.
