"""order_manager.

Implements market order placement through MetaTrader 5.

Changes in this file are limited by task requirements.
"""

from __future__ import annotations

from typing import Optional

import MetaTrader5 as mt5

from config.settings import (
    MAGIC_NUMBER,
    SYMBOL,
    MAX_SPREAD,
    MAX_TOTAL_POSITIONS,
    BREAK_EVEN_POINTS,
    TRAILING_STOP_POINTS,
    LOT,
    STOPLOSS,
    TAKEPROFIT,
    RISK_PERCENT,
    max_positions_for,
)

from logger import get_logger

from mt5_connector import get_open_positions  # type: ignore

from risk_manager import calculate_lot


def _resolve_filling_mode(info, logger=None):
    """Resolve a supported order filling mode from symbol_info.filling_mode.

    MT5 encodes symbol_info().filling_mode as a bitmask:
        bit 0 (value 1) -> FOK supported
        bit 1 (value 2) -> IOC supported

    Note: this bitmask does NOT share values with the ORDER_FILLING_* enum
    (FOK=0, IOC=1, RETURN=2), so bitwise checks are required rather than ==.

    Args:
        info: Result of mt5.symbol_info(symbol).
        logger: Optional logger.

    Returns:
        A supported mt5.ORDER_FILLING_* constant.
    """

    mask = int(getattr(info, "filling_mode", 0) or 0)

    if mask & 1:  # FOK supported
        filling = mt5.ORDER_FILLING_FOK
    elif mask & 2:  # IOC supported
        filling = mt5.ORDER_FILLING_IOC
    elif hasattr(mt5, "ORDER_FILLING_RETURN"):
        filling = mt5.ORDER_FILLING_RETURN
    else:
        filling = mt5.ORDER_FILLING_FOK

    if logger:
        logger.info(
            "Using filling mode=%s for symbol=%s (filling_mode mask=%s)",
            filling,
            getattr(info, "name", None),
            mask,
        )

    return filling



def update_trailing_stop(position) -> bool:
    """Update trailing stop-loss for an open MT5 position.

    Rules (per task):
    - Current price from mt5.symbol_info_tick(position.symbol)
    - BUY:  new_sl = Bid - TRAILING_STOP_POINTS * point; update only if new_sl > current_sl
    - SELL: new_sl = Ask + TRAILING_STOP_POINTS * point; update only if new_sl < current_sl
    - Uses mt5.TRADE_ACTION_SLTP via mt5.order_send()
    - Checks result.retcode.
    - Logs all actions.
    """

    logger = get_logger(__name__)

    pos_ticket = getattr(position, "ticket", None)
    pos_symbol = getattr(position, "symbol", None)
    pos_type = getattr(position, "type", None)  # 0=BUY, 1=SELL
    pos_sl = getattr(position, "sl", None)

    if pos_symbol is None or pos_type is None or pos_ticket is None:
        logger.error(
            "update_trailing_stop: missing required position fields ticket=%s symbol=%s type=%s sl=%s",
            pos_ticket,
            pos_symbol,
            pos_type,
            pos_sl,
        )
        return False

    pos_type_int = int(pos_type)
    if pos_type_int not in {0, 1}:
        logger.error(
            "update_trailing_stop: invalid position.type=%s ticket=%s",
            pos_type_int,
            pos_ticket,
        )
        return False

    tick = mt5.symbol_info_tick(pos_symbol)
    if tick is None:
        logger.error("update_trailing_stop: symbol_info_tick returned None for symbol=%s", pos_symbol)
        return False

    info = mt5.symbol_info(pos_symbol)
    if info is None or getattr(info, "point", None) in (None, 0):
        logger.error("update_trailing_stop: symbol_info returned invalid point for symbol=%s info=%s", pos_symbol, info)
        return False

    point = float(info.point)

    bid = float(tick.bid)
    ask = float(tick.ask)

    current_sl = float(pos_sl) if pos_sl not in (None, 0) else None

    if pos_type_int == 0:
        new_sl = bid - TRAILING_STOP_POINTS * point
        if current_sl is not None and new_sl <= current_sl:
            logger.info(
                "update_trailing_stop: BUY ticket=%s not updating SL (new_sl=%s <= current_sl=%s)",
                pos_ticket,
                new_sl,
                current_sl,
            )
            return False
    else:
        new_sl = ask + TRAILING_STOP_POINTS * point
        if current_sl is not None and new_sl >= current_sl:
            logger.info(
                "update_trailing_stop: SELL ticket=%s not updating SL (new_sl=%s >= current_sl=%s)",
                pos_ticket,
                new_sl,
                current_sl,
            )
            return False

    request = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": pos_symbol,
        "position": pos_ticket,
        "sl": float(new_sl),
    }

    # Keep TP unchanged if possible.
    pos_tp = getattr(position, "tp", None)
    if pos_tp is not None:
        request["tp"] = float(pos_tp)

    logger.info("update_trailing_stop: sending SLTP request=%s", request)
    result = mt5.order_send(request)

    if result is None:
        last_error = getattr(mt5, "last_error", lambda: None)()
        logger.error("update_trailing_stop: order_send returned None. last_error=%s", last_error)
        return False

    retcode = getattr(result, "retcode", None)
    logger.info(
        "update_trailing_stop: retcode=%s order=%s deal=%s comment=%s",
        retcode,
        getattr(result, "order", None),
        getattr(result, "deal", None),
        getattr(result, "comment", None),
    )

    if retcode is None or int(retcode) != 10009:
        logger.warning("update_trailing_stop: failed to update trailing SL ticket=%s retcode=%s", pos_ticket, retcode)
        return False

    logger.info(
        "update_trailing_stop: updated trailing SL for ticket=%s new_sl=%s",
        pos_ticket,
        new_sl,
    )
    return True


def close_position(position) -> bool:
    """Close a single MT5 position using the opposite deal side.

    Args:
        position: MT5 position object.

    Returns:
        True if the position is closed successfully, otherwise False.
    """

    logger = get_logger(__name__)

    pos_ticket = getattr(position, "ticket", None)
    pos_volume = getattr(position, "volume", None)
    pos_type = getattr(position, "type", None)
    pos_symbol = getattr(position, "symbol", None)

    if pos_ticket is None or pos_volume is None or pos_type is None or pos_symbol is None:
        logger.error(
            "close_position: missing required position fields ticket=%s volume=%s type=%s symbol=%s",
            pos_ticket,
            pos_volume,
            pos_type,
            pos_symbol,
        )
        return False

    # MT5: position type: 0=BUY, 1=SELL
    pos_type_int = int(pos_type)
    if pos_type_int not in {0, 1}:
        logger.error("close_position: invalid position.type=%s ticket=%s", pos_type_int, pos_ticket)
        return False

    tick = mt5.symbol_info_tick(pos_symbol)
    if tick is None:
        logger.error("close_position: symbol_info_tick returned None for symbol=%s", pos_symbol)
        return False

    # Close via opposite deal type:
    # - BUY position (type=0) -> close with SELL at bid
    # - SELL position (type=1) -> close with BUY at ask
    if pos_type_int == 0:
        close_type = mt5.ORDER_TYPE_SELL
        close_price = float(tick.bid)
    else:
        close_type = mt5.ORDER_TYPE_BUY
        close_price = float(tick.ask)

    # Resolve a filling mode supported by this symbol (avoids retcode=10030).
    close_info = mt5.symbol_info(pos_symbol)
    if close_info is None:
        logger.error("close_position: symbol_info returned None for symbol=%s", pos_symbol)
        return False
    filling = _resolve_filling_mode(close_info, logger=logger)

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": pos_symbol,
        "volume": pos_volume,
        "type": close_type,
        "position": pos_ticket,
        "price": close_price,
        "deviation": 20,
        "magic": MAGIC_NUMBER,
        "comment": "close_position",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": filling,
    }

    logger.info("close_position: sending request=%s", request)
    result = mt5.order_send(request)

    if result is None:
        last_error = getattr(mt5, "last_error", lambda: None)()
        logger.error("close_position: order_send returned None. last_error=%s", last_error)
        return False

    retcode = getattr(result, "retcode", None)
    logger.info(
        "close_position: retcode=%s deal=%s order=%s comment=%s",
        getattr(result, "retcode", None),
        getattr(result, "deal", None),
        getattr(result, "order", None),
        getattr(result, "comment", None),
    )

    if retcode is not None and int(retcode) == 10009:
        logger.info("close_position: position ticket=%s closed successfully", pos_ticket)
        return True

    logger.warning(
        "close_position: failed to close position ticket=%s retcode=%s",
        pos_ticket,
        retcode,
    )
    return False


def close_position_by_signal(signal: Optional[str], symbol: Optional[str] = None) -> bool:
    """Close open position(s) for a symbol by opposite strategy signal.

    All positions are filtered by the bot's MAGIC_NUMBER so manual trades are
    never touched.

    Args:
        signal: "BUY" or "SELL" from strategy.
        symbol: Trading symbol. Defaults to settings.SYMBOL.

    Returns:
        True if at least one opposite position was closed, otherwise False.
    """

    logger = get_logger(__name__)

    if signal is None:
        logger.info("close_position_by_signal: signal is None, nothing to do")
        return False

    normalized = str(signal).strip().upper()
    if normalized not in {"BUY", "SELL"}:
        logger.warning("close_position_by_signal: invalid signal=%s", signal)
        return False

    sym = symbol or SYMBOL
    positions = get_open_positions(symbol=sym, magic=MAGIC_NUMBER, logger=logger)
    if not positions:
        logger.info("close_position_by_signal: no open positions for symbol=%s", sym)
        return False

    # Close every position with a direction opposite to the signal; keep
    # positions that already point in the signal direction.
    closed_any = False
    for pos in positions:
        pos_type = getattr(pos, "type", None)
        if pos_type is None:
            logger.warning(
                "close_position_by_signal: skipping position with missing type: %s",
                pos,
            )
            continue

        is_buy_pos = int(pos_type) == 0
        is_sell_pos = int(pos_type) == 1

        if is_buy_pos and normalized == "SELL":
            if close_position(pos):
                closed_any = True
        elif is_sell_pos and normalized == "BUY":
            if close_position(pos):
                closed_any = True

    if closed_any:
        logger.info("close_position_by_signal: closed opposite position(s) for symbol=%s signal=%s", sym, normalized)
    else:
        logger.info("close_position_by_signal: no opposite positions to close for symbol=%s signal=%s", sym, normalized)
    return closed_any



def move_to_break_even(position) -> bool:
    """Move SL to break-even for a single open MT5 position when profit >= BREAK_EVEN_POINTS.

    Rules:
    - BUY: if profit in points >= BREAK_EVEN_POINTS, set SL to position.price_open (if SL is not already above price_open).
    - SELL: if profit in points >= BREAK_EVEN_POINTS, set SL to position.price_open (if SL is not already below price_open).

    Args:
        position: MT5 position object.

    Returns:
        True if SL was updated, otherwise False.
    """

    logger = get_logger(__name__)

    pos_ticket = getattr(position, "ticket", None)
    pos_symbol = getattr(position, "symbol", None)
    pos_type = getattr(position, "type", None)  # 0=BUY, 1=SELL
    pos_price_open = getattr(position, "price_open", None)
    pos_sl = getattr(position, "sl", None)

    if pos_symbol is None or pos_type is None or pos_price_open is None:
        logger.error(
            "move_to_break_even: missing required fields ticket=%s symbol=%s type=%s price_open=%s sl=%s",
            pos_ticket,
            pos_symbol,
            pos_type,
            pos_price_open,
            pos_sl,
        )
        return False

    pos_type_int = int(pos_type)
    if pos_type_int not in {0, 1}:
        logger.error("move_to_break_even: invalid position.type=%s ticket=%s", pos_type_int, pos_ticket)
        return False

    tick = mt5.symbol_info_tick(pos_symbol)
    if tick is None:
        logger.error("move_to_break_even: symbol_info_tick returned None for symbol=%s", pos_symbol)
        return False

    # Determine current price used for profit calculation.
    # BUY profit uses bid, SELL profit uses ask.
    current_price = float(tick.bid) if pos_type_int == 0 else float(tick.ask)
    price_open = float(pos_price_open)

    # Convert price difference to points.
    info = mt5.symbol_info(pos_symbol)
    if info is None or getattr(info, "point", None) in (None, 0):
        logger.error("move_to_break_even: symbol_info returned invalid point for symbol=%s info=%s", pos_symbol, info)
        return False
    point = float(info.point)

    diff = (current_price - price_open) if pos_type_int == 0 else (price_open - current_price)
    profit_points = diff / point

    logger.info(
        "move_to_break_even: ticket=%s symbol=%s type=%s price_open=%s current=%s profit_points=%s threshold=%s sl=%s",
        pos_ticket,
        pos_symbol,
        "BUY" if pos_type_int == 0 else "SELL",
        price_open,
        current_price,
        profit_points,
        BREAK_EVEN_POINTS,
        pos_sl,
    )

    if profit_points < BREAK_EVEN_POINTS:
        logger.info("move_to_break_even: threshold not reached for ticket=%s (profit_points=%s)", pos_ticket, profit_points)
        return False

    # If SL already beyond the break-even price, do nothing.
    new_sl = price_open
    if pos_type_int == 0:
        # BUY: SL should be >= price_open to be considered already moved above break-even.
        if pos_sl is not None and float(pos_sl) >= price_open:
            logger.info(
                "move_to_break_even: BUY ticket=%s SL already >= price_open (sl=%s price_open=%s), nothing to do",
                pos_ticket,
                pos_sl,
                price_open,
            )
            return False
    else:
        # SELL: SL should be <= price_open to be considered already moved below break-even.
        if pos_sl is not None and float(pos_sl) <= price_open:
            logger.info(
                "move_to_break_even: SELL ticket=%s SL already <= price_open (sl=%s price_open=%s), nothing to do",
                pos_ticket,
                pos_sl,
                price_open,
            )
            return False

    request = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": pos_symbol,
        "position": pos_ticket,
        "sl": float(new_sl),
        # Keep TP unchanged by not sending tp (MT5 may treat missing tp as keep).
        # However, to be safe with some builds, we send current tp if present.
    }

    pos_tp = getattr(position, "tp", None)
    if pos_tp is not None:
        request["tp"] = float(pos_tp)

    logger.info("move_to_break_even: sending SLTP request=%s", request)
    result = mt5.order_send(request)

    if result is None:
        last_error = getattr(mt5, "last_error", lambda: None)()
        logger.error("move_to_break_even: order_send returned None. last_error=%s", last_error)
        return False

    retcode = getattr(result, "retcode", None)
    logger.info(
        "move_to_break_even: retcode=%s order=%s deal=%s comment=%s",
        retcode,
        getattr(result, "order", None),
        getattr(result, "deal", None),
        getattr(result, "comment", None),
    )

    if retcode is None or int(retcode) != 10009:
        logger.warning("move_to_break_even: failed to update SL ticket=%s retcode=%s", pos_ticket, retcode)
        return False

    logger.info("move_to_break_even: SL moved to break-even for ticket=%s new_sl=%s", pos_ticket, new_sl)
    return True


def send_market_order(signal: str, symbol: Optional[str] = None) -> bool:

    """Send a market order based on strategy signal for a given symbol.

    Portfolio-aware: respects both the per-symbol maximum
    (max_positions_for) and the global MAX_TOTAL_POSITIONS cap. All live
    positions are filtered by the bot's MAGIC_NUMBER so manual trades are
    ignored.

    Requirements:
    - Before opening check the portfolio position limits for the symbol.
    - After successful opening print: Ticket, Price, Volume, SL, TP.
    - All actions must be logged.

    Args:
        signal: "BUY" or "SELL".
        symbol: Trading symbol. Defaults to settings.SYMBOL.

    Returns:
        True if order opened successfully, otherwise False.
    """

    logger = get_logger(__name__)

    normalized = str(signal).strip().upper() if signal is not None else ""
    if normalized not in {"BUY", "SELL"}:
        logger.info("send_market_order: invalid/None signal=%s, nothing to do", signal)
        return False

    sym = symbol or SYMBOL

    # Preflight: ensure AutoTrading is enabled in the MT5 terminal before
    # attempting to send an order. This turns a cryptic retcode=10027
    # ("AutoTrading disabled by client") into a clear, actionable message.
    terminal = mt5.terminal_info()
    if terminal is None:
        logger.error(
            "send_market_order: terminal_info returned None; cannot verify terminal state. last_error=%s",
            getattr(mt5, "last_error", lambda: None)(),
        )
        return False

    if not getattr(terminal, "trade_allowed", False):
        logger.warning(
            "AutoTrading is disabled in MetaTrader 5 terminal. "
            "Enable the AutoTrading button and try again."
        )
        return False

    # Portfolio limit: do not exceed the per-symbol maximum for this symbol.
    sym_positions = get_open_positions(symbol=sym, magic=MAGIC_NUMBER, logger=logger)
    sym_max = max_positions_for(sym)
    if len(sym_positions) >= sym_max:
        logger.info(
            "send_market_order: symbol=%s already at per-symbol limit (%s/%s); not opening",
            sym,
            len(sym_positions),
            sym_max,
        )
        return False

    # Portfolio limit: do not exceed the global total position cap.
    total_positions = get_open_positions(magic=MAGIC_NUMBER, logger=logger)
    if len(total_positions) >= MAX_TOTAL_POSITIONS:
        logger.info(
            "send_market_order: global position cap reached (%s/%s); not opening for symbol=%s",
            len(total_positions),
            MAX_TOTAL_POSITIONS,
            sym,
        )
        return False

    tick = mt5.symbol_info_tick(sym)
    if tick is None:
        last_error = getattr(mt5, "last_error", lambda: None)()
        logger.error(
            "send_market_order: symbol_info_tick returned None. symbol=%s last_error=%s",
            sym,
            last_error,
        )
        return False

    # Spread filter (in points)
    info = mt5.symbol_info(sym)
    if info is None or getattr(info, "point", None) in (None, 0):
        logger.error(
            "send_market_order: symbol_info returned invalid point for symbol=%s info=%s",
            sym,
            info,
        )
        return False

    point = float(info.point)
    spread = (float(tick.ask) - float(tick.bid)) / point
    if spread > MAX_SPREAD:
        logger.info(
            "send_market_order: spread too high. symbol=%s spread=%s > MAX_SPREAD=%s. Order not opened.",
            sym,
            spread,
            MAX_SPREAD,
        )
        return False

    price = float(tick.ask) if normalized == "BUY" else float(tick.bid)

    order_type = mt5.ORDER_TYPE_BUY if normalized == "BUY" else mt5.ORDER_TYPE_SELL

    # STOPLOSS/TAKEPROFIT in settings are distances in points. Convert them to
    # absolute price levels, which is what MT5 expects for sl/tp.
    if normalized == "BUY":
        sl_price = price - STOPLOSS * point
        tp_price = price + TAKEPROFIT * point
    else:
        sl_price = price + STOPLOSS * point
        tp_price = price - TAKEPROFIT * point

    # Dynamic risk-based position sizing. Falls back to the constant LOT only
    # if the risk calculation cannot produce a usable value.
    lot = calculate_lot(sym, STOPLOSS, RISK_PERCENT, logger=logger) or LOT

    # Resolve a filling mode supported by this symbol (avoids retcode=10030).
    filling = _resolve_filling_mode(info, logger=logger)

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": sym,
        "volume": lot,
        "type": order_type,
        "price": price,
        "sl": float(sl_price),
        "tp": float(tp_price),
        "deviation": 20,
        "magic": MAGIC_NUMBER,
        "comment": "market_order",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": filling,
    }

    logger.info("send_market_order: sending request=%s", request)

    result = mt5.order_send(request)
    if result is None:
        last_error = getattr(mt5, "last_error", lambda: None)()
        logger.error("send_market_order: order_send returned None. last_error=%s", last_error)
        return False

    logger.info(
        "send_market_order: retcode=%s deal=%s order=%s comment=%s",
        getattr(result, "retcode", None),
        getattr(result, "deal", None),
        getattr(result, "order", None),
        getattr(result, "comment", None),
    )

    retcode = getattr(result, "retcode", None)
    if retcode is None:
        logger.warning("send_market_order: missing retcode in result=%s", result)
        return False

    # For market orders typical retcode == 10009 (Request completed).
    if int(retcode) != 10009:
        logger.warning("send_market_order: failed with retcode=%s", retcode)
        return False

    # Print required details. Ticket might be stored as `order` or `deal`.
    ticket = getattr(result, "order", None) or getattr(result, "deal", None)
    deal_price = price
    deal_volume = lot
    sl = sl_price
    tp = tp_price

    logger.info(
        "send_market_order: opened position details Ticket=%s Price=%s Volume=%s SL=%s TP=%s",
        ticket,
        deal_price,
        deal_volume,
        sl,
        tp,
    )

    print("Ticket:", ticket)
    print("Price:", deal_price)
    print("Volume:", deal_volume)
    print("SL:", sl)
    print("TP:", tp)

    return True


class OrderManager:
    """Facade kept for compatibility; trading is performed by send_market_order."""

    def __init__(self) -> None:
        self._enabled = False

    def is_enabled(self) -> bool:
        """Return whether order management is enabled."""

        return self._enabled




