# data_science/calc_regression.py
"""
평균 회귀(regression to the mean) 계산용 상수와 검증 결과 -> regression_results.json

1) 회귀 상수 M: 안정화 분석 결과(stabilization_results_v2.csv)의 신뢰도가
   r(N) = N / (N + M) 을 따른다고 보고 스탯별 M을 구한다. (M = 신뢰도가 0.5가 되는 표본 수)
2) 실력 추정: 표본 N개의 관측값을 N / (N + M) 만큼만 믿고 나머지는 리그 평균으로 채운다.
3) 검증: 시즌 전반기 기록으로 같은 선수의 후반기 기록을 예측했을 때,
   평균 회귀를 적용한 값이 전반기 기록 그대로 쓰는 것보다 오차가 작은지 확인한다.
4) 다음 시즌 예측: 직전 3시즌 기록을 최근일수록 크게 보고(가중 평균) 평균 회귀를 적용한 값으로
   다음 시즌 기록을 예측해, 작년 기록을 그대로 쓰는 방법들과 오차를 비교한다.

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

# 다음 시즌 예측
PLAYER_COLS = {'Offense': 'batter', 'Pitching': 'pitcher'}
PROJECTION_WEIGHTS = (1.0, 0.8, 0.6)  # 직전 시즌, 2년 전, 3년 전의 가중치. Marcel 예측법의 5:4:3과 같은 비율
MIN_TARGET_SAMPLE = 200  # 예측 검증에 넣는 선수: 예측 대상 시즌의 표본이 이 이상이고
MIN_LAST_SAMPLE = 100    # 직전 시즌의 표본이 이 이상 ('작년 기록 그대로'와 비교하려면 작년 기록이 필요하다)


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


def project_season(totals, target, m):
    """
    직전 3시즌 기록으로 target 시즌 기록을 예측하는 네 가지 방법의 값을 선수별로 돌려준다.

    totals: 선수·시즌별 합계 (index: (선수, 시즌), columns: sum, count)
    - last: 직전 시즌 기록 그대로
    - weighted: 최근 시즌일수록 크게 본 3시즌 가중 평균
    - league: 같은 가중치로 구한 리그 평균
    - projection: 가중 평균을 표본 크기에 따라 리그 평균 쪽으로 당긴 값 (가중 평균 + 평균 회귀)
    """
    num = totals['sum'].unstack(fill_value=0)
    den = totals['count'].unstack(fill_value=0)
    history = [(weight, target - back) for back, weight in enumerate(PROJECTION_WEIGHTS, start=1)
               if target - back in den]

    weighted_num = sum(weight * num[year] for weight, year in history)
    weighted_den = sum(weight * den[year] for weight, year in history)
    league = weighted_num.sum() / weighted_den.sum()
    weighted = weighted_num / weighted_den  # 지난 3시즌 기록이 없는 선수는 NaN

    return pd.DataFrame({
        'last': num[target - 1] / den[target - 1],
        'weighted': weighted,
        'league': league,
        'projection': regress_to_mean(weighted.fillna(league), weighted_den, m, league),
        'actual': num[target] / den[target],
        'n_actual': den[target],
        'n_last': den[target - 1],
    })


def projection_errors(projections):
    """project_season 결과에서 예측 대상 시즌과 직전 시즌에 충분히 뛴 선수만 골라 방법별 오차(RMSE)를 구한다."""
    table = projections[(projections['n_actual'] >= MIN_TARGET_SAMPLE) & (projections['n_last'] >= MIN_LAST_SAMPLE)]

    def rmse(method):
        return round(float(np.sqrt(((table[method] - table['actual']) ** 2).mean())), 4)

    return {
        'players': int(len(table)),
        'rmse_last': rmse('last'),
        'rmse_weighted': rmse('weighted'),
        'rmse_league': rmse('league'),
        'rmse_projection': rmse('projection'),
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
    # 직전 3시즌이 모두 있는 시즌만 예측 대상으로 삼는다
    targets = [int(year) for year in sorted(df['game_year'].unique()) if year - len(PROJECTION_WEIGHTS) >= df['game_year'].min()]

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

            totals = events.groupby([PLAYER_COLS[category], 'game_year'])[val_col].agg(['sum', 'count'])
            by_target = {target: project_season(totals, target, m) for target in targets}
            projection = {
                'latest': projection_errors(by_target[targets[-1]]),
                'all': projection_errors(pd.concat(by_target.values())),
            }

            stats[category][stat_name] = {
                'unit': unit,
                'm': round(m),
                'league_mean': round(float(events.loc[events['game_year'] == latest_year, val_col].mean()), 4),
                'players': result['players'],
                'rmse_raw': round(result['rmse_raw'], 4),
                'rmse_regressed': round(result['rmse_regressed'], 4),
                'rmse_league': round(result['rmse_league'], 4),
                'projection': projection,
            }
            print(f"   📊 [{category}] {stat_name}: M={m:.0f} | 전반기 그대로 {result['rmse_raw']:.4f} "
                  f"-> 평균 회귀 {result['rmse_regressed']:.4f} (리그 평균만 {result['rmse_league']:.4f})")
            latest = projection['latest']
            print(f"      {targets[-1]} 예측: 작년 그대로 {latest['rmse_last']:.4f} | 3시즌 가중 {latest['rmse_weighted']:.4f} "
                  f"| 리그 평균 {latest['rmse_league']:.4f} -> 가중 + 평균 회귀 {latest['rmse_projection']:.4f} ({latest['players']}명)")

    output = {
        'seasons': [int(df['game_year'].min()), int(latest_year)],
        'league_mean_season': int(latest_year),
        'min_half_sample': MIN_HALF_SAMPLE,
        'projection': {
            'targets': [targets[0], targets[-1]],
            'min_target_sample': MIN_TARGET_SAMPLE,
            'min_last_sample': MIN_LAST_SAMPLE,
        },
        'stats': stats,
    }
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=4)
    print("✅ 저장됨:", OUTPUT_FILE)


if __name__ == "__main__":
    calculate_regression()
