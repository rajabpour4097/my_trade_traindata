"""
فیلترهای معاملاتی برای بهبود Win Rate
"""

class TradingFilters:
    def __init__(self):
        # حداکثر فاصله از fibonacci 0.705 (به pips)
        self.MAX_FIB705_DISTANCE_PIPS = 3.0
        
        # حداکثر فاصله زمانی بین دو تاچ (دقیقه)
        self.MAX_TOUCH_GAP_MINUTES = 10
        
        # محدوده volatility مناسب (pips)
        self.MIN_VOLATILITY_PIPS = 10
        self.MAX_VOLATILITY_PIPS = 80
        
    def should_trade(self, trade_data, cache_data=None, current_index=None):
        """تعیین اینکه آیا معامله انجام شود یا نه"""
        
        # فیلتر دقت entry
        if not self._check_precision_filter(trade_data['entry'], trade_data['fib0705']):
            return False, "فاصله زیاد از fib 0.705"
        
        # فیلتر سرعت setup
        if not self._check_timing_filter(trade_data['first_touch_time'], trade_data['second_touch_time']):
            return False, "فاصله زمانی زیاد بین تاچ‌ها"
        
        # فیلتر volatility
        if not self._check_volatility_filter(trade_data['fib0'], trade_data['fib1']):
            return False, "volatility نامناسب"
        
        # فیلتر momentum (اختیاری)
        if cache_data is not None and current_index is not None:
            if not self._check_momentum_filter(cache_data, current_index, trade_data['type']):
                return False, "momentum نامناسب"
        
        return True, "تمام فیلترها پاس شد"
    
    
    def _check_precision_filter(self, entry_price, fib705_price):
        """بررسی دقت entry"""
        try:
            distance_pips = abs(entry_price - fib705_price) * 10000
            return distance_pips <= self.MAX_FIB705_DISTANCE_PIPS
        except Exception:
            return True
    
    def _check_timing_filter(self, first_touch_time, second_touch_time):
        """بررسی سرعت تشکیل setup"""
        try:
            import pandas as pd
            if isinstance(first_touch_time, str):
                first_touch_time = pd.to_datetime(first_touch_time)
            if isinstance(second_touch_time, str):
                second_touch_time = pd.to_datetime(second_touch_time)
            
            gap_minutes = (second_touch_time - first_touch_time).total_seconds() / 60
            return gap_minutes <= self.MAX_TOUCH_GAP_MINUTES
        except Exception:
            return True
    
    def _check_volatility_filter(self, fib0_price, fib1_price):
        """بررسی volatility"""
        try:
            volatility_pips = abs(fib1_price - fib0_price) * 10000
            return self.MIN_VOLATILITY_PIPS <= volatility_pips <= self.MAX_VOLATILITY_PIPS
        except Exception:
            return True
    
    def _check_momentum_filter(self, cache_data, current_index, trade_type):
        """بررسی momentum"""
        try:
            start_idx = max(0, current_index - 3)
            recent_candles = cache_data.iloc[start_idx:current_index]
            
            if len(recent_candles) < 2:
                return True
            
            bullish_candles = (recent_candles['close'] > recent_candles['open']).sum()
            bearish_candles = (recent_candles['close'] < recent_candles['open']).sum()
            total_candles = len(recent_candles)
            
            if total_candles == 0:
                return True
            
            bullish_ratio = bullish_candles / total_candles
            bearish_ratio = bearish_candles / total_candles
            
            # برای SELL: حداقل 30% کندل نزولی
            if trade_type == 'SELL':
                return bearish_ratio >= 0.3
            
            # برای BUY: حداقل 30% کندل صعودی
            if trade_type == 'BUY':
                return bullish_ratio >= 0.3
            
            return True
            
        except Exception:
            return True