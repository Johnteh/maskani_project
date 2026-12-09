from datetime import datetime, timezone as dt_timezone
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase
from django.utils import timezone


class TimeZoneTests(SimpleTestCase):
    """Dates such as an invoice's issue date are Nairobi days, not UTC days."""

    def test_the_project_runs_on_nairobi_time_and_stores_utc(self):
        self.assertEqual(settings.TIME_ZONE, 'Africa/Nairobi')
        self.assertTrue(settings.USE_TZ)

    def test_just_after_local_midnight_is_already_the_next_day(self):
        # 22:30 UTC on 14 Jan is 01:30 on 15 Jan in Nairobi (UTC+3)
        late_evening_utc = datetime(2026, 1, 14, 22, 30, tzinfo=dt_timezone.utc)
        with mock.patch('django.utils.timezone.now', return_value=late_evening_utc):
            self.assertEqual(timezone.now().date().isoformat(), '2026-01-14')  # the UTC date: wrong for Kenya
            self.assertEqual(timezone.localdate().isoformat(), '2026-01-15')  # what billing code must use
