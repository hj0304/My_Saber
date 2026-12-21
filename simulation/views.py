# simulation/views.py
from django.shortcuts import render
import pandas as pd
import json
import os
from django.conf import settings
# 모든 시즌 + 대용량을 위한
from .models import PitchData
from .tunneling import tunneling_pairs
from analysis.views import load_json, read_cached
from bisect import bisect_left
from django.core.cache import cache
from django.db.models import Count
import random
import unicodedata

def get_pitch_counts():
    """DB에 있는 투수별 투구 수 {이름: 개수} (이름순). 투구 테이블 전체를 훑는 조회라 한 시간 동안 보관한다."""
    counts = cache.get('pitch_counts')
    if counts is None:
        rows = PitchData.objects.values_list('player_name').annotate(n=Count('id')).order_by('player_name')
        counts = dict(rows)
        cache.set('pitch_counts', counts, 60 * 60)
    return counts

def normalize_name(text):
    """검색 비교용으로 악센트를 떼고 소문자로 바꾼다. (Díaz -> diaz)"""
    return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()

def find_pitcher(query, names):
    """
    검색어의 단어가 모두 이름에 들어 있는 첫 번째 투수를 찾는다.
    DB의 이름은 'Ohtani, Shohei' 형식이지만 'shohei ohtani'처럼 순서나 대소문자가 달라도 찾는다.
    """
    words = normalize_name(query).replace(',', ' ').split()
    if not words:
        return None
    for name in names:
        target = normalize_name(name)
        if all(word in target for word in words):
            return name
    return None

# 터널링 리그 기준과 검증 결과 (data_science/build_tunneling.py)
TUNNELING_RESULTS = os.path.join(settings.BASE_DIR, 'data_science', 'tunneling_results.json')

def add_league_rank(pairs, league_ratios):
    """
    구종 조합마다, 같은 조합을 던지는 투수들 가운데 비율이 상위 몇 %인지(top_percent) 붙인다.
    league_ratios는 {'FF-SL': [정렬된 비율, ...]} 형식이고, 비교 대상이 없는 조합은 None이 된다.
    """
    for pair in pairs:
        league = league_ratios.get(f"{pair['pitch_a']}-{pair['pitch_b']}")
        if league and pair['ratio'] is not None:
            higher_or_equal = len(league) - bisect_left(league, pair['ratio'])
            pair['top_percent'] = max(1, round(higher_or_equal / len(league) * 100))
        else:
            pair['top_percent'] = None
    return pairs

def pitch_tunnel_view(request):
    # 1. 검색어 확인
    query_pitcher = request.GET.get('pitcher')
    
    target_pitcher_name = ""
    pitch_data = []
    tunneling = []

    # 2. 투수 선정 로직
    pitch_counts = get_pitch_counts()
    pitcher_names = list(pitch_counts)
    if query_pitcher:
        # 검색어가 있으면 이름 목록에서 찾기 (투구 테이블을 LIKE로 훑지 않는다)
        target_pitcher_name = find_pitcher(query_pitcher, pitcher_names) or ""
    elif pitcher_names:
        # 검색어가 없으면(초기 접속) -> 랜덤 투수 선정
        # 투구 하나를 무작위로 뽑는 것과 같게, 많이 던진 투수일수록 잘 뽑히도록 투구 수로 가중치를 준다
        target_pitcher_name = random.choices(pitcher_names, weights=pitch_counts.values())[0]

    # 3. 데이터 조회 (선정된 투수의 데이터 가져오기)
    if target_pitcher_name:
        queryset = PitchData.objects.filter(player_name=target_pitcher_name)
        
        # 데이터가 너무 많으면 최신순 300개 -> 랜덤 섞기
        count = queryset.count()
        limit = 300
        
        if count > limit:
            # 최신 500개 중 300개 랜덤 샘플링 (다양성 확보)
            data_list = list(queryset.values().order_by('-game_date')[:500])
            pitch_data = random.sample(data_list, limit)
        else:
            data_list = list(queryset.values())
            pitch_data = data_list

        # 구종 쌍 터널링 지표 (화면에 보낼 표본이 아니라 불러온 투구 전부로 계산)
        tunneling = tunneling_pairs(data_list)

    else:
        # DB가 비어있거나 검색 결과가 없는 경우
        print("No pitcher found.")
        target_pitcher_name = "Not Found"

    tunneling_validation = None
    if os.path.exists(TUNNELING_RESULTS):
        results = read_cached(TUNNELING_RESULTS, load_json)
        add_league_rank(tunneling, results['baseline']['ratios'])
        tunneling_validation = results['validation']
        # 판단 지점 거리의 계수는 '멀수록'의 변화라 음수다. 화면에는 '가까울수록'의 변화로 보여준다.
        tunneling_validation = {**tunneling_validation, 'closer_gain': -tunneling_validation['effect_decision']}

    context = {
        'pitch_data': json.dumps(pitch_data, default=str), # 날짜 등 직렬화
        'target_pitcher': target_pitcher_name,
        'tunneling': tunneling,
        'tunneling_validation': tunneling_validation,
        'pitcher_names': pitcher_names,  # 검색창 자동완성용
    }
    
    return render(request, 'simulation/pitch_tunnel.html', context)