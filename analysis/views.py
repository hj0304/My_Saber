# analysis/views.py
from django.shortcuts import render
import json
# Sample size를 위한
import math
import pandas as pd
import os
# 가성비 선수 지표를 위한
from .models import MlbPlayerCost
from django.db.models import Max


# ------------------------------------------------------------------------------------------------------------------------
# 데이터 파일 캐시: 요청마다 파일을 다시 읽지 않도록 읽은 결과를 메모리에 보관한다
_file_cache = {}  # {경로: (수정 시각, 읽은 결과)}

def read_cached(path, loader):
    """loader(path)의 결과를 보관해 두고, 파일이 바뀌었을 때만(수정 시각 기준) 다시 읽는다."""
    modified = os.path.getmtime(path)
    if path not in _file_cache or _file_cache[path][0] != modified:
        _file_cache[path] = (modified, loader(path))
    return _file_cache[path][1]

def load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


# ------------------------------------------------------------------------------------------------------------------------
# 강한 2번 타자
def strong_second_view(request):
    # 1. MLB 데이터 로드 (JSON 방식 - 개선됨)
    # KBO는 실데이터를 확보하면 같은 구조(teams_data, avg_data, team_list)로 all_data['kbo']에 추가
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    json_path = os.path.join(base_dir, 'analysis', 'data', 'strong_second_data.json')
    
    mlb_teams_data = {}
    mlb_avg = {}
    mlb_team_list = []

    if os.path.exists(json_path):
        try:
            data = read_cached(json_path, load_json)
            mlb_teams_data = data.get('mlb_teams_data', {})
            mlb_avg = data.get('mlb_avg', {})
            mlb_team_list = data.get('mlb_team_list', [])
        except Exception as e:
            print(f"Error loading strong second JSON: {e}")
    else:
        print("Warning: strong_second_data.json not found. Run build_strong_second.py first.")

    # 2. Context 전달
    target_years = sorted(int(year) for year in mlb_avg)  # 데이터에 있는 시즌 전부
    all_data = {
        'mlb': {'teams_data': mlb_teams_data, 'avg_data': mlb_avg, 'team_list': mlb_team_list}
    }

    context = {
        'years': json.dumps(target_years),
        'all_data': json.dumps(all_data)
    }
    
    return render(request, 'analysis/strong_second.html', context)

# ------------------------------------------------------------------------------------------------------------------------
# 선발 투수 메타 (실제 데이터 반영 버전)
MIN_CELL_GAMES = 100  # 이닝 vs 실점 비교에 쓰는 칸의 최소 경기 수

def inning_run_tradeoff(data_map):
    """
    이닝 소화와 실점 억제 중 무엇이 승률에 더 크게 작용하는지 구한다.
    표에 나오는 범위(3~9이닝, 0~7실점)에서 경기 수가 충분한 이웃 칸끼리 비교해
    '1실점을 덜 줄 때'와 '1이닝을 더 던질 때'의 평균 승률 변화(%p)를 돌려준다.
    """
    def win_rate(ip, runs):
        cell = data_map.get((ip, runs))
        if cell and 3 <= ip <= 9 and 0 <= runs <= 7 and cell['count'] >= MIN_CELL_GAMES:
            return cell['win_rate']
        return None

    run_gains, inning_gains = [], []
    for ip, runs in data_map:
        here, more_runs, more_innings = win_rate(ip, runs), win_rate(ip, runs + 1), win_rate(ip + 1, runs)
        if here is not None and more_runs is not None:
            run_gains.append(here - more_runs)
        if here is not None and more_innings is not None:
            inning_gains.append(more_innings - here)

    if not run_gains or not inning_gains:
        return None
    return {'run': sum(run_gains) / len(run_gains), 'inning': sum(inning_gains) / len(inning_gains)}

def pitcher_meta_view(request):
    # 1. JSON 파일 경로
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    json_path = os.path.join(base_dir, 'analysis', 'data', 'pitcher_meta_matrix.json')
    
    real_data = []
    seasons, games = [], 0
    effects = None  # 팀 전력을 통제한 회귀 추정 (data_science/build_pitcher_matrix.py)
    if os.path.exists(json_path):
        try:
            payload = read_cached(json_path, load_json)
            real_data = payload['matrix']
            seasons, games = payload['seasons'], payload['games']
            effects = payload.get('effects')
        except Exception as e:
            print(f"Error loading JSON: {e}")
            real_data = []

    # 2. 데이터 매핑
    data_map = {}
    for d in real_data:
        data_map[(d['ip'], d['runs'])] = {
            'win_rate': d['win_rate'],
            'count': d.get('sample_size', 0)
        }

    # 3. 히트맵 데이터 생성
    heatmap_rows = []
    for ip in range(9, 2, -1): # 9 ~ 3이닝
        row_data = {'ip': ip, 'cols': []}
        for runs in range(0, 8): # 0 ~ 7실점
            
            data = data_map.get((ip, runs))
            
            if data is None:
                # 데이터 없음 (N/A)
                row_data['cols'].append({
                    'win_rate': None,
                    'count': 0,
                    'color_type': 'none', # 색상 타입 없음
                    'opacity': 0
                })
            else:
                win_rate = data['win_rate']
                count = data['count']
                
                # [수정] 컬러 스케일 로직 (Red-Blue Diverging)
                # 50%를 기준으로 거리 계산 (0.0 ~ 1.0)
                # 예: 50% -> 0.0 (회색), 100% -> 1.0 (진한 파랑), 0% -> 1.0 (진한 빨강)
                intensity = abs(win_rate - 50) * 2 / 100.0
                
                # 최소 가시성 확보 (너무 연하지 않게 기본 0.1 추가)
                opacity = 0.1 + (intensity * 0.9)
                
                # 색상 결정
                if win_rate >= 50:
                    color_type = 'blue' # 승리 확률 높음
                else:
                    color_type = 'red'  # 승리 확률 낮음 (패배 확률 높음)

                row_data['cols'].append({
                    'runs': runs,
                    'win_rate': win_rate,
                    'count': count,
                    'color_type': color_type, # 템플릿에서 class 분기용
                    'opacity': opacity
                })
                
        heatmap_rows.append(row_data)

    context = {
        'matrix_json': json.dumps(real_data),
        'heatmap_rows': heatmap_rows,
        'seasons': seasons,
        'games': games,
        'tradeoff': inning_run_tradeoff(data_map),
        'min_cell_games': MIN_CELL_GAMES,
        'effects': effects,
    }
    
    return render(request, 'analysis/pitcher_meta.html', context)
# ------------------------------------------------------------------------------------------------------------------------
# 불펜투수 지표
def relief_metrics_view(request):
    # 1. 파일 경로 설정
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    kbo_csv_path = os.path.join(base_dir, 'analysis', 'data', 'RP_stats_KBO.csv')
    mlb_csv_path = os.path.join(base_dir, 'analysis', 'data', 'RP_stats_MLB.csv')
    
    # 2. 데이터 처리 함수
    def process_data(file_path, top_n=30):
        data_by_year = {}
        valid_years = []

        if not os.path.exists(file_path):
            print(f"File not found: {file_path}") # 디버깅용
            return {}, []

        try:
            # 한글이 포함된 CSV일 수 있으므로 encoding 주의 (utf-8-sig 또는 cp949)
            # 여기서는 일반적인 utf-8로 시도합니다. 에러 시 encoding='cp949'로 변경해보세요.
            df = pd.read_csv(file_path, encoding='utf-8')
            
            # 컬럼명 공백 제거 (혹시 모를 오류 방지)
            df.columns = df.columns.str.strip()
            
            # 연도 데이터 정수형 변환 (연도가 비어 있는 행은 제외)
            df['Year'] = pd.to_numeric(df['Year'], errors='coerce').fillna(0).astype(int)
            df = df[df['Year'] > 0]
            
            valid_years = sorted(df['Year'].unique().tolist())
            
            for year in valid_years:
                year_df = df[df['Year'] == year].copy()
                
                # WPA 기준 내림차순 정렬 후 상위 N명 추출
                year_df = year_df.sort_values(by='WPA', ascending=False).head(top_n)
                
                # 프론트엔드 전송용 리스트 변환
                players = []
                for _, row in year_df.iterrows():
                    players.append({
                        'name': row['Name'],
                        'team': row['Team'],
                        'wpa': round(float(row['WPA']), 2),
                        # gmLI가 없는 경우 0.0 처리
                        'gmli': round(float(row['gmLI']), 2) if 'gmLI' in row else 0.0,
                        'year': year
                    })
                data_by_year[year] = players
                
        except Exception as e:
            print(f"Error processing {file_path}: {e}")
            
        return data_by_year, valid_years

    # 3. 데이터 로드 (파일에 있는 시즌 전부, Top n). 가공한 결과를 보관해 두고 파일이 바뀔 때만 다시 만든다.
    def load(file_path, top_n):
        if not os.path.exists(file_path):
            return {}, []
        return read_cached(file_path, lambda path: process_data(path, top_n))

    kbo_data, kbo_years = load(kbo_csv_path, 10)
    mlb_data, mlb_years = load(mlb_csv_path, 30)

    all_data = {
        'kbo': kbo_data,
        'mlb': mlb_data
    }

    context = {
        # 각 리그별 가능한 연도 리스트를 따로 전달
        'kbo_years': json.dumps(kbo_years),
        'mlb_years': json.dumps(mlb_years),
        'all_data': json.dumps(all_data)
    }
    
    return render(request, 'analysis/relief_metrics.html', context)

# ------------------------------------------------------------------------------------------------------------------------
# 가성비 선수 지표 (dollars와 Cost per WAR)
def cost_effectiveness_view(request):
    # 데이터가 있는 시즌 목록. 연도를 고르지 않았거나 숫자가 아니면 가장 최근 시즌을 보여준다.
    years = sorted(MlbPlayerCost.objects.values_list('year', flat=True).distinct())
    latest_year = years[-1] if years else None
    try:
        selected_year = int(request.GET.get('year', latest_year))
    except (TypeError, ValueError):
        selected_year = latest_year
    selected_type = request.GET.get('type', 'batter')

    # 1. 전체 데이터 가져오기 (차트용)
    queryset = MlbPlayerCost.objects.filter(year=selected_year, player_type=selected_type)
    
    # 차트 데이터 (Scatter Plot: x=연봉, y=가치)
    scatter_data = []
    for p in queryset:
        # 연봉이나 가치가 있는 선수만
        if p.salary > 0 or p.dollars > 0:
            scatter_data.append({
                'x': p.salary,
                'y': p.dollars,
                'name': p.name,
                'team': p.team,
                'surplus': p.surplus_value
            })

    # 2. Top 30 리스트 & 비율 계산용 Max값 추출
    # Dollars 기준
    top_dollars = queryset.order_by('-dollars')[:30]
    max_dollars = top_dollars[0].dollars if top_dollars else 1
    
    # 리스트에 비율(percentage) 속성 추가 (템플릿에서 바 그래프용)
    top_dollars_list = []
    for p in top_dollars:
        p.pct = (p.dollars / max_dollars) * 100 if max_dollars else 0
        top_dollars_list.append(p)

    # Surplus 기준
    top_surplus = queryset.order_by('-surplus_value')[:30]
    max_surplus = top_surplus[0].surplus_value if top_surplus else 1
    
    top_surplus_list = []
    for p in top_surplus:
        p.pct = (p.surplus_value / max_surplus) * 100 if max_surplus else 0
        top_surplus_list.append(p)

    # 3. 한 줄 요약: 연봉보다 큰 가치를 만든 선수 수와 잉여 가치 1위
    players = list(queryset)
    summary = None
    if players:
        summary = {
            'total': len(players),
            'positive': sum(1 for p in players if p.surplus_value > 0),
            'best': max(players, key=lambda p: p.surplus_value),
        }

    context = {
        'summary': summary,
        'years': years,
        'selected_year': selected_year,
        'selected_type': selected_type,
        'top_dollars': top_dollars_list,
        'top_surplus': top_surplus_list,
        'scatter_data': json.dumps(scatter_data), # JSON으로 변환해서 전달
    }
    
    return render(request, 'analysis/cost_effectiveness.html', context)

# ------------------------------------------------------------------------------------------------------------------------
# 샘플 사이즈와 신뢰도
def sample_size_view(request):
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # 파일명 v2로 변경 확인!
    csv_path = os.path.join(base_dir, 'data_science', 'stabilization_results_v2.csv')

    context = {}
    if os.path.exists(csv_path):
        df = read_cached(csv_path, pd.read_csv)
        # JSON 변환
        context['chart_data'] = json.dumps(df.to_dict(orient='records'))
        context['data_exists'] = True
    else:
        context['data_exists'] = False

    # 평균 회귀 상수와 검증 결과 (data_science/calc_regression.py)
    regression_path = os.path.join(base_dir, 'data_science', 'regression_results.json')
    if os.path.exists(regression_path):
        regression = read_cached(regression_path, load_json)
        context['regression_data'] = json.dumps(regression)
        context['seasons'] = regression['seasons']

    return render(request, 'analysis/sample_size.html', context)
