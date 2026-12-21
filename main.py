"""Pump.fun 6-hour paper sprint bot: buy proven momentum, leave early.

Paper money only; no real funds move. New coins are watched, not
bought on sight: a mint becomes buyable only after several trades
have lifted its real quote reserves past a floor and its virtual
price has risen from the first print we saw, which filters the
stillborn launches that never trade. Stakes are small and fixed, so
one rug costs a slice rather than the roll, and the book holds only
a handful of names at once. Every holding is sold on whichever comes
first: a take-profit multiple of its cost, a stop-loss fraction, or
a stall where the price stops making progress for a stretch of
slots. In a six-hour replay the exit rules matter more than the
entries, because the flatten at the end pays whatever is left.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

STAKE_LAMPORTS = makefun_bot.LAMPORTS_PER_SOL // 25
MIN_REAL_QUOTE = makefun_bot.LAMPORTS_PER_SOL // 2
MIN_TRADES = 8
MIN_RISE_BPS = 800
TAKE_PROFIT_BPS = 22_000
STOP_LOSS_BPS = 5_500
STALL_SLOTS = 900
MAX_SLIPPAGE_BPS = 2_500

_first_price = {}
_peak_price = {}
_last_progress_slot = {}
_bought = set()
_sold = set()


def _price(curve):
    if curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def _value_lamports(curve, token_amount):
    price = _price(curve)
    if price is None:
        return 0
    return int(token_amount * price)


def on_batch(state, batch):
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    orders = []
    for mint in sorted(state.curves):
        curve = state.curves[mint]
        price = _price(curve)
        if price is None or curve.complete:
            continue
        if mint not in _first_price:
            _first_price[mint] = price
            _peak_price[mint] = price
            _last_progress_slot[mint] = state.slot
        if price > _peak_price[mint]:
            _peak_price[mint] = price
            _last_progress_slot[mint] = state.slot
        held = state.positions.get(mint)
        if held is not None and held.token_amount > 0 and mint not in _sold:
            value = _value_lamports(curve, held.token_amount)
            stalled = state.slot - _last_progress_slot[mint] > STALL_SLOTS
            if (
                value * 10_000 >= held.cost_lamports * TAKE_PROFIT_BPS
                or value * 10_000 <= held.cost_lamports * STOP_LOSS_BPS
                or stalled
            ):
                orders.append(
                    {
                        "side": "sell",
                        "mint": mint,
                        "token_amount": held.token_amount,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )
                _sold.add(mint)
    slots = caps["max_open_positions"] - state.committed_position_count()
    if len(_bought) >= 40:
        return orders[: caps["max_orders_per_batch"]]
    free = state.free_cash_lamports()
    for mint in sorted(state.curves):
        if len(orders) >= caps["max_orders_per_batch"] or slots <= 0:
            break
        if mint in _bought or mint in state.positions:
            continue
        curve = state.curves[mint]
        price = _price(curve)
        if price is None or curve.complete:
            continue
        if curve.trades < MIN_TRADES or curve.real_quote_reserves < MIN_REAL_QUOTE:
            continue
        first = _first_price.get(mint)
        if first is None or price * 10_000 < first * (10_000 + MIN_RISE_BPS):
            continue
        cap = state.max_buy_lamports(mint)
        amount = min(cap, STAKE_LAMPORTS)
        if amount < STAKE_LAMPORTS // 4 or free < amount + tx:
            continue
        orders.append(
            {
                "side": "buy",
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            }
        )
        _bought.add(mint)
        free -= amount + tx
        slots -= 1
    return orders[: caps["max_orders_per_batch"]]


if __name__ == "__main__":
    makefun_bot.run(on_batch)
