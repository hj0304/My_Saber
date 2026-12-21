# data_science/import_pitch_data.py
"""
피칭 시뮬레이터용 투구 데이터를 DB(PitchData)에 다시 채운다.

최근 두 시즌의 Statcast parquet에서 투수별 '가장 최근 500구'만 넣는다.
시뮬레이터 화면이 투수당 최근 500구까지만 쓰기 때문에 화면은 같고 DB 크기만 줄어든다.
"""
import glob
import os
import sys

import django
import numpy as np
import pandas as pd

# ------------------------------------------------------------------
# Django 환경 설정
# ------------------------------------------------------------------
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(CURRENT_DIR)
sys.path.append(BASE_DIR)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.db import connection, transaction

from simulation.models import PitchData

STATCAST_DIR = os.path.join(BASE_DIR, 'simulation', 'data')
SEASONS = 2              # 최근 몇 시즌에서 고를지
PITCHES_PER_PITCHER = 500

PITCH_COLUMNS = [
    'player_name', 'game_date', 'p_throws', 'pitch_type',
    'release_speed', 'release_pos_x', 'release_pos_y', 'release_pos_z',
    'vx0', 'vy0', 'vz0', 'ax', 'ay', 'az',
    'sz_top', 'sz_bot', 'pfx_x', 'pfx_z',
    'release_spin_rate', 'plate_x', 'plate_z'
]
# 궤적을 그리는 데 꼭 필요한 값. 하나라도 비면 화면에서 쓸 수 없다.
TRAJECTORY_COLUMNS = ['release_pos_x', 'release_pos_y', 'release_pos_z',
                      'vx0', 'vy0', 'vz0', 'ax', 'ay', 'az', 'plate_x', 'plate_z']
ORDER_COLUMNS = ['game_date', 'game_pk', 'at_bat_number', 'pitch_number']
TEAM_COLUMNS = ['home_team', 'away_team', 'inning_topbot']


def select_recent_pitches(df, per_pitcher=PITCHES_PER_PITCHER):
    """궤적 값이 모두 있는 투구 중에서 투수(pitcher ID)별 가장 최근 per_pitcher개를 고른다."""
    df = df.dropna(subset=['player_name'] + TRAJECTORY_COLUMNS)
    df = df.sort_values(ORDER_COLUMNS)
    return df.groupby('pitcher').tail(per_pitcher)


def disambiguate_names(pitches):
    """
    모델은 투수를 이름으로 구분하므로, 이름이 같은 다른 투수(pitcher ID가 다름)는
    이름 뒤에 가장 최근 소속 팀을 붙여 구분한다. 예: 'Marte, Yunior (SF)'
    pitches는 시간순으로 정렬되어 있어야 한다.
    """
    shared = pitches.groupby('player_name')['pitcher'].transform('nunique') > 1
    if not shared.any():
        return pitches

    pitches = pitches.copy()
    # 투구한 팀: 초(Top)에는 홈 팀이, 말(Bot)에는 원정 팀이 수비한다
    team = pitches['home_team'].where(pitches['inning_topbot'] == 'Top', pitches['away_team'])
    last_team = team.groupby(pitches['pitcher']).transform('last')
    pitches.loc[shared, 'player_name'] = pitches.loc[shared, 'player_name'] + ' (' + last_team[shared] + ')'
    return pitches


def import_data():
    files = sorted(glob.glob(os.path.join(STATCAST_DIR, 'statcast_*.parquet')))[-SEASONS:]
    if not files:
        print(f"❌ Statcast 파일을 찾을 수 없습니다: {STATCAST_DIR}")
        return

    print(f"🚀 시뮬레이터 DB 재생성 시작... (파일: {', '.join(os.path.basename(f) for f in files)})")
    columns = PITCH_COLUMNS + ['pitcher', 'game_pk', 'at_bat_number', 'pitch_number'] + TEAM_COLUMNS
    df = pd.concat([pd.read_parquet(f, columns=columns) for f in files], ignore_index=True)

    pitches = disambiguate_names(select_recent_pitches(df))

    renamed = sorted(name for name in pitches['player_name'].unique() if name.endswith(')'))
    if renamed:
        print(f"   -> 이름이 같은 투수를 팀으로 구분: {renamed}")
    ids_per_name = pitches.groupby('player_name')['pitcher'].nunique()
    if (ids_per_name > 1).any():
        print(f"⚠️ 여전히 이름이 같은 투수가 있습니다 (투구가 합쳐짐): {list(ids_per_name[ids_per_name > 1].index)}")

    pitches = pitches[PITCH_COLUMNS].copy()
    pitches['game_date'] = pd.to_datetime(pitches['game_date']).dt.date
    records = pitches.astype(object).replace({np.nan: None}).to_dict('records')

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f'DELETE FROM {PitchData._meta.db_table}')
        PitchData.objects.bulk_create([PitchData(**row) for row in records], batch_size=999)

    with connection.cursor() as cursor:
        cursor.execute('VACUUM')  # 지운 만큼 DB 파일 크기를 실제로 줄인다

    print(f"✅ 저장 완료: 투수 {pitches['player_name'].nunique():,}명, 투구 {len(records):,}개 "
          f"({pitches['game_date'].min()} ~ {pitches['game_date'].max()})")


if __name__ == "__main__":
    import_data()
