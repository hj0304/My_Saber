import os
import tempfile

import numpy as np
import pandas as pd
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from analysis.models import MlbPlayerCost
from analysis.views import inning_run_tradeoff, read_cached
from data_science.build_pitcher_matrix import add_team_strength, win_effects
from data_science.build_strong_second import (assign_batting_order, batting_lines, fit_wrc, held_out_errors, needs_fill,
                                              park_factors)
from data_science.calc_regression import (estimate_regression_constant, project_season, projection_errors, regress_to_mean,
                                          validate_first_to_second_half)
from data_science.calc_stabilization import bootstrap_interval, split_half_reliability, split_halves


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

    def test_bootstrap_interval_contains_the_estimate_and_narrows_with_more_players(self):
        def simulate(players, n=200):
            rng = np.random.default_rng(3)
            talent = rng.beta(20, 60, players)
            return pd.DataFrame({'player': np.repeat(np.arange(players), n),
                                 'value': rng.binomial(1, np.repeat(talent, n))})

        widths = []
        for players in (200, 3000):
            df = simulate(players)
            r, _ = split_half_reliability(df, 'player', 'value', 200)
            low, high = bootstrap_interval(split_halves(df, 'player', 'value', 200), rounds=200)
            self.assertLess(low, r)
            self.assertGreater(high, r)
            widths.append(high - low)

        self.assertLess(widths[1], widths[0] / 2)  # 선수가 15배면 구간 폭은 대략 1/4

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


class ParkFactorTests(SimpleTestCase):
    """wRC+ 추정에 쓰는 구장 계수 (data_science/build_strong_second.py)"""

    def games(self, rows):
        return pd.DataFrame(rows, columns=['year', 'home', 'away', 'runs'])

    def test_park_factor_is_home_scoring_over_road_scoring_across_recent_seasons(self):
        games = self.games([
            (2024, 'A', 'B', 14), (2025, 'A', 'B', 10),   # A의 홈 경기: 평균 12점
            (2024, 'B', 'A', 9), (2025, 'B', 'A', 7),     # A의 원정 경기(= B의 홈 경기): 평균 8점
            (2021, 'A', 'B', 100),                        # 최근 3시즌(2023~2025) 밖이라 쓰지 않는다
        ])

        factors = park_factors(games, 2025)

        self.assertAlmostEqual(factors['A'], 12 / 8)
        self.assertAlmostEqual(factors['B'], 8 / 12)

    def test_seasons_before_a_move_are_not_used(self):
        from unittest import mock
        games = self.games([
            (2024, 'A', 'B', 20), (2024, 'B', 'A', 10),   # 옛 구장
            (2025, 'A', 'B', 9), (2025, 'B', 'A', 6),     # 새 구장
        ])

        with mock.patch.dict('data_science.build_strong_second.PARK_MOVES', {'A': [2025]}, clear=True):
            factors = park_factors(games, 2025)

        self.assertAlmostEqual(factors['A'], 9 / 6)     # 홈·원정 모두 옮긴 뒤(2025)의 경기만 쓴다
        self.assertAlmostEqual(factors['B'], 8 / 14.5)  # 옮기지 않은 B는 두 시즌 모두 사용

    def test_fit_recovers_the_park_term_and_predicts_held_out_seasons(self):
        rng = np.random.default_rng(2)
        check = pd.DataFrame({
            'year': np.repeat([2021, 2022, 2023], 40),
            'relative_woba': rng.normal(1.0, 0.1, 120),
            'park': rng.normal(0.0, 0.08, 120),
        })
        check['wrc'] = -110 + 210 * check['relative_woba'] - 35 * check['park']

        intercept, slope, park_slope = fit_wrc(check)

        self.assertAlmostEqual(intercept, -110, places=6)
        self.assertAlmostEqual(slope, 210, places=6)
        self.assertAlmostEqual(park_slope, -35, places=6)
        self.assertAlmostEqual(held_out_errors(check).abs().max(), 0, places=6)
        # 구장 항을 빼면 같은 자료에서 오차가 생긴다
        self.assertGreater(held_out_errors(check.assign(park=0.0)).abs().mean(), 1)

    def test_only_missing_or_estimated_cells_are_refilled(self):
        self.assertTrue(needs_fill(None))
        self.assertTrue(needs_fill({'team_wrc': 101.0, 'wrc_estimated': True}))
        self.assertFalse(needs_fill({'team_wrc': 101.0}))  # FanGraphs 값이 있는 칸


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


class ProjectionTests(SimpleTestCase):
    """직전 3시즌 기록으로 다음 시즌을 예측하는 계산 (data_science/calc_regression.py)"""

    def totals(self, records):
        # records: {(선수, 시즌): (합계, 표본 수)}
        index = pd.MultiIndex.from_tuples(records.keys(), names=['player', 'game_year'])
        return pd.DataFrame(list(records.values()), index=index, columns=['sum', 'count'])

    def test_weights_recent_seasons_more_and_regresses_to_the_league_mean(self):
        totals = self.totals({
            ('A', 2023): (10, 100), ('A', 2024): (20, 100), ('A', 2025): (30, 100), ('A', 2026): (25, 100),
            ('B', 2023): (10, 100), ('B', 2024): (10, 100), ('B', 2025): (10, 100), ('B', 2026): (12, 100),
            ('C', 2026): (40, 100),  # 2026에 처음 나온 선수
        })

        table = project_season(totals, 2026, m=240)

        # A: (30 + 0.8 x 20 + 0.6 x 10) / (100 + 80 + 60) = 52 / 240,  B: 24 / 240,  리그: 76 / 480
        self.assertAlmostEqual(table.loc['A', 'last'], 0.30)
        self.assertAlmostEqual(table.loc['A', 'weighted'], 52 / 240)
        self.assertAlmostEqual(table.loc['A', 'league'], 76 / 480)
        # 가중 표본 240개, M = 240 이면 절반만 믿는다
        self.assertAlmostEqual(table.loc['A', 'projection'], (52 / 240 + 76 / 480) / 2)
        self.assertAlmostEqual(table.loc['A', 'actual'], 0.25)
        # 지난 기록이 없는 선수의 예측값은 리그 평균
        self.assertAlmostEqual(table.loc['C', 'projection'], 76 / 480)
        self.assertTrue(np.isnan(table.loc['C', 'last']))

    def test_errors_use_only_players_with_enough_sample_in_both_seasons(self):
        table = pd.DataFrame({
            'last': [0.30, 0.10, 0.50], 'weighted': [0.25, 0.10, 0.50], 'league': [0.20, 0.20, 0.20],
            'projection': [0.22, 0.12, 0.40], 'actual': [0.20, 0.10, 0.90],
            'n_actual': [300, 300, 10],   # 세 번째 선수는 예측 대상 시즌의 표본이 부족해 제외
            'n_last': [300, 300, 300],
        })

        errors = projection_errors(table)

        self.assertEqual(errors['players'], 2)
        self.assertAlmostEqual(errors['rmse_last'], round(np.sqrt((0.10 ** 2 + 0.0 ** 2) / 2), 4))
        self.assertAlmostEqual(errors['rmse_projection'], round(np.sqrt((0.02 ** 2 + 0.02 ** 2) / 2), 4))
        self.assertAlmostEqual(errors['rmse_league'], round(np.sqrt((0.0 ** 2 + 0.10 ** 2) / 2), 4))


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


class TeamStrengthControlTests(SimpleTestCase):
    """선발 메타: 팀 전력을 통제한 이닝·실점 효과 (data_science/build_pitcher_matrix.py)"""

    def test_team_strength_leaves_out_the_game_itself(self):
        # A는 4경기 3승, B는 4경기 1승 (서로 4번 맞붙음)
        starts = pd.DataFrame({
            'season': 2025,
            'team': ['A', 'A', 'A', 'A', 'B', 'B', 'B', 'B'],
            'opponent': ['B', 'B', 'B', 'B', 'A', 'A', 'A', 'A'],
            'win': [1, 1, 1, 0, 0, 0, 0, 1],
        })

        result = add_team_strength(starts)

        # A가 이긴 경기: 그 경기를 빼면 A는 3경기 2승, 상대 B는 3경기 1승
        self.assertAlmostEqual(result.loc[0, 'team_wpct'], 2 / 3)
        self.assertAlmostEqual(result.loc[0, 'opponent_wpct'], 1 / 3)
        # A가 진 경기: 그 경기를 빼면 A는 3경기 3승, 상대 B는 3경기 0승
        self.assertAlmostEqual(result.loc[3, 'team_wpct'], 1.0)
        self.assertAlmostEqual(result.loc[3, 'opponent_wpct'], 0.0)

    def test_control_removes_an_effect_that_only_comes_from_team_strength(self):
        # 승패는 실점과 팀 전력으로만 정해지고 이닝은 영향이 없다. 다만 강팀 선발일수록 오래 던진다.
        rng = np.random.default_rng(5)
        n = 40000
        strength = rng.normal(0, 1, n)
        starts = pd.DataFrame({
            'runs': rng.integers(0, 8, n),
            'ip': np.clip(np.round(6 + strength + rng.normal(0, 1, n)), 3, 9),
            'strength': strength,
        })
        log_odds = 1.5 - 0.5 * starts['runs'] + 1.0 * strength
        starts['win'] = (rng.random(n) < 1 / (1 + np.exp(-log_odds))).astype(int)

        unadjusted = win_effects(starts)
        adjusted = win_effects(starts, controls=['strength'])

        self.assertGreater(unadjusted['inning'], 3)             # 통제 전: 이닝이 승률을 올리는 것처럼 보인다
        self.assertAlmostEqual(adjusted['inning'], 0, delta=1)  # 통제 후: 사라진다
        self.assertGreater(adjusted['run'], 5)                  # 실점의 효과는 남는다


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
