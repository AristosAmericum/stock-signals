"""Decision-methods research harness (T2 study).

OFFLINE, READ-ONLY w.r.t. trading. Nothing in this package touches the broker
write path, flips DRY_RUN, or places an order — it only reads cached/historical
data (data/reference.sqlite, data/cache) and writes analysis artifacts under
data/research/.

Pipeline mirrors production so what we validate is what runs live:
    historical panels (panel.py)
      -> the SAME asof-aware scorers (src/scoring) + decide() (src/strategy)
      -> signal_eval.py (does it predict?) / backtest.py (how to trade it)
      -> metrics.py
See the plan: research -> backtest -> walk-forward validate, 3 iterations.
"""
