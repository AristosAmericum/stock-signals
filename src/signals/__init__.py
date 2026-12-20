"""Cross-source signal shaping (data-layer outputs -> canonical frames).

Unlike `src/scoring`, which turns canonical frames into scores, modules here
COMBINE inputs from multiple data layers (e.g. enriching Quiver congress trades
with Congress.gov committee membership) before they reach the scorers.
"""
