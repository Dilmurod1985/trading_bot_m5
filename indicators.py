import pandas as pd
from ta.trend import EMAIndicator, SMAIndicator
from ta.momentum import RSIIndicator

def calculate_indicators(data):
    data['ema_12'] = EMAIndicator(data['close'], window=12).ema_indicator()
    data['ema_26'] = EMAIndicator(data['close'], window=26).ema_indicator()
    data['sma_9'] = SMAIndicator(data['close'], window=9).sma_indicator()
    data['rsi'] = RSIIndicator(data['close']).rsi()
    return data
