import numpy as np
import pandas as pd
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from data_science.calc_stabilization import split_half_reliability


class AnalysisPageTests(TestCase):
    def test_pages_return_200(self):
        # 데이터 파일(analysis/data 등)이 없는 환경에서도 페이지 자체는 떠야 한다
        for name in ['strong_second', 'pitcher_meta', 'relief_metrics', 'cost_effectiveness', 'sample_size']:
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_cost_effectiveness_ignores_invalid_year(self):
        response = self.client.get(reverse('cost_effectiveness'), {'year': 'abc'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_year'], 2025)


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
