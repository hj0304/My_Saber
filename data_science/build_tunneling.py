# data_science/build_tunneling.py
"""
구종 터널링의 리그 기준과 검증 -> tunneling_results.json

1) 리그 기준: 시뮬레이터 DB의 모든 투수에 대해 화면과 같은 함수(simulation.tunneling)로 구종 조합별 비율을 구한다.
   한 투수의 조합이 같은 조합을 던지는 투수들 가운데 어느 정도인지(백분위) 보여주는 데 쓴다.
2) 검증: 터널링이 실제로 헛스윙을 늘리는지 전체 시즌 Statcast로 확인한다.
   투수-시즌-구종 조합마다 판단 지점 거리·홈플레이트 거리와 헛스윙률을 구하고,
   같은 구종 조합 안에서 두 거리가 헛스윙률과 어떤 관계인지 본다.

import_pitch_data.py를 먼저 실행해야 한다. (리그 기준이 DB를 읽는다)
"""
import json
import os
import sys
from itertools import combinations, groupby

import django
import numpy as np
import pandas as pd

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(CURRENT_DIR)
sys.path.append(BASE_DIR)
sys.path.append(CURRENT_DIR)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from calc_stabilization import CONTACTS, SWINGS
from data_loader import StatcastLoader
from simulation.models import PitchData
from simulation.tunneling import (DECISION_Y_FT, MIDDLE_PLANE_SINCE, PLATE_MIDDLE_Y_FT, PLATE_Y_FT,
                                  REQUIRED_FIELDS, STATCAST_Y0_FT, tunneling_pairs)

OUTPUT_FILE = os.path.join(CURRENT_DIR, 'tunneling_results.json')

MIN_PITCHERS = 30        # 이보다 적은 투수가 던지는 구종 조합은 비교 대상이 부족해 제외
MIN_SEASON_PITCHES = 100  # 검증: 한 시즌에 이만큼 던진 구종만 사용
MIN_PAIR_SWINGS = 100     # 검증: 두 구종에 대한 스윙이 합쳐서 이 이상인 조합만 사용
BOOTSTRAP_ROUNDS = 500

TRAJECTORY_COLUMNS = [field for field in REQUIRED_FIELDS if field != 'pitch_type']


def league_ratios():
    """DB의 투수 전원에 대해 구종 조합별 비율을 모은다. {'FF-SL': [정렬된 비율, ...]}"""
    fields = ['player_name', 'game_date'] + REQUIRED_FIELDS
    rows = PitchData.objects.values(*fields).order_by('player_name').iterator()

    ratios = {}
    for _, pitches in groupby(rows, key=lambda row: row['player_name']):
        for pair in tunneling_pairs(list(pitches)):
            if pair['ratio'] is not None:
                ratios.setdefault(f"{pair['pitch_a']}-{pair['pitch_b']}", []).append(pair['ratio'])
    return {pair: sorted(values) for pair, values in sorted(ratios.items()) if len(values) >= MIN_PITCHERS}


def add_positions(df):
    """투구마다 판단 지점과 홈플레이트 앞면을 지날 때의 위치(ft)를 붙인다. simulation.tunneling.position_at과 같은 식이다."""
    def time_to(y):
        return (-df['vy0'] - np.sqrt(df['vy0'] ** 2 - 2 * df['ay'] * (STATCAST_Y0_FT - y))) / df['ay']

    measured_y = np.where(df['game_year'] >= MIDDLE_PLANE_SINCE, PLATE_MIDDLE_Y_FT, PLATE_Y_FT)
    t_measured = time_to(measured_y)
    # 'plate'는 측정값 컬럼(plate_x, plate_z)을 앞면 기준 위치로 덮어쓰므로 마지막에 계산한다
    for name, y in [('decision', DECISION_Y_FT), ('plate', PLATE_Y_FT)]:
        t = time_to(y)
        df[f'{name}_x'] = df['plate_x'] - df['vx0'] * (t_measured - t) - df['ax'] * (t_measured ** 2 - t ** 2) / 2
        df[f'{name}_z'] = df['plate_z'] - df['vz0'] * (t_measured - t) - df['az'] * (t_measured ** 2 - t ** 2) / 2
    return df


def season_pairs(df):
    """
    투수-시즌-구종 조합마다 두 구종의 거리(인치)와 헛스윙률을 구한다.

    헛스윙률은 구종마다 수준이 다르므로(슬라이더 > 패스트볼), 그 시즌 리그의 구종별 헛스윙률로
    기대값을 만들어 '기대 대비 헛스윙률'(whiff_above)을 결과로 쓴다.
    """
    df = add_positions(df.dropna(subset=['pitch_type'] + TRAJECTORY_COLUMNS).copy())
    df['swing'] = df['description'].isin(SWINGS)
    df['whiff'] = df['swing'] & ~df['description'].isin(CONTACTS)

    league = df[df['swing']].groupby(['game_year', 'pitch_type'])['whiff'].mean().rename('league_whiff')
    by_type = df.groupby(['game_year', 'pitcher', 'pitch_type']).agg(
        pitches=('swing', 'size'), swings=('swing', 'sum'), whiffs=('whiff', 'sum'),
        decision_x=('decision_x', 'mean'), decision_z=('decision_z', 'mean'),
        plate_x=('plate_x', 'mean'), plate_z=('plate_z', 'mean')).reset_index()
    by_type = by_type[by_type['pitches'] >= MIN_SEASON_PITCHES].merge(league, on=['game_year', 'pitch_type'])

    rows = []
    for (year, pitcher), group in by_type.groupby(['game_year', 'pitcher']):
        for a, b in combinations(group.sort_values('pitch_type').to_dict('records'), 2):
            swings = a['swings'] + b['swings']
            if swings < MIN_PAIR_SWINGS:
                continue
            expected = (a['swings'] * a['league_whiff'] + b['swings'] * b['league_whiff']) / swings
            rows.append({
                'pitcher': pitcher,
                'pair': f"{a['pitch_type']}-{b['pitch_type']}",
                'decision_in': np.hypot(a['decision_x'] - b['decision_x'], a['decision_z'] - b['decision_z']) * 12,
                'plate_in': np.hypot(a['plate_x'] - b['plate_x'], a['plate_z'] - b['plate_z']) * 12,
                'whiff_above': (a['whiffs'] + b['whiffs']) / swings - expected,
            })
    pairs = pd.DataFrame(rows)
    pairs['ratio'] = pairs['plate_in'] / pairs['decision_in']
    return pairs[pairs.groupby('pair')['pair'].transform('size') >= MIN_PITCHERS]


def whiff_effects(pairs):
    """
    같은 구종 조합 안에서(조합별 평균을 뺀 값으로) 거리와 '기대 대비 헛스윙률'의 관계를 구한다.

    - corr_*: 각 값과 헛스윙률의 상관계수
    - effect_*: 두 거리를 함께 넣은 회귀의 계수. 다른 거리가 같을 때 1인치당 헛스윙률 변화(%p)
    """
    columns = ['decision_in', 'plate_in', 'ratio', 'whiff_above']
    centered = pairs[columns] - pairs.groupby('pair')[columns].transform('mean')
    whiff = centered['whiff_above'].to_numpy()

    distances = centered[['decision_in', 'plate_in']].to_numpy()
    effects = np.linalg.lstsq(distances, whiff, rcond=None)[0] * 100

    return {
        'corr_decision': float(np.corrcoef(centered['decision_in'], whiff)[0, 1]),
        'corr_plate': float(np.corrcoef(centered['plate_in'], whiff)[0, 1]),
        'corr_ratio': float(np.corrcoef(centered['ratio'], whiff)[0, 1]),
        'effect_decision': float(effects[0]),
        'effect_plate': float(effects[1]),
    }


def bootstrap_intervals(pairs, rounds=BOOTSTRAP_ROUNDS):
    """투수 단위로 다시 뽑아(같은 투수의 조합들은 서로 독립이 아니므로) 각 값의 95% 구간을 구한다."""
    rng = np.random.default_rng(0)
    rows_of = pairs.reset_index(drop=True).groupby('pitcher').indices
    pitchers = list(rows_of)
    pairs = pairs.reset_index(drop=True)

    draws = []
    for _ in range(rounds):
        chosen = rng.choice(len(pitchers), len(pitchers))
        sample = pairs.iloc[np.concatenate([rows_of[pitchers[i]] for i in chosen])]
        draws.append(whiff_effects(sample))
    draws = pd.DataFrame(draws)
    return {key: [float(draws[key].quantile(0.025)), float(draws[key].quantile(0.975))] for key in draws}


def build_tunneling():
    print("🚀 터널링 리그 기준 계산 (시뮬레이터 DB)...")
    ratios = league_ratios()
    dates = PitchData.objects.dates('game_date', 'year')
    print(f"   -> 구종 조합 {len(ratios)}종, 투수-조합 {sum(len(v) for v in ratios.values()):,}개")

    print("🚀 터널링과 헛스윙률의 관계 검증 (전체 시즌)...")
    columns = ['game_year', 'pitcher', 'pitch_type', 'description'] + TRAJECTORY_COLUMNS
    df = StatcastLoader().load_all_years(columns=columns)
    if df is None: return

    pairs = season_pairs(df)
    effects = whiff_effects(pairs)
    intervals = bootstrap_intervals(pairs)
    for key, value in effects.items():
        print(f"   📊 {key}: {value:+.3f} (95% 구간 {intervals[key][0]:+.3f} ~ {intervals[key][1]:+.3f})")

    output = {
        'baseline': {
            'seasons': [dates[0].year, dates[len(dates) - 1].year],
            'min_pitchers': MIN_PITCHERS,
            'ratios': ratios,
        },
        'validation': {
            'seasons': [int(df['game_year'].min()), int(df['game_year'].max())],
            'pairs': int(len(pairs)),
            'pitchers': int(pairs['pitcher'].nunique()),
            'pair_types': int(pairs['pair'].nunique()),
            'min_season_pitches': MIN_SEASON_PITCHES,
            'min_pair_swings': MIN_PAIR_SWINGS,
            **{key: round(value, 3) for key, value in effects.items()},
            'intervals': {key: [round(low, 3), round(high, 3)] for key, (low, high) in intervals.items()},
        },
    }
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False)
    print("✅ 저장됨:", OUTPUT_FILE)


if __name__ == "__main__":
    build_tunneling()
