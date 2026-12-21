import os
import tempfile

import numpy as np
import pandas as pd
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from analysis.models import MlbPlayerCost
from analysis.views import inning_run_tradeoff, read_cached
from data_science.build_strong_second import assign_batting_order, batting_lines
from data_science.calc_regression import (estimate_regression_constant, regress_to_mean,
                                          validate_first_to_second_half)
from data_science.calc_stabilization import split_half_reliability


class AnalysisPageTests(TestCase):
    def test_pages_return_200(self):
        # 데이터 파일(analysis/data 등)이 없는 환경에서도 페이지 자체는 떠야 한다
        for name in ['strong_second', 'pitcher_meta', 'relief_metrics', 'cost_effectiveness', 'sample_size']:
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_cost_effectiveness_defaults_to_latest_season(self):
        # 연도를 고르지 않았거나 숫자가 아니면 데이터가 있는 가장 최근 시즌을 보여준다
        for year in (2024, 2025):
            MlbPlayerCost.objects.create(year=year, name='Test Player', team='AAA', player_type='batter')

        for params in ({}, {'year': 'abc'}):
            with self.subTest(params=params):
                response = self.client.get(reverse('cost_effectiveness'), params)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['selected_year'], 2025)
                self.assertEqual(response.context['years'], [2024, 2025])


class SplitHalfReliabilityTests(SimpleTestCase):
    def test_matches_beta_binomial_theory(self):
        # 실력이 Beta(a, b)를 따르고 결과가 베르누이 시행이면
        # 표본 n개의 신뢰도 이론값은 n / (n + a + b) 이다.
        rng = np.random.default_rng(0)
        a, b, players, events = 30, 70, 5000, 300
        talent = rng.beta(a, b, size=players)
        df = pd.DataFrame({
            'player': np.repeat(np.arange(players), events),
            'value': (rng.random(players * events) < np.repeat(talent, events)).astype(int),
        })

        for n in (100, 300):
            with self.subTest(n=n):
                r, n_players = split_half_reliability(df, 'player', 'value', n)
                self.assertEqual(n_players, players)
                self.assertAlmostEqual(r, n / (n + a + b), delta=0.05)

    def test_uses_only_first_n_events_of_players_with_enough_events(self):
        rng = np.random.default_rng(1)
        enough = pd.DataFrame({'player': np.repeat(np.arange(20), 10), 'value': rng.integers(0, 2, 200)})
        too_few = pd.DataFrame({'player': np.repeat(np.arange(20, 30), 4), 'value': rng.integers(0, 2, 40)})
        later = pd.DataFrame({'player': np.repeat(np.arange(20), 5), 'value': 1})  # 11번째 이후 이벤트

        r_base, n_base = split_half_reliability(enough, 'player', 'value', 10)
        r_more, n_more = split_half_reliability(pd.concat([enough, too_few, later], ignore_index=True), 'player', 'value', 10)

        self.assertEqual(n_base, 20)
        self.assertEqual(n_more, 20)   # 이벤트가 4개뿐인 선수는 제외
        self.assertEqual(r_more, r_base)  # 11번째 이후 이벤트는 결과에 영향 없음


class BattingOrderTests(SimpleTestCase):
    def make_game(self, plate_appearances):
        # (at_bat_number, 'Top'/'Bot', batter, event) 목록을 투구 2개짜리 타석들로 펼친다
        rows = []
        for at_bat_number, half, batter, event in plate_appearances:
            for pitch_number, pitch_event in ((1, None), (2, event)):
                rows.append({'game_pk': 1, 'at_bat_number': at_bat_number, 'pitch_number': pitch_number,
                             'inning_topbot': half, 'home_team': 'HOM', 'away_team': 'AWY',
                             'batter': batter, 'events': pitch_event})
        return pd.DataFrame(rows).sample(frac=1, random_state=0)  # 정렬에 기대지 않도록 섞는다

    def test_slots_cycle_and_substitutes_keep_the_slot(self):
        away = [(n, 'Top', batter, 'field_out') for n, batter in zip(range(1, 12), [1, 2, 3, 4, 5, 6, 7, 8, 9, 1, 99])]
        home = [(n, 'Bot', batter, 'single') for n, batter in zip(range(12, 15), [21, 22, 23])]
        pa = assign_batting_order(self.make_game(away + home)).sort_values('at_bat_number')

        away_pa = pa[pa['team'] == 'AWY']
        self.assertEqual(away_pa['slot'].tolist(), [1, 2, 3, 4, 5, 6, 7, 8, 9, 1, 2])  # 대타(99)는 2번 자리
        self.assertEqual(pa[pa['team'] == 'HOM']['slot'].tolist(), [1, 2, 3])            # 팀별로 따로 센다

    def test_truncated_plate_appearance_does_not_advance_the_order(self):
        # 3번 타자 타석 중 주자 아웃으로 이닝이 끝나면, 다음 이닝에 3번 타자가 다시 나온다
        game = [(1, 'Top', 1, 'single'), (2, 'Top', 2, 'strikeout'), (3, 'Top', 3, 'truncated_pa'),
                (4, 'Top', 3, 'walk'), (5, 'Top', 4, 'field_out')]
        pa = assign_batting_order(self.make_game(game)).sort_values('at_bat_number')

        self.assertEqual(pa['batter'].tolist(), [1, 2, 3, 4])
        self.assertEqual(pa['slot'].tolist(), [1, 2, 3, 4])

    def test_batting_lines_ops(self):
        events = ['single', 'walk', 'strikeout', 'home_run', 'sac_bunt']
        pa = pd.DataFrame({'team': 'AWY', 'events': events})
        line = batting_lines(pa, ['team']).loc['AWY']

        self.assertEqual(line['pa'], 5)
        self.assertEqual(line['ab'], 3)                               # 볼넷, 희생번트 제외
        self.assertAlmostEqual(line['ops'], 3 / 4 + 5 / 3, places=6)  # 출루율 3/4 (희생번트는 분모 제외), 장타율 5/3


class RegressionToMeanTests(SimpleTestCase):
    def test_regression_constant_is_recovered_from_reliability_curve(self):
        sizes = np.arange(50, 601, 50)
        self.assertAlmostEqual(estimate_regression_constant(sizes, sizes / (sizes + 120)), 120)

    def test_regress_to_mean_weights_observation_by_sample_size(self):
        self.assertAlmostEqual(regress_to_mean(0.400, n=100, m=100, mean=0.300), 0.350)  # 반반
        self.assertAlmostEqual(regress_to_mean(0.400, n=300, m=100, mean=0.300), 0.375)  # 관측값 75%
        self.assertAlmostEqual(regress_to_mean(0.400, n=0, m=100, mean=0.300), 0.300)    # 표본이 없으면 평균

    def test_regressed_first_half_predicts_second_half_better(self):
        # 실력이 Beta(a, b)이면 이론상 회귀 상수 M = a + b 이고, 그때 평균 회귀 예측의 오차가 가장 작다.
        rng = np.random.default_rng(0)
        a, b, players, per_half = 30, 70, 3000, 100
        talent = rng.beta(a, b, size=players)
        events = pd.DataFrame({
            'player': np.repeat(np.arange(players), per_half * 2),
            'game_year': 2025,
            'second_half': np.tile(np.repeat([False, True], per_half), players),
            'value': (rng.random(players * per_half * 2) < np.repeat(talent, per_half * 2)).astype(int),
        })
        # 후반기 표본이 모자란 선수는 검증에서 빠진다
        short = pd.DataFrame({'player': -1, 'game_year': 2025, 'second_half': [False] * 60 + [True] * 10, 'value': 1})

        result = validate_first_to_second_half(pd.concat([events, short], ignore_index=True), 'player', 'value', m=a + b)

        self.assertEqual(result['players'], players)
        self.assertLess(result['rmse_regressed'], result['rmse_raw'])
        self.assertLess(result['rmse_regressed'], result['rmse_league'])


class ReadCachedTests(SimpleTestCase):
    def test_rereads_only_when_the_file_changes(self):
        calls = []

        def loader(path):
            calls.append(path)
            with open(path, encoding='utf-8') as f:
                return f.read()

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'data.txt')
            with open(path, 'w', encoding='utf-8') as f:
                f.write('first')

            self.assertEqual(read_cached(path, loader), 'first')
            self.assertEqual(read_cached(path, loader), 'first')
            self.assertEqual(len(calls), 1)  # 두 번째는 파일을 읽지 않는다

            with open(path, 'w', encoding='utf-8') as f:
                f.write('second')
            os.utime(path, (0, os.path.getmtime(path) + 10))  # 수정 시각을 확실히 바꾼다

            self.assertEqual(read_cached(path, loader), 'second')
            self.assertEqual(len(calls), 2)


class InningRunTradeoffTests(SimpleTestCase):
    def test_averages_win_rate_change_between_neighbouring_cells(self):
        cell = lambda win_rate, count=500: {'win_rate': win_rate, 'count': count}
        data_map = {
            (6, 2): cell(60.0), (6, 3): cell(48.0),  # 1실점 차이: 12%p
            (7, 2): cell(65.0), (7, 3): cell(55.0),  # 1실점 차이: 10%p / 1이닝 차이: 5%p, 7%p
            (8, 2): cell(99.0, count=10),            # 경기 수가 적어 제외
            (2, 2): cell(10.0),                      # 표 범위(3~9이닝) 밖이라 제외
        }

        tradeoff = inning_run_tradeoff(data_map)

        self.assertAlmostEqual(tradeoff['run'], 11.0)
        self.assertAlmostEqual(tradeoff['inning'], 6.0)

    def test_returns_none_without_comparable_cells(self):
        self.assertIsNone(inning_run_tradeoff({}))
