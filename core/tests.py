from django.test import TestCase
from django.urls import reverse


class IndexPageTests(TestCase):
    def test_index_returns_200(self):
        self.assertEqual(self.client.get(reverse('index')).status_code, 200)
