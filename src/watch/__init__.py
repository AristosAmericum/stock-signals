"""Watchers: continuous news/social monitoring that lands deduplicated,
triaged `events` rows for the research ladder. Pure parsers (rss, gdelt,
bluesky_stream), a KB ticker matcher (tickers), rule triage (triage) and the
WatchService the conductor ticks (service). Nothing here trades or calls an
LLM; event text is data, never instructions."""
