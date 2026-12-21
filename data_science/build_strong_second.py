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
기존 칸의 (wOBA / 리그 wOBA, 구장 계수) -> wRC+ 관계를 직선으로 맞춰 추정하고
'wrc_estimated' 표시를 남긴다. 구장 계수는 Statcast의 경기별 득점으로 직접 구한다.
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
                'batter', 'events', 'post_home_score', 'post_away_score']

# Statcast 팀 코드 -> 기존 JSON(FanGraphs)의 팀 코드
TEAM_CODES = {'AZ': 'ARI', 'CWS': 'CHW', 'KC': 'KCR', 'SD': 'SDP', 'SF': 'SFG', 'TB': 'TBR', 'WSH': 'WSN'}

# wOBA 선형 가중치 (근삿값, 전 시즌 공통). wRC+ 추정에는 리그 평균 대비 비율만 쓰므로 고정값으로 충분하다.
# Statcast의 woba_value 컬럼은 실책 출루에도 값을 줘서 FanGraphs wRC+와 더 어긋나기 때문에 쓰지 않는다.
WOBA_WEIGHTS = {'walk': 0.69, 'hit_by_pitch': 0.72, 'single': 0.88, 'double': 1.25, 'triple': 1.58, 'home_run': 2.03}
# wOBA 분모(AB + BB - IBB + SF + HBP)에서 빠지는 타석
NON_WOBA = ['intent_walk', 'sac_bunt', 'sac_bunt_double_play', 'catcher_interf']

# 기존 연도와 비교했을 때 이보다 크게 어긋나면 저장하지 않고 멈춘다
MAX_MEAN_OPS_DIFF = 0.002

# 구장 계수를 낼 때 쓰는 시즌 수 (해당 시즌 포함)
PARK_WINDOW = 3
# 홈구장을 옮긴 팀과 새 구장에서 맞은 첫 시즌. 그 이전 시즌은 구장 계수 계산에 쓰지 않는다.
# (애슬레틱스의 2025년 이전은 팀 코드가 OAK -> ATH로 바뀌어 저절로 제외된다)
PARK_MOVES = {'ATL': [2017], 'TEX': [2020], 'TOR': [2020, 2021, 2022], 'TBR': [2025, 2026]}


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


def game_runs(df):
    """경기별 홈 팀(home), 원정 팀(away), 양 팀 합계 득점(runs)."""
    last = df.sort_values(['game_pk', 'at_bat_number', 'pitch_number']).groupby('game_pk').tail(1)
    return pd.DataFrame({
        'home': last['home_team'].replace(TEAM_CODES),
        'away': last['away_team'].replace(TEAM_CODES),
        'runs': last['post_home_score'] + last['post_away_score'],
    })


def park_factors(games, year):
    """
    year 시즌의 팀별 구장 계수: 최근 PARK_WINDOW 시즌의 (홈 경기 경기당 득점) / (원정 경기 경기당 득점).
    양 팀 득점을 합쳐서 보므로 팀 전력은 상쇄되고 구장이 득점에 주는 영향이 남는다. 1보다 크면 타자에게 유리한 구장이다.
    games: 경기별 year, home, away, runs
    """
    factors = {}
    for team in games.loc[games['year'] == year, 'home'].unique():
        first = max([year - PARK_WINDOW + 1] + [moved for moved in PARK_MOVES.get(team, []) if moved <= year])
        recent = games[games['year'].between(first, year)]
        home_runs = recent.loc[recent['home'] == team, 'runs'].mean()
        away_runs = recent.loc[recent['away'] == team, 'runs'].mean()
        factors[team] = home_runs / away_runs
    return factors


def fit_wrc(check):
    """wRC+ = 절편 + a x (wOBA / 리그 wOBA) + b x (구장 계수 - 1) 을 최소제곱으로 맞춘 계수 [절편, a, b]."""
    features = np.column_stack([np.ones(len(check)), check['relative_woba'], check['park']])
    return np.linalg.lstsq(features, check['wrc'], rcond=None)[0]


def predict_wrc(coefficients, relative_woba, park):
    intercept, slope, park_slope = coefficients
    return intercept + slope * relative_woba + park_slope * park


def held_out_errors(check):
    """
    추정식의 오차를 시즌 단위 교차 검증으로 구한다: 한 시즌을 빼고 식을 맞춘 뒤 그 시즌의 FanGraphs 값과 비교한다.
    반환: 칸별 (추정값 - 실제값), check와 같은 순서
    """
    errors = pd.Series(index=check.index, dtype=float)
    for year in check['year'].unique():
        held_out = check['year'] == year
        coefficients = fit_wrc(check[~held_out])
        test = check[held_out]
        errors[held_out] = predict_wrc(coefficients, test['relative_woba'], test['park']) - test['wrc']
    return errors


def needs_fill(cell):
    """JSON에 없는 칸이거나, 이 스크립트가 wRC+를 추정해 채운 칸이면 다시 계산한다. (FanGraphs 값이 있는 칸은 그대로 둔다)"""
    return cell is None or cell.get('wrc_estimated', False)


def compute_year(year):
    """한 시즌의 팀·타순별 기록, 타순별 최다 출장 선수 기록, 리그 wOBA, 경기별 득점을 계산한다."""
    path = os.path.join(STATCAST_DIR, f'statcast_{year}.parquet')
    df = pd.read_parquet(path, columns=LOAD_COLUMNS)
    pa = assign_batting_order(df)
    games = game_runs(df).assign(year=year)
    if year < 2025:
        # Statcast는 과거 시즌의 애슬레틱스도 ATH로 표기하지만 기존 JSON은 2024년까지 OAK
        pa['team'] = pa['team'].replace({'ATH': 'OAK'})
        games[['home', 'away']] = games[['home', 'away']].replace({'ATH': 'OAK'})

    teams = batting_lines(pa, ['team', 'slot'])

    players = batting_lines(pa, ['team', 'slot', 'batter']).reset_index()
    players = players.sort_values('pa', ascending=False).drop_duplicates(['team', 'slot'])
    players = players.set_index(['team', 'slot'])

    league_woba = pa['events'].map(WOBA_WEIGHTS).fillna(0).sum() / (~pa['events'].isin(NON_WOBA)).sum()
    return teams, players, league_woba, games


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


def compare_with_existing(existing, computed, parks):
    """기존 JSON에 있는 연도의 값과 Statcast 계산값을 팀·타순 단위로 비교한다. parks: {시즌: {팀: 구장 계수}}"""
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
                    'team': team,
                    'year': int(year),
                    'pa_diff': new['pa'] - old['team_pa'],
                    'ops_diff': new['ops'] - old['team_ops'],
                    'relative_woba': new['woba'] / league_woba,
                    'park': parks[int(year)][team] - 1,
                    'wrc': old['team_wrc'],
                })
    return pd.DataFrame(rows)


def build_strong_second_data():
    print("⚾ 타순별 공격력 데이터 생성 시작 (Statcast 기반)...")

    with open(OUTPUT_FILE, 'r', encoding='utf-8') as f:
        output = json.load(f)

    files = glob.glob(os.path.join(STATCAST_DIR, 'statcast_*.parquet'))
    years = sorted(int(re.search(r'statcast_(\d{4})', f).group(1)) for f in files)

    computed, games = {}, []
    for year in years:
        print(f"   -> {year}년 계산 중...")
        *computed[year], year_games = compute_year(year)
        games.append(year_games)
    games = pd.concat(games)
    parks = {year: park_factors(games, year) for year in years}

    # 1) 검증: 기존 연도에서 Statcast 계산값이 FanGraphs 값을 재현하는지
    check = compare_with_existing(output, computed, parks)
    if check.empty:
        sys.exit("❌ FanGraphs 값이 있는 시즌(2016~2025)의 Statcast 파일이 없어 검증과 wRC+ 추정을 할 수 없습니다.")
    print(f"🔎 기존 값과 비교 (팀·타순 {len(check):,}칸)")
    print(f"   PA 일치: {(check['pa_diff'] == 0).mean() * 100:.1f}% (최대 차이 {check['pa_diff'].abs().max():.0f})")
    print(f"   OPS 차이: 평균 {check['ops_diff'].abs().mean():.4f}, 최대 {check['ops_diff'].abs().max():.4f}")
    if check['ops_diff'].abs().mean() > MAX_MEAN_OPS_DIFF:
        sys.exit("❌ 기존 값과 차이가 커서 저장하지 않습니다. Statcast 컬럼이나 이벤트 정의가 바뀌었는지 확인하세요.")

    # 2) wRC+ 추정식: wRC+ = 절편 + a x (wOBA / 리그 wOBA) + b x (구장 계수 - 1)
    coefficients = fit_wrc(check)
    print(f"   wRC+ 추정식: {coefficients[0]:.1f} + {coefficients[1]:.1f} x (wOBA / 리그 wOBA) "
          f"{coefficients[2]:+.1f} x (구장 계수 - 1)")
    # 구장 보정이 실제로 오차를 줄이는지: 구장 항을 0으로 둔 식과 시즌 단위 교차 검증으로 비교
    for label, errors in [('구장 보정 없음', held_out_errors(check.assign(park=0.0))), ('구장 보정', held_out_errors(check))]:
        team_bias = errors.groupby(check['team']).mean()
        print(f"   {label}: 평균 오차 {errors.abs().mean():.2f}, "
              f"팀별 치우침 최대 {team_bias.abs().max():.1f} ({team_bias.abs().idxmax()})")

    # 3) JSON에 없는 칸과 추정값으로 채웠던 칸을 계산한다
    added = {}
    for year in years:
        teams, players, league_woba = computed[year]
        year_key = str(year)
        missing = [(team, slot) for team, slot in teams.index
                   if needs_fill(output['mlb_teams_data'].get(team, {}).get(year_key, {}).get(str(slot)))]
        if not missing:
            continue

        names = fetch_player_names(players.loc[missing, 'batter'].unique())

        def estimate_wrc(woba, team):
            return round(float(predict_wrc(coefficients, woba / league_woba, parks[year][team] - 1)), 1)

        for team, slot in missing:
            line, player = teams.loc[(team, slot)], players.loc[(team, slot)]
            output['mlb_teams_data'].setdefault(team, {}).setdefault(year_key, {})[str(slot)] = {
                'team_ops': round(float(line['ops']), 3),
                'team_wrc': estimate_wrc(line['woba'], team),
                'team_pa': int(line['pa']),
                'player_name': names.get(int(player['batter']), 'Unknown'),
                'player_pa': int(player['pa']),
                'player_ops': round(float(player['ops']), 3),
                'player_wrc': estimate_wrc(player['woba'], team),
                'wrc_estimated': True,
            }

        year_avg = output['mlb_avg'].setdefault(year_key, {})
        for slot, group in teams.reset_index().groupby('slot'):
            if needs_fill(year_avg.get(str(slot))):
                year_avg[str(slot)] = {
                    'ops': round(float(group['ops'].mean()), 3),
                    'wrc_plus': round(float(np.mean([estimate_wrc(woba, team) for woba, team in zip(group['woba'], group['team'])])), 1),
                    'wrc_estimated': True,
                }

        added[year] = len(missing)
        print(f"   -> {year}년: 팀·타순 {len(missing)}칸 계산")

    output['mlb_team_list'] = sorted(output['mlb_teams_data'].keys())

    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(output, f, indent=4)

    print(f"✅ 저장 완료: {OUTPUT_FILE} (추가: {added or '없음'})")


if __name__ == "__main__":
    build_strong_second_data()
