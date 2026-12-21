from datetime import date

import pandas as pd
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .models import PitchData
from .views import find_pitcher
from .tunneling import DECISION_Y_FT, PLATE_MIDDLE_Y_FT, PLATE_Y_FT, position_at, time_to_y, tunneling_pairs


class PitchTunnelTests(TestCase):
    def setUp(self):
        cache.clear()  # 투수 이름 목록 캐시가 테스트 사이에 남지 않게

    def test_empty_db_returns_200(self):
        self.assertEqual(self.client.get(reverse('pitch_tunnel')).status_code, 200)

    def test_apostrophe_in_pitcher_name_is_escaped(self):
        # 이름의 ' 가 그대로 들어가면 JSON.parse('...') 문자열이 끊겨 스크립트 전체가 깨진다
        PitchData.objects.create(player_name="O'Brien, Riley", pitch_type='SL', release_speed=90.5)

        response = self.client.get(reverse('pitch_tunnel'), {'pitcher': "O'Brien"})

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "O'Brien")
        self.assertContains(response, "O\\u0027Brien")


class SelectRecentPitchesTests(SimpleTestCase):
    def test_keeps_latest_pitches_per_pitcher_and_drops_untrackable_ones(self):
        from data_science.import_pitch_data import TRAJECTORY_COLUMNS, select_recent_pitches

        def pitch(pitcher, date, number, **overrides):
            row = {'pitcher': pitcher, 'player_name': f'Pitcher {pitcher}', 'game_date': date, 'game_pk': 1,
                   'at_bat_number': 1, 'pitch_number': number, **{col: 0.0 for col in TRAJECTORY_COLUMNS}}
            return {**row, **overrides}

        df = pd.DataFrame([
            pitch(1, '2025-04-01', 1),
            pitch(1, '2026-04-01', 2),
            pitch(1, '2026-04-01', 1),
            pitch(1, '2026-05-01', 1, vx0=None),  # 가장 최근이지만 궤적 값이 없어 제외
            pitch(2, '2025-04-01', 1),            # 투수 2는 1구뿐
        ])

        picked = select_recent_pitches(df, per_pitcher=2)

        first = picked[picked['pitcher'] == 1]
        self.assertEqual(list(zip(first['game_date'], first['pitch_number'])), [('2026-04-01', 1), ('2026-04-01', 2)])
        self.assertEqual(len(picked[picked['pitcher'] == 2]), 1)

    def test_pitchers_sharing_a_name_are_told_apart_by_latest_team(self):
        from data_science.import_pitch_data import disambiguate_names

        def pitch(pitcher, name, half, home='HOM', away='AWY'):
            return {'pitcher': pitcher, 'player_name': name, 'inning_topbot': half, 'home_team': home, 'away_team': away}

        df = pd.DataFrame([
            pitch(1, 'Marte, Yunior', 'Top'),              # 초에 던지면 홈 팀 투수
            pitch(2, 'Marte, Yunior', 'Bot', home='OLD'),
            pitch(2, 'Marte, Yunior', 'Bot', away='NEW'),  # 가장 최근 소속 팀을 쓴다
            pitch(3, 'Smith, Will', 'Top'),
        ])

        names = disambiguate_names(df)['player_name'].tolist()

        self.assertEqual(names, ['Marte, Yunior (HOM)', 'Marte, Yunior (NEW)', 'Marte, Yunior (NEW)', 'Smith, Will'])


class TunnelingTests(SimpleTestCase):
    def make_pitch(self, pitch_type='FF', ax=0.0, az=-20.0):
        # y=50ft 지점에서의 위치 (x50, z50)에서 앞으로 계산해 홈플레이트 통과 위치를 만든다
        pitch = {'pitch_type': pitch_type, 'vx0': 4.0, 'vy0': -130.0, 'vz0': -5.0, 'ax': ax, 'ay': 25.0, 'az': az}
        t = time_to_y(pitch, PLATE_Y_FT)
        pitch['plate_x'] = -1.5 + pitch['vx0'] * t + ax * t ** 2 / 2
        pitch['plate_z'] = 5.5 + pitch['vz0'] * t + az * t ** 2 / 2
        return pitch

    def test_time_to_y_solves_the_equation_of_motion(self):
        pitch = self.make_pitch()
        for y in (DECISION_Y_FT, PLATE_Y_FT):
            t = time_to_y(pitch, y)
            self.assertGreater(t, 0)
            self.assertAlmostEqual(50 + pitch['vy0'] * t + pitch['ay'] * t ** 2 / 2, y, places=9)
        self.assertLess(time_to_y(pitch, DECISION_Y_FT), time_to_y(pitch, PLATE_Y_FT))

    def test_position_at_traces_back_from_the_plate(self):
        pitch = self.make_pitch(ax=-12.0)
        x50, z50 = position_at(pitch, 50)
        self.assertAlmostEqual(x50, -1.5, places=9)
        self.assertAlmostEqual(z50, 5.5, places=9)
        plate_x, plate_z = position_at(pitch, PLATE_Y_FT)
        self.assertAlmostEqual(plate_x, pitch['plate_x'], places=9)
        self.assertAlmostEqual(plate_z, pitch['plate_z'], places=9)

    def test_2026_pitches_are_traced_back_from_the_middle_of_the_plate(self):
        # 2026 시즌부터 plate_x, plate_z는 홈플레이트 앞면이 아니라 중앙에서 측정된다
        pitch = self.make_pitch(ax=-12.0)
        t = time_to_y(pitch, PLATE_MIDDLE_Y_FT)
        pitch_2026 = {**pitch, 'game_date': date(2026, 4, 1),
                      'plate_x': -1.5 + pitch['vx0'] * t + pitch['ax'] * t ** 2 / 2,
                      'plate_z': 5.5 + pitch['vz0'] * t + pitch['az'] * t ** 2 / 2}

        for traced, front in zip(position_at(pitch_2026, PLATE_Y_FT), (pitch['plate_x'], pitch['plate_z'])):
            self.assertAlmostEqual(traced, front, places=9)
        for traced, front in zip(position_at({**pitch, 'game_date': date(2025, 9, 28)}, PLATE_Y_FT),
                                 (pitch['plate_x'], pitch['plate_z'])):
            self.assertAlmostEqual(traced, front, places=9)
        # 같은 공이면 어느 시즌 방식으로 기록됐든 터널링 값이 같다
        slider = self.make_pitch('SL', ax=10.0)
        self.assertEqual(tunneling_pairs([pitch] * 3 + [slider] * 3, min_pitches=3),
                         tunneling_pairs([pitch_2026] * 3 + [slider] * 3, min_pitches=3))

    def test_pair_distances_for_pitches_that_differ_only_in_horizontal_break(self):
        # 같은 지점에서 같은 속도로 출발해 좌우 가속도만 10 ft/s² 다르면, 두 공의 간격은 5t² ft 이다
        fastball, slider = self.make_pitch('FF', ax=0.0), self.make_pitch('SL', ax=10.0)
        t_decision, t_plate = time_to_y(fastball, DECISION_Y_FT), time_to_y(fastball, PLATE_Y_FT)
        rare = self.make_pitch('CU', az=-40.0)                    # 2구뿐이라 제외되는 구종
        broken = {**self.make_pitch('FF', ax=0.0), 'vx0': None}  # 값이 빠진 투구는 무시

        pairs = tunneling_pairs([fastball] * 3 + [slider] * 3 + [rare] * 2 + [broken], min_pitches=3)

        self.assertEqual(len(pairs), 1)
        pair = pairs[0]
        self.assertEqual((pair['pitch_a'], pair['pitch_b'], pair['count_a'], pair['count_b']), ('FF', 'SL', 3, 3))
        self.assertAlmostEqual(pair['decision_in'], 5 * t_decision ** 2 * 12, delta=0.05)
        self.assertAlmostEqual(pair['plate_in'], 5 * t_plate ** 2 * 12, delta=0.05)
        self.assertAlmostEqual(pair['ratio'], (t_plate / t_decision) ** 2, delta=0.1)


class PitchTunnelTunnelingViewTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_page_shows_tunneling_table(self):
        base = {'player_name': 'Test, Pitcher', 'vx0': 4.0, 'vy0': -130.0, 'vz0': -5.0, 'ay': 25.0, 'az': -20.0,
                'release_pos_x': -1.5, 'release_pos_y': 54.0, 'release_pos_z': 5.8, 'plate_z': 2.5}
        PitchData.objects.bulk_create(
            [PitchData(pitch_type='FF', ax=0.0, plate_x=0.0, **base) for _ in range(15)]
            + [PitchData(pitch_type='SL', ax=10.0, plate_x=0.8, **base) for _ in range(15)])

        response = self.client.get(reverse('pitch_tunnel'), {'pitcher': 'Test'})

        self.assertEqual(len(response.context['tunneling']), 1)
        self.assertContains(response, 'FF · SL')


class FindPitcherTests(SimpleTestCase):
    NAMES = ['Díaz, Edwin', "O'Brien, Riley", 'Ohtani, Shohei', 'Smith, Will']

    def test_matches_regardless_of_word_order_case_and_accents(self):
        self.assertEqual(find_pitcher('ohtani', self.NAMES), 'Ohtani, Shohei')
        self.assertEqual(find_pitcher('Shohei Ohtani', self.NAMES), 'Ohtani, Shohei')
        self.assertEqual(find_pitcher('Ohtani, Shohei', self.NAMES), 'Ohtani, Shohei')
        self.assertEqual(find_pitcher('diaz', self.NAMES), 'Díaz, Edwin')

    def test_returns_none_when_nothing_matches(self):
        self.assertIsNone(find_pitcher('Kershaw', self.NAMES))
        self.assertIsNone(find_pitcher('   ', self.NAMES))
