"""Read-only Robinhood check via the agent MCP server: connect (OAuth), print
account value, buying power, current positions, and a couple of live prices.
Places NO orders. Authorize first with scripts/rh_mcp_auth.py.

    python scripts/smoke_robinhood.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import load_config
from src.execution.robinhood import RobinhoodBroker


def main() -> int:
    cfg = load_config()
    # dry_run forced True here regardless of config — this script never trades.
    broker = RobinhoodBroker(cfg.secrets, dry_run=True, order_cfg=cfg.execution)
    print("Connecting to Robinhood MCP...")
    broker.login()
    print(f"Connected. Tools: {sorted(broker.conn.tools)}\n")

    try:
        acct = broker.account_summary()
        print(f"Portfolio value: ${acct['portfolio_value']:,.2f}")
        print(f"Buying power:    ${acct['buying_power']:,.2f}\n")

        pos = broker.positions()
        print(f"Open positions: {len(pos)}")
        for t, p in sorted(pos.items()):
            print(f"  {t:<6} qty={p['quantity']:<10} px=${p['price']:<10} "
                  f"avg=${p['average_buy_price']:<10} equity=${p['equity']:.2f}")

        prices = broker.latest_prices(["AAPL", "MSFT", "SPY"])
        print(f"\nSample live prices: {prices}")
        print("\nDone. No orders placed (read-only).")
    finally:
        broker.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
