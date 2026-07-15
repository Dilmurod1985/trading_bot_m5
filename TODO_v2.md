# TODO v2.0 (по дорожной карте)

## Phase v2.0 / Этап 1 — Стабильность (обязательно)

### 1) Main: торговать только по новой свече
- [ ] В `main.py` использовать `utils.time_utils.is_new_bar(df)` и запускать торговую логику только если True.

### 2) Main: исключить повторные сигналы
- [ ] Добавить состояние `last_signal`/`last_signal_bar_ts` в `main.py`.
- [ ] Если сигнал тот же на том же обработанном баре — не отправлять order.
- [ ] Обеспечить, чтобы `close_position_by_signal()` не дергался многократно в рамках одного бара.

### 3) MT5: автопереподключение при потере связи
- [ ] В `mt5_connector.py` реализовать `reconnect_mt5(logger, ...)`.
- [ ] Сделать healthcheck: если `symbol_info_tick` / `copy_rates_from_pos` / `terminal_info` дают None — попытаться reconnect.
- [ ] В `main.py` обернуть критичные MT5-запросы в try/except и при ошибке сделать reconnect и продолжить цикл.

### 4) Market open / symbol доступен
- [ ] В `mt5_connector.py` добавить `is_symbol_tradable(symbol, logger)`.
- [ ] В `main.py` перед торговлей проверять tradable для `settings.SYMBOL`.

### 5) OrderManager: минимальные проверки перед order_send
- [ ] В `order_manager.py` добавить проверки symbol tradable/market allowed перед отправкой.

## Phase v2.1 (после прохождения Этапа 1)
- [ ] Этап 2: Stop Level / минимальные дистанции SL/TP
- [ ] Этап 3: Safety лимиты
- [ ] Этап 4: Trade journal
- [ ] Этап 5: Telegram
- [ ] Этап 6: тестирование

