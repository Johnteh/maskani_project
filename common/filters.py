"""Shared filters for the apps' FilterSets."""

import django_filters
from django_filters import rest_framework as drf_filters


class CharInFilter(django_filters.BaseInFilter, django_filters.CharFilter):
    """Text values separated by commas: ?status=ISSUED,VOID"""


class NumberInFilter(django_filters.BaseInFilter, django_filters.NumberFilter):
    """Numbers separated by commas: ?property=1,2,3"""


class DateFromFilter(django_filters.DateFilter):
    """
    Days on or after the date: ?issue_date_from=2026-01-01.
    On a datetime field pass by_day=True, so the day is read in the project timezone (Nairobi).
    """

    def __init__(self, *args, by_day=False, **kwargs):
        kwargs.setdefault('lookup_expr', 'date__gte' if by_day else 'gte')
        super().__init__(*args, **kwargs)


class DateToFilter(django_filters.DateFilter):
    """Days on or before the date: ?issue_date_to=2026-01-31. Use by_day=True on a datetime field."""

    def __init__(self, *args, by_day=False, **kwargs):
        kwargs.setdefault('lookup_expr', 'date__lte' if by_day else 'lte')
        super().__init__(*args, **kwargs)


class FilterSet(drf_filters.FilterSet):
    """Base for every FilterSet: adds created/updated date ranges and ref_id."""

    created_at_from = DateFromFilter(field_name='created_at', by_day=True)
    created_at_to = DateToFilter(field_name='created_at', by_day=True)
    updated_at_from = DateFromFilter(field_name='updated_at', by_day=True)
    updated_at_to = DateToFilter(field_name='updated_at', by_day=True)
    ref_id = django_filters.UUIDFilter()


__all__ = ['CharInFilter', 'NumberInFilter', 'DateFromFilter', 'DateToFilter', 'FilterSet']
