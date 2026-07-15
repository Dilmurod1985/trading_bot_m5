## TODO
- [x] Проверить текущий код в `order_manager.py`, `main.py`, `config/settings.py`.
- [x] Добавить `TRAILING_STOP_POINTS = 200` в `config/settings.py`.
- [x] Реализовать `update_trailing_stop(position)` в `order_manager.py` (tick, расчет нового SL, условие обновления, TRADE_ACTION_SLTP, retcode-проверка, логирование).
- [x] В `main.py` после break-even вызвать `update_trailing_stop()` для каждой открытой позиции (если позиций нет — ничего не делать).
- [ ] Запустить `python main.py` и исправить ошибки до успешного запуска.
- [ ] Зафиксировать результат: изменённые файлы/добавленные функции/вывод запуска.


