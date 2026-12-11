import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from services import availability_service as av


class DemoClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 11, 12, tzinfo=tz)


class WeekdayRecommendationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        slots = Path(temp.name) / 'slots.json'
        bookings = Path(temp.name) / 'bookings.json'
        source = Path(__file__).resolve().parents[1] / 'starter_data' / 'slots.json'
        slots.write_text(source.read_text(encoding='utf-8'), encoding='utf-8')
        bookings.write_text(json.dumps({'bookings': []}), encoding='utf-8')
        patcher = patch.multiple(av, SLOTS_PATH=slots, BOOKINGS_PATH=bookings,
                                 datetime=DemoClock, MAX_RECOMMENDED_SLOTS=3)
        patcher.start()
        self.addCleanup(patcher.stop)

    def recommend(self, **kwargs):
        return [s['id'] for s in av.recommend_next_available_slots(
            ['general_service'], **kwargs)]

    def test_monday_first(self):
        self.assertEqual(self.recommend(preferred_date='2026-12-14',
                                        preferred_weekday='monday'),
                         ['S01', 'S03', 'S04'])

    def test_friday_before_earlier_other_days(self):
        self.assertEqual(self.recommend(preferred_weekday='friday'),
                         ['S10', 'S01', 'S03'])

    def test_weekday_then_time_preference(self):
        self.assertEqual(self.recommend(preferred_weekday='monday',
                                        time_preference='afternoon'),
                         ['S03', 'S01', 'S08'])

    def test_no_preference_chronological(self):
        self.assertEqual(self.recommend(), ['S01', 'S03', 'S04'])

    def test_ineligible_slots_excluded(self):
        self.assertEqual(self.recommend(preferred_weekday='saturday'),
                         ['S12', 'S01', 'S03'])

    def test_no_matching_weekday(self):
        self.assertEqual(self.recommend(preferred_weekday='sunday'),
                         ['S01', 'S03', 'S04'])

    def test_date_floor_respected(self):
        self.assertEqual(self.recommend(preferred_date='2027-01-15',
                                        preferred_weekday='monday'),
                         ['S10', 'S12'])

    def test_invalid_weekday(self):
        with self.assertRaises(ValueError):
            self.recommend(preferred_weekday='invalid')

    def test_taken_slot_excluded(self):
        av.BOOKINGS_PATH.write_text(json.dumps({'bookings': [
            {'slot_id': 'S01', 'status': 'confirmed'}]}))
        self.assertEqual(self.recommend(preferred_weekday='monday'),
                         ['S03', 'S04', 'S08'])


if __name__ == '__main__':
    unittest.main()
