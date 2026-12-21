# data_science/calc_regression.py
"""
평균 회귀(regression to the mean) 계산용 상수와 검증 결과 -> regression_results.json

1) 회귀 상수 M: 안정화 분석 결과(stabilization_results_v2.csv)의 신뢰도가
   r(N) = N / (N + M) 을 따른다고 보고 스탯별 M을 구한다. (M = 신뢰도가 0.5가 되는 표본 수)
2) 실력 추정: 표본 N개의 관측값을 N / (N + M) 만큼만 믿고 나머지는 리그 평균으로 채운다.
3) 검증: 시즌 전반기 기록으로 같은 선수의 후반기 기록을 예측했을 때,
   평균 회귀를 적용한 값이 전반기 기록 그대로 쓰는 것보다 오차가 작은지 확인한다.

calc_stabilization.py를 먼저 실행해야 한다.
"""
import json
import os
import sys

import numpy as np
import pandas as pd

current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)
from calc_stabilization import ID_COLS, LOAD_COLUMNS, STATS_MAP, prepare
from data_loader import StatcastLoader

STABILIZATION_FILE = os.path.join(current_dir, 'stabilization_results_v2.csv')
OUTPUT_FILE = os.path.join(current_dir, 'regression_results.json')

MIN_HALF_SAMPLE = 50  # 검증에 넣는 선수-시즌: 전반기·후반기 표본이 각각 이 이상


def estimate_regression_constant(sample_sizes, reliabilities):
    """r(N) = N / (N + M) 에서 M을 추정한다. 구간마다 M = N(1 - r) / r 을 구해 중앙값을 쓴다."""
    n = np.asarray(sample_sizes, dtype=float)
    r = np.asarray(reliabilities, dtype=float)
    return float(np.median(n * (1 - r) / r))


def regress_to_mean(observed, n, m, mean):
    """표본 n개의 관측값을 평균 쪽으로 당긴 실력 추정치. 관측값의 가중치는 n / (n + m)."""
    weight = n / (n + m)
    return weight * observed + (1 - weight) * mean


def validate_first_to_second_half(events, id_col, value_col, m):
    """
    전반기 기록으로 후반기 기록을 예측하는 세 가지 방법의 오차(RMSE)를 비교한다.

    events는 분모가 되는 이벤트 1건이 1행이고 'game_year', 'second_half' 컬럼이 있어야 한다.
    """
    halves = events.groupby([id_col, 'second_half'])[value_col].agg(['sum', 'count']).unstack()
    n_first, n_second = halves[('count', False)], halves[('count', True)]
    qualified = halves[(n_first >= MIN_HALF_SAMPLE) & (n_second >= MIN_HALF_SAMPLE)]

    n_first = qualified[('count', False)]
    first = qualified[('sum', False)] / n_first
    second = qualified[('sum', True)] / qualified[('count', True)]

    # 예측 시점에 알 수 있는 값만 쓴다: 그 시즌 전반기의 리그 평균
    first_half = events[~events['second_half']]
    league_by_year = first_half.groupby('game_year')[value_col].mean()
    year_of_player = first_half.groupby(id_col)['game_year'].first()
    league = year_of_player.reindex(qualified.index).map(league_by_year)

    def rmse(prediction):
        return float(np.sqrt(((prediction - second) ** 2).mean()))

    return {
        'players': int(len(qualified)),
        'rmse_raw': rmse(first),
        'rmse_regressed': rmse(regress_to_mean(first, n_first, m, league)),
        'rmse_league': rmse(league),
    }


def calculate_regression():
    reliability = pd.read_csv(STABILIZATION_FILE)

    df = StatcastLoader().load_all_years(columns=LOAD_COLUMNS)
    if df is None: return

    print("🚀 평균 회귀 상수 계산 및 전반기 -> 후반기 예측 검증 시작...")
    df = prepare(df)

    # 시즌별 중간 날짜를 기준으로 전반기 / 후반기를 나눈다
    game_date = pd.to_datetime(df['game_date'])
    df['second_half'] = game_date > game_date.groupby(df['game_year']).transform('median')
    latest_year = df['game_year'].max()

    stats = {}
    for category, metrics in STATS_MAP.items():
        id_col = ID_COLS[category]
        stats[category] = {}

        for stat_name, (val_col, filter_col, unit) in metrics.items():
            curve = reliability[(reliability['category'] == category) & (reliability['stat'] == stat_name)]
            curve = curve[curve['correlation'] > 0]
            if curve.empty:
                continue

            events = df[df[filter_col]] if filter_col else df
            m = estimate_regression_constant(curve['pa'], curve['correlation'])
            result = validate_first_to_second_half(events, id_col, val_col, m)

            stats[category][stat_name] = {
                'unit': unit,
                'm': round(m),
                'league_mean': round(float(events.loc[events['game_year'] == latest_year, val_col].mean()), 4),
                'players': result['players'],
                'rmse_raw': round(result['rmse_raw'], 4),
                'rmse_regressed': round(result['rmse_regressed'], 4),
                'rmse_league': round(result['rmse_league'], 4),
            }
            print(f"   📊 [{category}] {stat_name}: M={m:.0f} | 전반기 그대로 {result['rmse_raw']:.4f} "
                  f"-> 평균 회귀 {result['rmse_regressed']:.4f} (리그 평균만 {result['rmse_league']:.4f})")

    output = {
        'seasons': [int(df['game_year'].min()), int(latest_year)],
        'league_mean_season': int(latest_year),
        'min_half_sample': MIN_HALF_SAMPLE,
        'stats': stats,
    }
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=4)
    print("✅ 저장됨:", OUTPUT_FILE)


if __name__ == "__main__":
    calculate_regression()
