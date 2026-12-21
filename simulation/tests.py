from django.test import TestCase
from django.urls import reverse

from .models import PitchData


class PitchTunnelTests(TestCase):
    def test_empty_db_returns_200(self):
        self.assertEqual(self.client.get(reverse('pitch_tunnel')).status_code, 200)

    def test_apostrophe_in_pitcher_name_is_escaped(self):
        # 이름의 ' 가 그대로 들어가면 JSON.parse('...') 문자열이 끊겨 스크립트 전체가 깨진다
        PitchData.objects.create(player_name="O'Brien, Riley", pitch_type='SL', release_speed=90.5)

        response = self.client.get(reverse('pitch_tunnel'), {'pitcher': "O'Brien"})

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "O'Brien")
        self.assertContains(response, "O\\u0027Brien")
