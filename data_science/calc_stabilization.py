import pandas as pd
import numpy as np
import os
import sys

# 경로 설정
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)
from data_loader import StatcastLoader

# 분석에 필요한 컬럼만 로드 (전체 로드 대비 메모리 절약)
LOAD_COLUMNS = ['game_date', 'game_pk', 'at_bat_number', 'pitch_number', 'game_year',
                'batter', 'pitcher', 'events', 'description', 'bb_type']

THRESHOLDS = range(50, 601, 50)  # 구간 설정 (50 ~ 600)
MIN_PLAYERS = 50                 # 선수-시즌이 이보다 적은 구간은 건너뜀
BOOTSTRAP_ROUNDS = 500           # 신뢰 구간을 구할 때 선수를 다시 뽑는 횟수

SWINGS = ['foul', 'foul_bunt', 'foul_tip', 'hit_into_play', 'swinging_strike', 'swinging_strike_blocked', 'missed_bunt']
CONTACTS = ['foul', 'foul_bunt', 'foul_tip', 'hit_into_play']
HITS = ['single', 'double', 'triple', 'home_run']
TOTAL_BASES = {'single': 1, 'double': 2, 'triple': 3, 'home_run': 4}

# events 값이 있어도 타석(PA)으로 치지 않는 경우 (주자 아웃으로 이닝이 끝난 타석 등)
NON_PA = ['truncated_pa', 'ejection', 'game_advisory']
# 타석이지만 타수(AB)에서는 빠지는 경우
NON_AB = ['walk', 'intent_walk', 'hit_by_pitch', 'sac_fly', 'sac_fly_double_play',
          'sac_bunt', 'sac_bunt_double_play', 'catcher_interf']
# 타석이지만 출루율 분모(AB + BB + HBP + SF)에서는 빠지는 경우
NON_OBP = ['sac_bunt', 'sac_bunt_double_play', 'catcher_interf']


def split_halves(df, id_col, value_col, n):
    """
    표본 n개 시점의 반분 신뢰도를 구하기 위해 선수별 기록을 두 절반으로 나눈다.

    df는 분모가 되는 이벤트 1건이 1행이고, 선수별로 시간순 정렬되어 있어야 한다.
    이벤트가 n개 이상인 선수만 골라 각자의 '첫 n개'만 사용하고,
    홀수 번째 / 짝수 번째로 n/2개씩 나눈다.

    반환: 선수별 두 절반의 평균 (행: 선수, 열: 0과 1)
    """
    seq = df.groupby(id_col).cumcount()
    size = df.groupby(id_col)[value_col].transform('size')
    use = (size >= n) & (seq < n)

    sample = df.loc[use, [id_col, value_col]].assign(half=seq[use] % 2)
    return sample.groupby([id_col, 'half'])[value_col].mean().unstack()


def spearman_brown(r):
    """절반 길이끼리의 상관을 전체 길이의 신뢰도로 보정한다. (스피어만-브라운 공식)"""
    return (2 * r) / (1 + r)


def split_half_reliability(df, id_col, value_col, n):
    """
    표본 n개 시점의 반분 신뢰도(Spearman-Brown 보정)를 계산한다. 나누는 방법은 split_halves 참고.

    반환: (신뢰도, 분석에 쓰인 선수 수)
    """
    halves = split_halves(df, id_col, value_col, n)

    if len(halves) < 3:  # 2명 이하면 상관이 항상 ±1이라 의미가 없음
        return np.nan, len(halves)

    return spearman_brown(halves[0].corr(halves[1])), len(halves)


def bootstrap_interval(halves, rounds=BOOTSTRAP_ROUNDS):
    """
    반분 신뢰도의 95% 구간 (하한, 상한). 분석 대상 선수를 복원 추출로 다시 뽑아 신뢰도를 반복 계산한다.
    halves는 split_halves의 결과.
    """
    rng = np.random.default_rng(0)
    first, second = halves[0].to_numpy(), halves[1].to_numpy()

    draws = []
    for _ in range(rounds):
        picked = rng.integers(0, len(first), len(first))
        draws.append(spearman_brown(np.corrcoef(first[picked], second[picked])[0, 1]))

    low, high = np.percentile(draws, [2.5, 97.5])
    return float(low), float(high)


def prepare(df):
    """Statcast 투구 데이터를 시간순으로 정렬하고 스탯 계산용 컬럼을 붙인다."""
    df = df.sort_values(by=['game_date', 'game_pk', 'at_bat_number', 'pitch_number']).reset_index(drop=True)

    # 선수-시즌 ID. Statcast의 player_name은 '투수' 이름이므로 타자는 batter ID로 묶어야 한다.
    year = df['game_year'].astype('int64')
    df['batter_season'] = year * 1_000_000 + df['batter'].astype('int64')
    df['pitcher_season'] = year * 1_000_000 + df['pitcher'].astype('int64')

    # (1) 스윙/컨택 (description 컬럼)
    df['is_swing'] = df['description'].isin(SWINGS)
    df['is_contact'] = df['description'].isin(CONTACTS).astype(int)
    df['swing_val'] = df['is_swing'].astype(int)

    # (2) 타구질 (bb_type 컬럼)
    df['is_batted'] = df['bb_type'].notnull()
    df['is_gb'] = (df['bb_type'] == 'ground_ball').astype(int)
    df['is_ld'] = (df['bb_type'] == 'line_drive').astype(int)
    df['is_fb'] = (df['bb_type'] == 'fly_ball').astype(int)
    df['is_popup'] = (df['bb_type'] == 'popup').astype(int)

    # (3) 타석 결과 (events 컬럼)
    df['is_pa'] = df['events'].notnull() & ~df['events'].isin(NON_PA)
    df['is_ab'] = df['is_pa'] & ~df['events'].isin(NON_AB)
    df['is_obp_pa'] = df['is_pa'] & ~df['events'].isin(NON_OBP)

    df['is_k'] = df['events'].isin(['strikeout', 'strikeout_double_play']).astype(int)
    df['is_bb'] = (df['events'] == 'walk').astype(int)
    df['is_hr'] = (df['events'] == 'home_run').astype(int)
    df['is_hit'] = df['events'].isin(HITS).astype(int)
    df['is_onbase'] = df['events'].isin(HITS + ['walk', 'intent_walk', 'hit_by_pitch']).astype(int)
    df['slg_val'] = df['events'].map(TOTAL_BASES).fillna(0).astype(int)  # 루타 수
    df['iso_val'] = df['slg_val'] - df['is_hit']                         # 루타 - 안타 (장타로 더 간 루 수)

    return df


# 형식: {'표시이름': ('값 컬럼', '분모 필터 컬럼', '분모 단위')}
# 필터가 None이면 전체 투구가 분모
STATS_MAP = {
    'Offense': {
        'Swing%': ('swing_val', None, '투구'),
        'Contact%': ('is_contact', 'is_swing', '스윙'),
        'Strikeout Rate': ('is_k', 'is_pa', 'PA'),
        'Walk Rate': ('is_bb', 'is_pa', 'PA'),
        'Home Run Rate': ('is_hr', 'is_pa', 'PA'),
        'AVG': ('is_hit', 'is_ab', 'AB'),
        'OBP': ('is_onbase', 'is_obp_pa', 'PA'),
        'SLG': ('slg_val', 'is_ab', 'AB'),
        'ISO': ('iso_val', 'is_ab', 'AB'),
        'Line Drive%': ('is_ld', 'is_batted', '타구'),
        'Ground Ball%': ('is_gb', 'is_batted', '타구'),
        'Fly Ball%': ('is_fb', 'is_batted', '타구'),
        'Popup%': ('is_popup', 'is_batted', '타구'),
    },
    'Pitching': {
        'K/PA': ('is_k', 'is_pa', 'PA'),
        'BB/PA': ('is_bb', 'is_pa', 'PA'),
        'HR/PA': ('is_hr', 'is_pa', 'PA'),
        'GB%': ('is_gb', 'is_batted', '타구'),
        'FB%': ('is_fb', 'is_batted', '타구'),
    }
}

# 카테고리별로 선수를 묶는 기준
ID_COLS = {'Offense': 'batter_season', 'Pitching': 'pitcher_season'}


def calculate_correlations():
    loader = StatcastLoader()
    df = loader.load_all_years(columns=LOAD_COLUMNS)

    if df is None: return

    print("🚀 고급 스탯 신뢰도 분석 시작 (MLB Statcast)...")
    df = prepare(df)

    results = []

    for category, metrics in STATS_MAP.items():
        id_col = ID_COLS[category]

        for stat_name, (val_col, filter_col, unit) in metrics.items():
            print(f"   📊 [{category}] {stat_name} 분석 중...")

            # 분모가 되는 이벤트만 추출 (정렬 순서는 유지됨)
            target_df = df[df[filter_col]] if filter_col else df

            for threshold in THRESHOLDS:
                halves = split_halves(target_df, id_col, val_col, threshold)
                n_players = len(halves)
                if n_players < MIN_PLAYERS: continue

                r_corrected = spearman_brown(halves[0].corr(halves[1]))
                if pd.isna(r_corrected): continue
                ci_low, ci_high = bootstrap_interval(halves)

                results.append({
                    'category': category,
                    'stat': stat_name,
                    'pa': threshold,
                    'correlation': round(r_corrected, 3),
                    'unit': unit,
                    'n_players': n_players,
                    'ci_low': round(ci_low, 3),
                    'ci_high': round(ci_high, 3),
                })

    # 저장
    output_path = os.path.join(current_dir, 'stabilization_results_v2.csv')
    pd.DataFrame(results).to_csv(output_path, index=False)
    print("✅ 모든 분석 완료! 저장됨:", output_path)

if __name__ == "__main__":
    calculate_correlations()
