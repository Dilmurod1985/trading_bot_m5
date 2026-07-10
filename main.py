import MetaTrader5 as mt5
import config.settings

def connect_mt5():
    # Инициализация подключения к MetaTrader 5
    if not mt5.initialize(login=config.settings.MT5_LOGIN,
                          password=config.settings.MT5_PASSWORD,
                          server=config.settings.MT5_SERVER):
        print("Не удалось подключиться к MetaTrader 5")
        return False
    else:
        print("Подключение к MetaTrader 5 успешно установлено")
        return True

if __name__ == '__main__':
    connect_mt5()
