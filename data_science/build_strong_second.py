# data_science/build_strong_second.py
"""
타순별 공격력 데이터 생성 -> analysis/data/strong_second_data.json

Statcast 투구 데이터에서 타순을 직접 계산한다.
타순은 순환하고 대타는 교체된 선수의 자리를 잇기 때문에,
한 팀의 경기 내 k번째 타석은 항상 타순 ((k-1) % 9) + 1 이다.

JSON에 이미 있는 칸(FanGraphs Splits Leaderboard에서 만든 값)은 그대로 두고,
그 값과 Statcast 계산값을 비교해 방법을 검증한 뒤 JSON에 없는 칸만 채운다.
(새 시즌 전체, 또는 원본 파일이 빠져 있던 기존 시즌의 타순)

wRC+는 구장 보정이 필요해 Statcast만으로는 계산할 수 없다. 새로 채우는 칸은
기존 칸의 (wOBA / 리그 wOBA) -> wRC+ 관계를 직선으로 맞춰 추정하고
'wrc_estimated' 표시를 남긴다.
"""
import glob
import json
import os
import re
import sys
import unicodedata

import numpy as np
import pandas as pd
import requests

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.append(CURRENT_DIR)
from calc_stabilization import HITS, NON_AB, NON_OBP, NON_PA, TOTAL_BASES

BASE_DIR = os.path.dirname(CURRENT_DIR)  # 프로젝트 루트
STATCAST_DIR = os.path.join(BASE_DIR, 'simulation', 'data')
OUTPUT_FILE = os.path.join(BASE_DIR, 'analysis', 'data', 'strong_second_data.json')

LOAD_COLUMNS = ['game_pk', 'at_bat_number', 'pitch_number', 'inning_topbot', 'home_team', 'away_team',
                'batter', 'events']

# Statcast 팀 코드 -> 기존 JSON(FanGraphs)의 팀 코드
TEAM_CODES = {'AZ': 'ARI', 'CWS': 'CHW', 'KC': 'KCR', 'SD': 'SDP', 'SF': 'SFG', 'TB': 'TBR', 'WSH': 'WSN'}

# wOBA 선형 가중치 (근삿값, 전 시즌 공통). wRC+ 추정에는 리그 평균 대비 비율만 쓰므로 고정값으로 충분하다.
# Statcast의 woba_value 컬럼은 실책 출루에도 값을 줘서 FanGraphs wRC+와 더 어긋나기 때문에 쓰지 않는다.
WOBA_WEIGHTS = {'walk': 0.69, 'hit_by_pitch': 0.72, 'single': 0.88, 'double': 1.25, 'triple': 1.58, 'home_run': 2.03}
# wOBA 분모(AB + BB - IBB + SF + HBP)에서 빠지는 타석
NON_WOBA = ['intent_walk', 'sac_bunt', 'sac_bunt_double_play', 'catcher_interf']

# 기존 연도와 비교했을 때 이보다 크게 어긋나면 저장하지 않고 멈춘다
MAX_MEAN_OPS_DIFF = 0.002


def assign_batting_order(df):
    """투구 데이터를 타석 단위로 줄이고 공격 팀(team)과 타순(slot)을 붙인다."""
    df = df.sort_values(['game_pk', 'at_bat_number', 'pitch_number'])
    pa = df.groupby(['game_pk', 'at_bat_number'], sort=False).tail(1)
    # 주자 아웃으로 이닝이 끝난 타석(truncated_pa)은 타순이 넘어가지 않으므로 제외
    pa = pa[pa['events'].notna() & ~pa['events'].isin(NON_PA)].copy()

    pa['team'] = np.where(pa['inning_topbot'] == 'Top', pa['away_team'], pa['home_team'])
    pa['team'] = pa['team'].replace(TEAM_CODES)
    pa['slot'] = pa.groupby(['game_pk', 'team']).cumcount() % 9 + 1
    return pa


def batting_lines(pa, by):
    """타석 데이터를 by 기준으로 묶어 PA, OPS, wOBA를 계산한다."""
    events = pa['events']
    counts = pd.DataFrame({
        'pa': 1,
        'ab': ~events.isin(NON_AB),
        'obp_pa': ~events.isin(NON_OBP),  # 출루율 분모 (AB + BB + HBP + SF)
        'on_base': events.isin(HITS + ['walk', 'intent_walk', 'hit_by_pitch']),
        'total_bases': events.map(TOTAL_BASES).fillna(0),
        'woba_num': events.map(WOBA_WEIGHTS).fillna(0),
        'woba_den': ~events.isin(NON_WOBA),
    }, index=pa.index).astype(float)

    lines = counts.groupby([pa[col] for col in by]).sum()
    lines['ops'] = lines['on_base'] / lines['obp_pa'] + lines['total_bases'] / lines['ab']
    lines['woba'] = lines['woba_num'] / lines['woba_den']
    return lines


def compute_year(year):
    """한 시즌의 팀·타순별 기록, 타순별 최다 출장 선수 기록, 리그 wOBA를 계산한다."""
    path = os.path.join(STATCAST_DIR, f'statcast_{year}.parquet')
    pa = assign_batting_order(pd.read_parquet(path, columns=LOAD_COLUMNS))
    if year < 2025:
        # Statcast는 과거 시즌의 애슬레틱스도 ATH로 표기하지만 기존 JSON은 2024년까지 OAK
        pa['team'] = pa['team'].replace({'ATH': 'OAK'})

    teams = batting_lines(pa, ['team', 'slot'])

    players = batting_lines(pa, ['team', 'slot', 'batter']).reset_index()
    players = players.sort_values('pa', ascending=False).drop_duplicates(['team', 'slot'])
    players = players.set_index(['team', 'slot'])

    league_woba = pa['events'].map(WOBA_WEIGHTS).fillna(0).sum() / (~pa['events'].isin(NON_WOBA)).sum()
    return teams, players, league_woba


def fetch_player_names(player_ids):
    """MLB Stats API로 선수 ID -> 이름을 조회한다. 기존 연도와 표기를 맞추려고 악센트는 뗀다."""
    response = requests.get('https://statsapi.mlb.com/api/v1/people',
                            params={'personIds': ','.join(str(int(i)) for i in player_ids)}, timeout=30)
    response.raise_for_status()

    names = {}
    for person in response.json()['people']:
        ascii_name = unicodedata.normalize('NFKD', person['fullName']).encode('ascii', 'ignore').decode()
        names[person['id']] = ascii_name
    return names


def compare_with_existing(existing, computed):
    """기존 JSON에 있는 연도의 값과 Statcast 계산값을 팀·타순 단위로 비교한다."""
    rows = []
    for team, by_year in existing['mlb_teams_data'].items():
        for year, by_slot in by_year.items():
            if int(year) not in computed:
                continue
            teams, _, league_woba = computed[int(year)]
            for slot, old in by_slot.items():
                key = (team, int(slot))
                if key not in teams.index or old.get('wrc_estimated'):  # 이 스크립트가 채운 칸은 비교 대상이 아님
                    continue
                new = teams.loc[key]
                rows.append({
                    'pa_diff': new['pa'] - old['team_pa'],
                    'ops_diff': new['ops'] - old['team_ops'],
                    'relative_woba': new['woba'] / league_woba,
                    'wrc': old['team_wrc'],
                })
    return pd.DataFrame(rows)


def build_strong_second_data():
    print("⚾ 타순별 공격력 데이터 생성 시작 (Statcast 기반)...")

    with open(OUTPUT_FILE, 'r', encoding='utf-8') as f:
        output = json.load(f)

    files = glob.glob(os.path.join(STATCAST_DIR, 'statcast_*.parquet'))
    years = sorted(int(re.search(r'statcast_(\d{4})', f).group(1)) for f in files)

    computed = {}
    for year in years:
        print(f"   -> {year}년 계산 중...")
        computed[year] = compute_year(year)

    # 1) 검증: 기존 연도에서 Statcast 계산값이 FanGraphs 값을 재현하는지
    check = compare_with_existing(output, computed)
    if check.empty:
        sys.exit("❌ FanGraphs 값이 있는 시즌(2016~2025)의 Statcast 파일이 없어 검증과 wRC+ 추정을 할 수 없습니다.")
    print(f"🔎 기존 값과 비교 (팀·타순 {len(check):,}칸)")
    print(f"   PA 일치: {(check['pa_diff'] == 0).mean() * 100:.1f}% (최대 차이 {check['pa_diff'].abs().max():.0f})")
    print(f"   OPS 차이: 평균 {check['ops_diff'].abs().mean():.4f}, 최대 {check['ops_diff'].abs().max():.4f}")
    if check['ops_diff'].abs().mean() > MAX_MEAN_OPS_DIFF:
        sys.exit("❌ 기존 값과 차이가 커서 저장하지 않습니다. Statcast 컬럼이나 이벤트 정의가 바뀌었는지 확인하세요.")

    # 2) wRC+ 추정식: wRC+ = intercept + slope * (wOBA / 리그 wOBA)
    slope, intercept = np.polyfit(check['relative_woba'], check['wrc'], 1)
    estimate_error = (intercept + slope * check['relative_woba'] - check['wrc']).abs().mean()
    print(f"   wRC+ 추정식: {intercept:.1f} + {slope:.1f} x (wOBA / 리그 wOBA), 평균 오차 {estimate_error:.1f}")

    # 3) JSON에 없는 팀·타순 칸만 채운다
    added = {}
    for year in years:
        teams, players, league_woba = computed[year]
        year_key = str(year)
        missing = [(team, slot) for team, slot in teams.index
                   if str(slot) not in output['mlb_teams_data'].get(team, {}).get(year_key, {})]
        if not missing:
            continue

        names = fetch_player_names(players.loc[missing, 'batter'].unique())

        def estimate_wrc(woba):
            return round(float(intercept + slope * woba / league_woba), 1)

        for team, slot in missing:
            line, player = teams.loc[(team, slot)], players.loc[(team, slot)]
            output['mlb_teams_data'].setdefault(team, {}).setdefault(year_key, {})[str(slot)] = {
                'team_ops': round(float(line['ops']), 3),
                'team_wrc': estimate_wrc(line['woba']),
                'team_pa': int(line['pa']),
                'player_name': names.get(int(player['batter']), 'Unknown'),
                'player_pa': int(player['pa']),
                'player_ops': round(float(player['ops']), 3),
                'player_wrc': estimate_wrc(player['woba']),
                'wrc_estimated': True,
            }

        year_avg = output['mlb_avg'].setdefault(year_key, {})
        for slot, group in teams.reset_index().groupby('slot'):
            if str(slot) not in year_avg:
                year_avg[str(slot)] = {
                    'ops': round(float(group['ops'].mean()), 3),
                    'wrc_plus': round(float(group['woba'].map(estimate_wrc).mean()), 1),
                    'wrc_estimated': True,
                }

        added[year] = len(missing)
        print(f"   -> {year}년: 팀·타순 {len(missing)}칸 추가")

    output['mlb_team_list'] = sorted(output['mlb_teams_data'].keys())

    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(output, f, indent=4)

    print(f"✅ 저장 완료: {OUTPUT_FILE} (추가: {added or '없음'})")


if __name__ == "__main__":
    build_strong_second_data()
