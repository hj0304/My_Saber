# simulation/tunneling.py
"""
구종 쌍의 터널링 지표.

두 구종이 타자가 스윙을 결정해야 하는 지점(판단 지점)까지는 비슷한 길로 오다가
홈플레이트에서 크게 갈라질수록 타자가 구분하기 어렵다.
구종별 평균 궤적을 기준으로, 판단 지점과 홈플레이트에서 두 구종이 얼마나 떨어져 있는지 계산한다.

평균 궤적을 쓰기 때문에 투수가 구종마다 다른 코스를 노리는 효과가 함께 들어 있다.
"""
import math
from itertools import combinations

DECISION_Y_FT = 23.8   # 판단 지점: 홈플레이트 23.8ft 앞 (Baseball Prospectus의 tunnel point)
PLATE_Y_FT = 17 / 12   # 홈플레이트 앞면. 터널링에서 '홈플레이트 위치'로 쓰는 평면
PLATE_MIDDLE_Y_FT = 8.5 / 12  # 홈플레이트 중앙
MIDDLE_PLANE_SINCE = 2026     # 이 시즌부터 Statcast의 plate_x, plate_z는 앞면이 아니라 중앙에서 측정된다 (ABS 존)
STATCAST_Y0_FT = 50    # Statcast의 vx0, vy0, vz0가 측정되는 지점
MIN_PITCHES = 15       # 이보다 적게 던진 구종은 평균 궤적이 불안정해 제외

REQUIRED_FIELDS = ['pitch_type', 'vx0', 'vy0', 'vz0', 'ax', 'ay', 'az', 'plate_x', 'plate_z']


def time_to_y(pitch, y):
    """y=50ft 지점을 지난 뒤 y 지점에 닿기까지 걸리는 시간(초). 등가속도 운동 50 + vy0*t + ay*t²/2 = y 의 해."""
    vy0, ay = pitch['vy0'], pitch['ay']
    return (-vy0 - math.sqrt(vy0 ** 2 - 2 * ay * (STATCAST_Y0_FT - y))) / ay


def measured_plate_y(pitch):
    """Statcast가 이 투구의 plate_x, plate_z를 측정한 평면의 y(ft). 2025년까지는 홈플레이트 앞면, 2026년부터는 중앙이다."""
    game_date = pitch.get('game_date')
    if game_date and game_date.year >= MIDDLE_PLANE_SINCE:
        return PLATE_MIDDLE_Y_FT
    return PLATE_Y_FT


def position_at(pitch, y):
    """투구가 y 지점을 지날 때의 (x, z) 위치(ft). 실측된 홈플레이트 통과 위치에서 거꾸로 계산한다."""
    t, t_plate = time_to_y(pitch, y), time_to_y(pitch, measured_plate_y(pitch))
    x = pitch['plate_x'] - pitch['vx0'] * (t_plate - t) - pitch['ax'] * (t_plate ** 2 - t ** 2) / 2
    z = pitch['plate_z'] - pitch['vz0'] * (t_plate - t) - pitch['az'] * (t_plate ** 2 - t ** 2) / 2
    return x, z


def tunneling_pairs(pitches, min_pitches=MIN_PITCHES):
    """
    구종 쌍마다 판단 지점 거리와 홈플레이트 거리(인치), 그 비율(홈플레이트 / 판단 지점)을 구한다.
    비율이 클수록 늦게 갈라지는 조합이다. 비율이 큰 순서로 정렬해 돌려준다.
    """
    by_type = {}
    for pitch in pitches:
        if any(pitch.get(field) is None for field in REQUIRED_FIELDS):
            continue
        decision_x, decision_z = position_at(pitch, DECISION_Y_FT)
        plate_x, plate_z = position_at(pitch, PLATE_Y_FT)  # 측정 평면이 시즌마다 달라 앞면으로 통일한다
        by_type.setdefault(pitch['pitch_type'], []).append((decision_x, decision_z, plate_x, plate_z))

    # 구종별 평균 위치: (판단 지점 x, z, 홈플레이트 x, z)
    means = {pitch_type: [sum(values) / len(values) for values in zip(*rows)]
             for pitch_type, rows in by_type.items() if len(rows) >= min_pitches}

    pairs = []
    for a, b in combinations(sorted(means), 2):
        decision = math.dist(means[a][:2], means[b][:2]) * 12
        plate = math.dist(means[a][2:], means[b][2:]) * 12
        pairs.append({
            'pitch_a': a, 'pitch_b': b,
            'count_a': len(by_type[a]), 'count_b': len(by_type[b]),
            'decision_in': round(decision, 1),
            'plate_in': round(plate, 1),
            'ratio': round(plate / decision, 1) if decision > 0 else None,
        })
    return sorted(pairs, key=lambda pair: pair['ratio'] or 0, reverse=True)
