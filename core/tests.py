from django.test import TestCase
from django.urls import reverse


class IndexPageTests(TestCase):
    def test_index_returns_200(self):
        self.assertEqual(self.client.get(reverse('index')).status_code, 200)

    def test_methodology_returns_200(self):
        self.assertEqual(self.client.get(reverse('methodology')).status_code, 200)
