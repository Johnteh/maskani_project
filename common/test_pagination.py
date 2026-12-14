from django.test import TestCase
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny
from rest_framework.test import APIRequestFactory

from identity.models import Organisation

from .pagination import CursorPage


class OrganisationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organisation
        fields = ('id',)


class OrganisationList(ListAPIView):
    """A bare list view that gets its paginator from the project settings, as a real viewset does."""

    queryset = Organisation.objects.order_by('id')
    serializer_class = OrganisationSerializer
    permission_classes = [AllowAny]
    authentication_classes = []


class CursorOrganisationList(OrganisationList):
    pagination_class = CursorPage


class PaginationTests(TestCase):
    def setUp(self):
        Organisation.objects.bulk_create([Organisation(name=f'Org {n}') for n in range(130)])

    def get(self, query=''):
        return OrganisationList.as_view()(APIRequestFactory().get(f'/orgs/{query}'))

    def test_a_list_is_a_page_with_a_count_and_links(self):
        data = self.get().data
        self.assertEqual(set(data), {'count', 'next', 'previous', 'current_page', 'total_pages', 'results'})
        self.assertEqual(data['count'], 130)
        self.assertIsNone(data['previous'])
        self.assertIn('page=2', data['next'])

    def test_it_says_which_page_it_is_and_how_many_there_are(self):
        self.assertEqual(self.get().data['current_page'], 1)
        self.assertEqual(self.get().data['total_pages'], 6)
        self.assertEqual(self.get('?page=3').data['current_page'], 3)
        self.assertEqual(self.get('?page_size=50').data['total_pages'], 3)

    def test_a_page_has_25_rows_by_default(self):
        self.assertEqual(len(self.get().data['results']), 25)

    def test_page_picks_the_page(self):
        first = self.get().data['results'][0]['id']
        second = self.get('?page=2').data['results'][0]['id']
        self.assertEqual(second, first + 25)

    def test_the_last_page_holds_the_rest(self):
        data = self.get('?page=6').data
        self.assertEqual(len(data['results']), 5)
        self.assertIsNone(data['next'])

    def test_page_size_sets_the_size(self):
        self.assertEqual(len(self.get('?page_size=10').data['results']), 10)

    def test_page_size_is_capped_at_100(self):
        self.assertEqual(len(self.get('?page_size=500').data['results']), 100)

    def test_a_page_past_the_end_is_404(self):
        self.assertEqual(self.get('?page=7').status_code, 404)


class CursorPageTests(TestCase):
    def setUp(self):
        Organisation.objects.bulk_create([Organisation(name=f'Org {n}') for n in range(60)])

    def get(self, url=None):
        return CursorOrganisationList.as_view()(APIRequestFactory().get(url or '/orgs/'))

    def test_the_response_has_links_and_no_count(self):
        data = self.get().data
        self.assertEqual(set(data), {'next', 'previous', 'results'})
        self.assertEqual(len(data['results']), 25)

    def test_newest_first(self):
        ids = [row['id'] for row in self.get().data['results']]
        self.assertEqual(ids, sorted(ids, reverse=True))

    def test_next_continues_without_repeating_a_row(self):
        first = self.get().data
        second = self.get(first['next']).data
        seen = [row['id'] for row in first['results'] + second['results']]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(len(second['results']), 25)

    def test_the_last_page_has_no_next(self):
        data = self.get('/orgs/?page_size=100').data
        self.assertEqual(len(data['results']), 60)
        self.assertIsNone(data['next'])

    def test_page_size_is_capped_at_100(self):
        Organisation.objects.bulk_create([Organisation(name=f'More {n}') for n in range(60)])
        self.assertEqual(len(self.get('/orgs/?page_size=500').data['results']), 100)
