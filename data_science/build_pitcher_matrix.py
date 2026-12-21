# data_science/build_pitcher_matrix.py
import pandas as pd
import numpy as np
import glob
import os
import re
import json
from sklearn.linear_model import LogisticRegression

# --------------------------------------------------------------------------------------
# 1. 경로 및 설정
# --------------------------------------------------------------------------------------
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(CURRENT_DIR) # 프로젝트 루트

# 데이터 경로: simulation/data/statcast_{year}.parquet
DATA_DIR = os.path.join(BASE_DIR, 'simulation', 'data')

# 결과 저장 경로: analysis/data/pitcher_meta_matrix.json
OUTPUT_DIR = os.path.join(BASE_DIR, 'analysis', 'data')
OUTPUT_FILE = os.path.join(OUTPUT_DIR, 'pitcher_meta_matrix.json')

# 수집된 시즌 전부 (statcast_{year}.parquet 파일 기준)
TARGET_YEARS = sorted(int(re.search(r'statcast_(\d{4})\.parquet$', f).group(1))
                      for f in glob.glob(os.path.join(DATA_DIR, 'statcast_*.parquet')))

# --------------------------------------------------------------------------------------
# 2. 헬퍼 함수
# --------------------------------------------------------------------------------------
def get_event_outs(event):
    """Statcast 이벤트 문자열을 아웃 카운트로 변환"""
    if pd.isna(event): return 0
    if 'triple_play' in event: return 3
    if 'double_play' in event or 'grounded_into_double_play' in event: return 2
    
    out_events = [
        'strikeout', 'field_out', 'force_out', 'sac_fly', 'sac_bunt', 
        'fielders_choice', 'fielders_choice_out', 'strikeout_double_play',
        'caught_stealing_2b', 'caught_stealing_3b', 'caught_stealing_home',
        'pickoff_caught_stealing_2b', 'pickoff_caught_stealing_3b', 
        'pickoff_caught_stealing_home', 'batter_interference'
    ]
    if 'strikeout_double_play' in event: return 2
    if event in out_events: return 1
    return 0

def add_team_strength(starts):
    """
    등판마다 자기 팀과 상대 팀의 시즌 승률을 붙인다. 그 경기 자체는 빼고 계산한다.
    (그 경기 결과가 들어간 승률로 그 경기 승패를 설명하면 안 되므로)
    starts에는 season, team, opponent, win 컬럼이 있어야 한다.
    """
    record = starts.groupby(['season', 'team'])['win'].agg(['sum', 'count'])
    own = record.reindex(pd.MultiIndex.from_frame(starts[['season', 'team']]))
    opponent = record.reindex(pd.MultiIndex.from_frame(starts[['season', 'opponent']]))

    starts = starts.copy()
    starts['team_wpct'] = (own['sum'].to_numpy() - starts['win']) / (own['count'].to_numpy() - 1)
    starts['opponent_wpct'] = (opponent['sum'].to_numpy() - (1 - starts['win'])) / (opponent['count'].to_numpy() - 1)
    return starts


def win_effects(starts, controls=()):
    """
    로지스틱 회귀(승리 ~ 실점 + 이닝 + 통제 변수)로 '1실점을 덜 줄 때'와 '1이닝을 더 던질 때'의
    평균 승률 변화(%p)를 구한다. 계수에 p(1-p)의 평균을 곱한 평균 한계 효과다.
    """
    features = starts[['runs', 'ip', *controls]]
    model = LogisticRegression(C=1e6, max_iter=1000).fit(features, starts['win'])  # C를 크게 잡아 사실상 규제 없이
    p = model.predict_proba(features)[:, 1]
    slope = (p * (1 - p)).mean() * 100
    return {'run': round(-model.coef_[0][0] * slope, 1), 'inning': round(model.coef_[0][1] * slope, 1)}


# --------------------------------------------------------------------------------------
# 3. 메인 로직
# --------------------------------------------------------------------------------------
def build_matrix():
    print(f"📂 데이터 경로: {DATA_DIR}")
    print(f"⚾ 선발 투수 승리 확률 매트릭스 생성 시작 ({TARGET_YEARS[0]}-{TARGET_YEARS[-1]})...")
    
    all_starters_data = []
    total_games = 0

    for year in TARGET_YEARS:
        file_name = f"statcast_{year}.parquet"
        file_path = os.path.join(DATA_DIR, file_name)
        
        if not os.path.exists(file_path):
            print(f"⚠️  [Skip] {year}년 데이터 파일 없음")
            continue
            
        print(f"   -> {year}년 데이터 로드 및 분석 중...", end=" ")
        
        try:
            # [수정] 정렬을 위해 'at_bat_number', 'pitch_number' 추가
            columns = [
                'game_pk', 'game_type', 'inning', 'inning_topbot', 
                'events', 'pitcher', 'post_away_score', 'post_home_score',
                'at_bat_number', 'pitch_number', 'home_team', 'away_team'
            ]
            
            # 일부 컬럼이 없을 경우를 대비해 안전하게 읽기 (try-except 보완 필요 시 사용)
            df = pd.read_parquet(file_path, columns=columns)
            
            # 정규시즌('R') 필터링
            if 'game_type' in df.columns:
                df = df[df['game_type'] == 'R']
            
            # 게임별 그룹화
            grouped = df.groupby('game_pk')
            game_count = 0
            
            for game_pk, game in grouped:
                # [핵심 수정] 데이터를 타석/투구 순서대로 정렬 (과거 -> 미래)
                # 데이터가 역순으로 저장된 경우를 바로잡음
                if 'at_bat_number' in game.columns and 'pitch_number' in game.columns:
                    game = game.sort_values(by=['at_bat_number', 'pitch_number'], ascending=[True, True])
                
                # A. 경기 결과 확인 (이제 iloc[-1]은 진짜 경기 끝!)
                last_row = game.iloc[-1]
                final_home = last_row['post_home_score']
                final_away = last_row['post_away_score']
                
                if final_home == final_away: continue # 무승부 제외

                is_home_win = final_home > final_away
                home_team, away_team = last_row['home_team'], last_row['away_team']

                # B. 선발 투수 식별
                top_1st = game[(game['inning'] == 1) & (game['inning_topbot'] == 'Top')]
                bot_1st = game[(game['inning'] == 1) & (game['inning_topbot'] == 'Bot')]

                # 1) 홈팀 선발 (Top 1st 수비)
                if not top_1st.empty:
                    starter_id = top_1st.iloc[0]['pitcher']
                    p_events = game[game['pitcher'] == starter_id]
                    
                    outs = p_events['events'].apply(get_event_outs).sum()
                    ip = outs / 3.0
                    runs_allowed = p_events['post_away_score'].max()
                    
                    all_starters_data.append({
                        'ip': ip,
                        'runs': int(runs_allowed),
                        'win': 1 if is_home_win else 0,
                        'season': year, 'team': home_team, 'opponent': away_team, 'home': 1
                    })

                # 2) 원정팀 선발 (Bot 1st 수비)
                if not bot_1st.empty:
                    starter_id = bot_1st.iloc[0]['pitcher']
                    p_events = game[game['pitcher'] == starter_id]
                    
                    outs = p_events['events'].apply(get_event_outs).sum()
                    ip = outs / 3.0
                    runs_allowed = p_events['post_home_score'].max()
                    
                    all_starters_data.append({
                        'ip': ip,
                        'runs': int(runs_allowed),
                        'win': 0 if is_home_win else 1,
                        'season': year, 'team': away_team, 'opponent': home_team, 'home': 0
                    })
                
                game_count += 1
            
            total_games += game_count
            print(f"완료 ({game_count}경기)")

        except Exception as e:
            print(f"\n❌ [Error] {year}년 처리 중 오류: {e}")

    # --------------------------------------------------------------------------------------
    # 4. 집계 및 저장
    # --------------------------------------------------------------------------------------
    if not all_starters_data:
        print("❌ 분석된 데이터가 없습니다.")
        return

    print(f"\n📊 총 {len(all_starters_data):,}명의 선발 등판 데이터 분석 완료.")
    
    df_res = pd.DataFrame(all_starters_data)
    
    df_res = add_team_strength(df_res)

    # IP 반올림
    df_res['ip_int'] = df_res['ip'].round().astype(int)
    
    # 이상치 제거
    df_res = df_res[(df_res['ip_int'] >= 1) & (df_res['ip_int'] <= 9)]
    df_res = df_res[(df_res['runs'] >= 0) & (df_res['runs'] <= 15)]

    # 승률 계산
    matrix = df_res.groupby(['ip_int', 'runs'])['win'].agg(['mean', 'count']).reset_index()
    
    output_data = []
    for _, row in matrix.iterrows():
        output_data.append({
            'ip': int(row['ip_int']),
            'runs': int(row['runs']),
            'win_rate': round(row['mean'] * 100, 1),
            'sample_size': int(row['count'])
        })
    
    # 이닝과 실점의 효과가 팀 전력 차이 때문은 아닌지 확인: 표에 나오는 범위(3~9이닝, 0~7실점)의 등판으로
    # 통제 변수 없이 / 팀 전력(자기 팀·상대 팀 시즌 승률)과 홈 경기 여부를 통제하고 각각 추정한다.
    in_table = df_res[(df_res['ip_int'] >= 3) & (df_res['runs'] <= 7)]
    effects = {
        'starts': int(len(in_table)),
        'unadjusted': win_effects(in_table),
        'adjusted': win_effects(in_table, controls=['team_wpct', 'opponent_wpct', 'home']),
    }
    print(f"   통제 전: 1실점 {effects['unadjusted']['run']:+.1f}%p, 1이닝 {effects['unadjusted']['inning']:+.1f}%p"
          f" | 팀 전력·홈 통제 후: 1실점 {effects['adjusted']['run']:+.1f}%p, 1이닝 {effects['adjusted']['inning']:+.1f}%p")

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump({'seasons': TARGET_YEARS, 'games': total_games, 'matrix': output_data, 'effects': effects}, f, indent=4)
        
    print(f"✅ 결과 파일 저장 완료: {OUTPUT_FILE}")

if __name__ == "__main__":
    build_matrix()