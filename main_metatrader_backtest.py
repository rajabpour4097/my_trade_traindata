import sys
import MetaTrader5 as mt5
import numpy as np
import pandas as pd
from colorama import init
from tqdm import tqdm
from utils.utils import BotState
from utils.mt5_connector import MT5Connector
from utils.fibo_calculate import fibonacci_retracement
from utils.get_legs import get_legs
from utils.swing import get_swing_points
from utils.save_file import log
from utils.metatrader5_config import MT5_CONFIG, TRADING_CONFIG
import os
import glob



def process_single_day(csv_file, mt5_conn):
    """Process a single day's data and create an order file for that day"""
    
    # Extract date from filename (e.g., M1_data_EURUSD_2025-09-30.csv -> 2025-09-30)
    filename = os.path.basename(csv_file)
    date_part = filename.replace('M1_data_EURUSD_', '').replace('.csv', '')
    output_filename = f'orders_{date_part}.csv'
    
    print(f"\n🔄 Processing {filename}...")
    
    cache_data = pd.read_csv(csv_file)
    # MT5 connection is already initialized and passed to this function

    # Initial state با تنظیمات - مطابق main_saver_copy2.py
    state = BotState()
    state.reset()

    start_index = 0
    i = 0
    win_ratio = MT5_CONFIG['win_ratio']
    threshold = TRADING_CONFIG['threshold']

    position_open = False
    last_swing_type = None
    last_entry_time = None  # prevent duplicate entries within same candle time

    # Only progress bar; suppress logs
    SHOW_PROGRESS_ONLY = True
    if SHOW_PROGRESS_ONLY:
        def _noop(*args, **kwargs):
            return None
        # Override imported log with no-op
        globals()['log'] = _noop


    def _digits():
        info = mt5.symbol_info(MT5_CONFIG['symbol'])
        return info.digits if info else 5

    def _fmt_time(t):
        try:
            if t is None or (isinstance(t, float) and np.isnan(t)):
                return ''
            ts = pd.to_datetime(t)
            return ts.strftime('%Y-%m-%d %H:%M:%S')
        except Exception:
            try:
                return str(t)
            except Exception:
                return ''

    def _touch_time(touch_value):
        try:
            if touch_value is None:
                return ''
            if isinstance(touch_value, pd.Series):
                # Prefer explicit 'time' column; fallback to index name
                if 'time' in touch_value.index:
                    return _fmt_time(touch_value['time'])
                return _fmt_time(touch_value.name)
            return _fmt_time(touch_value)
        except Exception:
            return ''

    ORDER_COLUMNS = [
        'time','type','entry','sl','tp',
        'fib0','fib1','fib0705','fib09',
        'fib0_time','fib1_time','first_touch_time','second_touch_time',
        'result'
    ]

    def _ensure_orders_header(path: str):
        try:
            if not os.path.exists(path) or os.path.getsize(path) == 0:
                pd.DataFrame(columns=ORDER_COLUMNS).to_csv(path, index=False)
                return
            # If exists, upgrade schema to include all columns in correct order
            df_existing = pd.read_csv(path)
            if list(df_existing.columns) != ORDER_COLUMNS:
                df_existing = df_existing.reindex(columns=ORDER_COLUMNS)
                df_existing.to_csv(path, index=False)
        except Exception:
            # If anything goes wrong, fallback to rewriting header
            try:
                pd.DataFrame(columns=ORDER_COLUMNS).to_csv(path, index=False)
            except Exception:
                pass

    def _evaluate_result(side: str, sl: float, tp: float, start_row_idx: int) -> str:
        try:
            future = cache_data.iloc[start_row_idx+1:]
            if len(future) == 0:
                return 'OPEN'
            side = side.upper()
            if side == 'BUY':
                for _, c in future.iterrows():
                    if c['high'] >= tp:
                        return 'WIN'
                    if c['low'] <= sl:
                        return 'LOSS'
            else:
                for _, c in future.iterrows():
                    if c['low'] <= tp:
                        return 'WIN'
                    if c['high'] >= sl:
                        return 'LOSS'
            return 'OPEN'
        except Exception:
            return 'OPEN'

    cache_data['status'] = np.where(cache_data['open'] > cache_data['close'], 'bearish', 'bullish')

    pbar = tqdm(total=len(cache_data), desc=f'Processing {date_part}', unit='candle')
    # for i in range(0, len(cache_data)):
    while i < len(cache_data):
        # print(cache_data.iloc[i]['high'])   

        try:
            if not SHOW_PROGRESS_ONLY:
                print(f'start_index: {start_index}, i: {i}')
            legs = get_legs(data=cache_data[start_index:i], custom_threshold=threshold)
            log(f'First len legs: {len(legs)}', color='green')
            log(f' ' * 80)
            if len(legs) > 2:
                log(f'legs > 2', color='blue')
                legs = legs[-3:]
                log(f"{cache_data.loc[legs[0]['start']].time} {cache_data.loc[legs[0]['end']].time} "
                    f"{cache_data.loc[legs[1]['start']].time} {cache_data.loc[legs[1]['end']].time} "
                    f"{cache_data.loc[legs[2]['start']].time} {cache_data.loc[legs[2]['end']].time}", color='yellow')
                swing_type, is_swing = get_swing_points(data=cache_data, legs=legs)
                # log(f'legs[1][start]start_value: {legs[1]['start_value']}', color='green')
                # log(f'legs[1][start]end_value: {legs[1]['end_value']}', color='green')
                # log(f'legs[1] TEST: {legs[1]}', color='green')
                # log(f'Test: cache_data.index[-1][close]: {cache_data.iloc[-1]['close']}', color='green')
                # Phase 1 Initialization fib_levels or change by new fib
                
                if is_swing:
                    log(f"is_swing: {swing_type}")
                    if swing_type == 'bullish' and cache_data.iloc[i]['close'] > legs[1]['start_value']:
                        state.reset()
                        state.fib_levels = fibonacci_retracement(start_price=legs[2]['end_value'], end_price=legs[2]['start_value'])
                        # Map times to the same anchors used for fib levels
                        state.fib0_time = cache_data.loc[legs[2]['end']]['time']
                        state.fib1_time = cache_data.loc[legs[2]['start']]['time']
                        start_index = i
                        last_swing_type = swing_type
                        log(f"📈 New fibonacci created: fib1:{state.fib_levels['1.0']} time:{state.fib1_time} - fib0.705:{state.fib_levels['0.705']} - fib0:{state.fib_levels['0.0']} time:{state.fib0_time}", color='green')
                    elif swing_type == 'bearish' and cache_data.iloc[i]['close'] < legs[1]['start_value']:
                        state.reset()
                        state.fib_levels = fibonacci_retracement(start_price=legs[2]['end_value'], end_price=legs[2]['start_value'])
                        state.fib0_time = cache_data.loc[legs[2]['end']]['time']
                        state.fib1_time = cache_data.loc[legs[2]['start']]['time']
                        start_index = cache_data.loc[legs[1]['start']].name
                        last_swing_type = swing_type
                        log(f"📉 New fibonacci created: fib1:{state.fib_levels['1.0']} time:{state.fib1_time} - fib0.705:{state.fib_levels['0.705']} - fib0:{state.fib_levels['0.0']} time:{state.fib0_time}", color='green')
                # Phase 2
                if state.fib_levels:
                    log(f'📊 Phase 2', color='blue')
                    if last_swing_type == 'bullish':
                        if cache_data.iloc[i]['high'] > state.fib_levels['0.0']:
                            state.fib_levels = fibonacci_retracement(start_price=cache_data.iloc[i]['high'], end_price=state.fib_levels['1.0'])
                            state.fib0_time = cache_data.iloc[i]['time']
                            # Should it be reset???
                            log(f"📈 Updated fibonacci: fib1:{state.fib_levels['1.0']} - fib0.705:{state.fib_levels['0.705']} - fib0:{state.fib_levels['0.0']}", color='green')
                        elif cache_data.iloc[i]['low'] < state.fib_levels['1.0']:
                            state.reset()
                            start_index = cache_data.loc[legs[1]['start']].name
                            log(f"📈 Price dropped below fib1 on bullish and reset fib levels", color='red')
                        elif cache_data.iloc[i]['low'] <= state.fib_levels['0.705']:
                            log(f"📈 Price touched fib0.705 on bullish -- cache_data status is {cache_data.iloc[i]['status']}", color='red')
                            if not state.first_touch:
                                state.first_touch_value = cache_data.iloc[i]
                                state.first_touch = True
                                log(f"📈 First touch on bullish: {state.first_touch_value['time']}  first touch status is {state.first_touch_value['status']}", color='green')
                            elif state.first_touch and not state.second_touch and cache_data.iloc[i]['status'] != state.first_touch_value['status']:
                                state.second_touch_value = cache_data.iloc[i]
                                state.second_touch = True
                                log(f"📈 Second touch on bullish: {state.second_touch_value['time']}  second touch status is {state.second_touch_value['status']}", color='green')
                    elif last_swing_type == 'bearish':
                        if cache_data.iloc[i]['low'] < state.fib_levels['0.0']:
                            state.fib_levels = fibonacci_retracement(start_price=cache_data.iloc[i]['low'], end_price=state.fib_levels['1.0'])
                            state.fib0_time = cache_data.iloc[i]['time']
                            # Should it be reset???
                            log(f"📉 Updated fibonacci: fib1:{state.fib_levels['1.0']} - fib0.705:{state.fib_levels['0.705']} - fib0:{state.fib_levels['0.0']}", color='green')
                        elif cache_data.iloc[i]['high'] > state.fib_levels['1.0']:
                            state.reset()
                            start_index = cache_data.loc[legs[1]['start']].name
                            log(f"📉 Price dropped below fib1 on bearish and reset fib levels", color='red')
                        elif cache_data.iloc[i]['high'] >= state.fib_levels['0.705']:
                            log(f"📉 Price touched fib0.705 on bearish -- cache_data status is {cache_data.iloc[i]['status']}", color='red')
                            if not state.first_touch:
                                state.first_touch_value = cache_data.iloc[i]
                                state.first_touch = True
                                log(f"📉 First touch on bearish: {state.first_touch_value['time']}  first touch status is {state.first_touch_value['status']}", color='red')
                            elif state.first_touch and not state.second_touch and cache_data.iloc[i]['status'] != state.first_touch_value['status']:
                                state.second_touch_value = cache_data.iloc[i]
                                state.second_touch = True
                                log(f"📉 Second touch on bearish: {state.second_touch_value['time']}  second touch status is {state.second_touch_value['status']}", color='red')
                elif not is_swing and not state.fib_levels:
                    pass
            if len(legs) < 3:
                # Phase 3
                if state.fib_levels:
                    log(f"📊 Phase 3", color='blue')
                    if last_swing_type == 'bullish':
                        if cache_data.iloc[i]['high'] > state.fib_levels['0.0']:
                            state.fib_levels = fibonacci_retracement(start_price=cache_data.iloc[i]['high'], end_price=state.fib_levels['1.0'])
                            state.fib0_time = cache_data.iloc[i]['time']
                            # Should it be reset???
                            log(f"📈 Updated fibonacci: fib1:{state.fib_levels['1.0']} - fib0.705:{state.fib_levels['0.705']} - fib0:{state.fib_levels['0.0']}", color='green')
                        elif cache_data.iloc[i]['low'] < state.fib_levels['1.0']:
                            state.reset()
                            start_index = cache_data.loc[legs[1]['start']].name
                            log(f"📈 Price dropped below fib1 on bullish and reset fib levels", color='red')
                        elif cache_data.iloc[i]['low'] <= state.fib_levels['0.705']:
                            log(f"📈 Price touched fib0.705 on bullish -- cache_data status is {cache_data.iloc[i]['status']}", color='red')
                            if not state.first_touch:
                                state.first_touch = True
                                state.first_touch_value = cache_data.iloc[i]
                                log(f"📈 First touch on bullish: {state.first_touch_value['time']}  first touch status is {state.first_touch_value['status']}", color='green')
                            elif state.first_touch and not state.second_touch and cache_data.iloc[i]['status'] != state.first_touch_value['status']:
                                state.second_touch = True
                                state.second_touch_value = cache_data.iloc[i]
                                log(f"📈 Second touch on bullish: {state.second_touch_value['time']}  second touch status is {state.second_touch_value['status']}", color='green')
                    elif last_swing_type == 'bearish':
                        if cache_data.iloc[i]['low'] < state.fib_levels['0.0']:
                            state.fib_levels = fibonacci_retracement(start_price=cache_data.iloc[i]['low'], end_price=state.fib_levels['1.0'])
                            state.fib0_time = cache_data.iloc[i]['time']
                            # Should it be reset???
                            log(f"📉 Updated fibonacci: fib1:{state.fib_levels['1.0']} - fib0.705:{state.fib_levels['0.705']} - fib0:{state.fib_levels['0.0']}", color='green')
                        elif cache_data.iloc[i]['high'] > state.fib_levels['1.0']:
                            state.reset()
                            start_index = cache_data.loc[legs[1]['start']].name
                            log(f"📉 Price dropped below fib1 on bearish and reset fib levels", color='red')
                        elif cache_data.iloc[i]['high'] >= state.fib_levels['0.705']:
                            log(f"📉 Price touched fib0.705 on bearish -- cache_data status is {cache_data.iloc[i]['status']}", color='red')
                            if not state.first_touch:
                                state.first_touch_value = cache_data.iloc[i]
                                state.first_touch = True
                                log(f"📉 First touch on bearish: {state.first_touch_value['time']}  first touch status is {state.first_touch_value['status']}", color='red')
                            elif state.first_touch and not state.second_touch and cache_data.iloc[i]['status'] != state.first_touch_value['status']:
                                state.second_touch_value = cache_data.iloc[i]
                                state.second_touch = True
                                log(f"📉 Second touch on bearish: {state.second_touch_value['time']}  second touch status is {state.second_touch_value['status']}", color='red')
                if len(legs) == 2:
                    log(f'legs = 2', color='blue')
                    log(f'leg0: {cache_data.loc[legs[0]["start"]].time}, {cache_data.loc[legs[0]["end"]].time}, leg1: {cache_data.loc[legs[1]["start"]].time}, {cache_data.loc[legs[1]["end"]].time}', color='lightcyan_ex')
                elif len(legs) == 1:
                    log(f'legs = 1', color='blue')
                    log(f'leg0: {cache_data.loc[legs[0]["start"]].time}, {cache_data.loc[legs[0]["end"]].time}', color='lightcyan_ex')

            # بخش معاملات - buy statement (مطابق منطق main_saver_copy2.py)
            if last_swing_type == 'bullish' and state.second_touch:
                current_candle_time = cache_data.iloc[i]['time'] if 'time' in cache_data.columns else str(cache_data.iloc[i].name)
                if last_entry_time == current_candle_time:
                    # prevent duplicate entries on the same candle
                    i += 1
                    continue
                log(f"📈 Buy signal triggered", color='green')
                # last_tick = mt5.symbol_info_tick(MT5_CONFIG['symbol'])
                # buy_entry_price = last_tick.ask

                # دریافت قیمت لحظه‌ای بازار از MT5
                # current_open_point = cache_data.iloc[-1]['close']
                log(f'current_open_point (market ask): {cache_data.iloc[i]["close"]}', color='blue')
                # ENTRY CONTEXT (BUY): fib snapshot + touches
                try:
                    fib = state.fib_levels or {}
                    fib0_p = fib.get('0.0')
                    fib1_p = fib.get('1.0')
                    log(
                        f"ENTRY_CTX_BUY | fib0_time={state.fib0_time} value={fib0_p} | fib705={fib.get('0.705')} | fib09={fib.get('0.9')} | fib1_time={state.fib1_time} value={fib1_p}",
                        color='cyan'
                    )
                except Exception:
                    pass
                pip_size = _pip_size_for('EURUSD')
                two_pips = 2.0 * pip_size
                min_dist = _min_stop_distance('EURUSD')
                # معیار درستِ 2 پیپ
                is_close_to_09 = abs(state.fib_levels['0.9'] - cache_data.iloc[i]["close"]) <= two_pips
                candidate_sl = state.fib_levels['1.0'] if is_close_to_09 else state.fib_levels['0.9']
                min_pip_dist = 2  # حداقل 2 پیپ واقعی
                pip_size = _pip_size_for('EURUSD')
                min_abs_dist = max(min_pip_dist * pip_size, min_dist)
                # گارد جهت
                if candidate_sl >= cache_data.iloc[i]["close"]:
                    # برگرداندن به 1.0 اگر 0.9 بالاتر بود
                    candidate_sl = float(state.fib_levels['1.0'])
                # اطمینان از فاصله
                if (cache_data.iloc[i]["close"] - candidate_sl) < min_abs_dist:
                    # اگر فاصله خیلی کم است، یا SL را جابه‌جا کن یا معامله را لغو کن
                    adj = cache_data.iloc[i]["close"] - min_abs_dist
                    if adj <= 0:
                        log("🚫 Skip BUY: invalid SL distance", color='red')
                        state.reset()
                        start_index = cache_data.loc[legs[1]['start']].name
                        continue
                    candidate_sl = float(adj)
                stop = float(candidate_sl)
                if stop >= cache_data.iloc[i]["close"]:
                    log("🚫 Skip BUY: SL still >= entry after adjust", color='red')
                    state.reset()
                    start_index = cache_data.loc[legs[1]['start']].name
                    continue
                stop_distance = abs(cache_data.iloc[i]["close"] - stop)
                reward_end = cache_data.iloc[i]["close"] + (stop_distance * win_ratio)
                log(f'stop = {stop}', color='green')
                log(f'reward_end = {reward_end}', color='green')
                # ارسال سفارش BUY با هر stop و reward
                try:
                    # compute result using future candles
                    result = _evaluate_result('BUY', float(stop), float(reward_end), i)
                    order_row = {
                        'time': _fmt_time(current_candle_time),
                        'type': 'BUY',
                        'entry': float(cache_data.iloc[i]["close"]),
                        'sl': float(stop),
                        'tp': float(reward_end),
                        'fib0': float(state.fib_levels.get('0.0', float('nan'))),
                        'fib1': float(state.fib_levels.get('1.0', float('nan'))),
                        'fib0705': float(state.fib_levels.get('0.705', float('nan'))),
                        'fib09': float(state.fib_levels.get('0.9', float('nan'))),
                        'fib0_time': _fmt_time(state.fib0_time),
                        'fib1_time': _fmt_time(state.fib1_time),
                        'first_touch_time': _touch_time(state.first_touch_value),
                        'second_touch_time': _touch_time(state.second_touch_value),
                        'result': result
                    }
                    _ensure_orders_header(output_filename)
                    df_out = pd.DataFrame([order_row], columns=ORDER_COLUMNS)
                    df_out.to_csv(output_filename, mode='a', header=False, index=False)
                    last_entry_time = current_candle_time
                finally:
                    state.reset()
                    start_index = cache_data.loc[legs[1]['start']].name
                    legs = []
            # بخش معاملات - sell statement (مطابق منطق main_saver_copy2.py)
            if last_swing_type == 'bearish' and state.second_touch:
                current_candle_time = cache_data.iloc[i]['time'] if 'time' in cache_data.columns else str(cache_data.iloc[i].name)
                if last_entry_time == current_candle_time:
                    i += 1
                    continue
                log(f"📉 Sell signal triggered", color='red')
                # last_tick = mt5.symbol_info_tick(MT5_CONFIG['symbol'])
                # sell_entry_price = last_tick.bid

                log(f'Start short position income {cache_data.iloc[i].name}', color='red')
                log(f'current_open_point (market bid): {cache_data.iloc[i]["close"]}', color='red')
                # ENTRY CONTEXT (SELL): fib snapshot + touches
                try:
                    fib = state.fib_levels or {}
                    fib0_p = fib.get('0.0')
                    fib1_p = fib.get('1.0')
                    log(
                        f"ENTRY_CTX_SELL | fib0_time={state.fib0_time} value={fib0_p} | fib705={fib.get('0.705')} | fib09={fib.get('0.9')} | fib1_time={state.fib1_time} value={fib1_p}",
                        color='cyan'
                    )
                except Exception:
                    pass
                pip_size = _pip_size_for('EURUSD')
                two_pips = 2.0 * pip_size
                min_dist = _min_stop_distance('EURUSD')
                is_close_to_09 = abs(state.fib_levels['0.9'] - cache_data.iloc[i]["close"]) <= two_pips
                candidate_sl = state.fib_levels['1.0'] if is_close_to_09 else state.fib_levels['0.9']
                min_pip_dist = 2.0
                pip_size = _pip_size_for('EURUSD')
                min_abs_dist = max(min_pip_dist * pip_size, min_dist)
                if candidate_sl <= cache_data.iloc[i]["close"]:
                    candidate_sl = float(state.fib_levels['1.0'])
                if (candidate_sl - cache_data.iloc[i]["close"]) < min_abs_dist:
                    adj = cache_data.iloc[i]["close"] + min_abs_dist
                    candidate_sl = float(adj)
                stop = float(candidate_sl)
                if stop <= cache_data.iloc[i]["close"]:
                    log("🚫 Skip SELL: SL still <= entry after adjust", color='red')
                    state.reset()
                    start_index = cache_data.loc[legs[1]['start']].name
                    continue
                stop_distance = abs(cache_data.iloc[i]["close"] - stop)
                reward_end = cache_data.iloc[i]["close"] - (stop_distance * win_ratio)
                log(f'stop = {stop}', color='red')
                log(f'reward_end = {reward_end}', color='red')
                # ارسال سفارش SELL با هر stop و reward
                try:
                    result = _evaluate_result('SELL', float(stop), float(reward_end), i)
                    order_row = {
                        'time': _fmt_time(current_candle_time),
                        'type': 'SELL',
                        'entry': float(cache_data.iloc[i]["close"]),
                        'sl': float(stop),
                        'tp': float(reward_end),
                        'fib0': float(state.fib_levels.get('0.0', float('nan'))),
                        'fib1': float(state.fib_levels.get('1.0', float('nan'))),
                        'fib0705': float(state.fib_levels.get('0.705', float('nan'))),
                        'fib09': float(state.fib_levels.get('0.9', float('nan'))),
                        'fib0_time': _fmt_time(state.fib0_time),
                        'fib1_time': _fmt_time(state.fib1_time),
                        'first_touch_time': _touch_time(state.first_touch_value),
                        'second_touch_time': _touch_time(state.second_touch_value),
                        'result': result
                    }
                    _ensure_orders_header(output_filename)
                    df_out = pd.DataFrame([order_row], columns=ORDER_COLUMNS)
                    df_out.to_csv(output_filename, mode='a', header=False, index=False)
                    last_entry_time = current_candle_time
                finally:
                    state.reset()
                    start_index = cache_data.loc[legs[1]['start']].name
                    legs = []
        except Exception as e:
            exc_type, exc_value, exc_tb = sys.exc_info()
            line_number = exc_tb.tb_lineno
            # print(f"Error: {e} (line {line_number})")
            log(f"Error occurred: {e} (line {line_number})", color='red')
        i += 1
        try:
            pbar.update(1)
        except Exception:
            pass

    try:
        pbar.close()
    except Exception:
        pass
    
    print(f"✅ Completed processing {filename} -> {output_filename}")
    return output_filename


def main():
    """Main function that processes all CSV files in the directory"""
    # راه‌اندازی MT5 و colorama
    init(autoreset=True)
    mt5_conn = MT5Connector()

    if not mt5_conn.initialize():
        print("❌ Failed to connect to MT5")
        return

    # Find all M1 CSV files in the current directory
    csv_pattern = "M1_data_EURUSD_2025-09-*.csv"
    csv_files = sorted(glob.glob(csv_pattern))
    
    if not csv_files:
        print(f"❌ No CSV files found matching pattern: {csv_pattern}")
        return
    
    print(f"🔍 Found {len(csv_files)} CSV files to process")
    
    processed_files = []
    for csv_file in csv_files:
        try:
            output_file = process_single_day(csv_file, mt5_conn)
            processed_files.append(output_file)
        except Exception as e:
            print(f"❌ Error processing {csv_file}: {e}")
    
    print(f"\n🎉 Processing completed! Generated {len(processed_files)} order files:")
    for output_file in processed_files:
        print(f"   📄 {output_file}")
    
    # Close MT5 connection
    mt5_conn.shutdown()



############################################################################

def _pip_size_for(symbol: str) -> float:
    info = mt5.symbol_info(symbol)
    if not info:
        return 0.0001
    # برای 5/3 رقمی: 1 pip = 10 * point
    return info.point * (10.0 if info.digits in (3, 5) else 1.0)

def _min_stop_distance(symbol: str) -> float:
    info = mt5.symbol_info(symbol)
    if not info:
        return 0.0003
    point = info.point
    # حداقل فاصله مجاز بروکر (stops_level) یا 3 پوینت به‌عنوان فfallback
    return max((getattr(info, 'trade_stops_level', 0) or 0) * point, 3 * point)

if __name__ == "__main__":
    main()
