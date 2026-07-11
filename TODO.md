# TODO

## План работ
1. Привести `main.py` к требованию: только импорт основных модулей + `main()` + `if __name__ == "__main__": main()` без торговой логики.
2. Привести `indicators.py` к требованию: модуль-каркас без реализации индикаторов.
3. Обновить `config/settings.py`: оставить только требуемые константы и добавить `MAGIC_NUMBER`.
4. Создать недостающие файлы/модули:
   - `mt5_connector.py`, `order_manager.py`, `risk_manager.py`, `logger.py`
   - `config/symbols.py`
   - `utils/helpers.py`, `utils/time_utils.py`
   - `strategies/ema_rsi.py`, `strategies/ema_macd.py`, `strategies/breakout.py` (каркас без реализации стратегий)
   - папку `logs/` (оставить пустой, будет игнорироваться).
5. Обновить `requirements.txt`: только необходимые зависимости (MetaTrader5).
6. Обновить `.gitignore` под точный список.
7. После правок проверить, что проект запускается: `python main.py` и импорт всех модулей.

