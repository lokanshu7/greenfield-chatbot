import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from config import TIMEZONE
from agent.booking_state import new_booking_state, update_booking_details, missing_fields
from services import booking_service as bs, availability_service as av


class PhoneValidationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.slots = Path(temp.name) / 'slots.json'
        self.bookings = Path(temp.name) / 'bookings.json'
        day = datetime.now(ZoneInfo(TIMEZONE)).date() + timedelta(days=7)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        self.slots.write_text(json.dumps({'slots': [
            dict(id='S01', date=day.isoformat(), time='09:00', available=True)
        ]}), encoding='utf-8')
        self.bookings.write_text('{"bookings": []}', encoding='utf-8')
        for module in (bs, av):
            patcher = patch.multiple(module, SLOTS_PATH=self.slots, BOOKINGS_PATH=self.bookings)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.state = new_booking_state()
        self.details = dict(customer_name='Test', car_make='Hyundai', car_model='i20',
                            services=['oil_change'], slot_id='S01')

    def test_valid_formats(self):
        for phone in ('9876543210', '+91 9876543210', '98765 43210',
                      '+91-98765-43210'):
            with self.subTest(phone=phone):
                self.assertEqual(bs.validate_phone_number(phone), '9876543210')
        for first in '6789':
            self.assertEqual(bs.validate_phone_number(first + '123456789'), first + '123456789')

    def test_invalid_formats(self):
        for phone in ('837459323', '34525634', '37943897423', '1234567890',
                      '98765432101', '9876543210abc', '+1 9876543210',
                      '919876543210', '', None, 9876543210, '９８７６５４３２１０'):
            with self.subTest(phone=phone):
                with self.assertRaises(ValueError):
                    bs.validate_phone_number(phone)

    def test_draft_rejects_invalid_phone(self):
        update_booking_details(self.state, **self.details)
        with self.assertRaises(ValueError):
            update_booking_details(self.state, phone_number='837459323')
        self.assertIsNone(self.state['phone_number'])
        self.assertIn('phone_number', missing_fields(self.state))

    def test_draft_accepts_correction(self):
        update_booking_details(self.state, **self.details)
        update_booking_details(self.state, phone_number='+91 98765 43210')
        self.assertEqual(self.state['phone_number'], '9876543210')
        self.assertNotIn('phone_number', missing_fields(self.state))

    def test_old_invalid_draft_is_incomplete(self):
        update_booking_details(self.state, **self.details)
        self.state['phone_number'] = '837459323'
        self.assertIn('phone_number', missing_fields(self.state))

    def test_direct_booking_rejects_invalid_phone_without_writes(self):
        before = self.slots.read_text(encoding='utf-8')
        with self.assertRaises(ValueError):
            bs.book_appointment(**self.details, phone_number='837459323')
        self.assertEqual(json.loads(self.bookings.read_text())['bookings'], [])
        self.assertEqual(self.slots.read_text(encoding='utf-8'), before)

    def test_booking_persists_normalized_phone(self):
        booking = bs.book_appointment(**self.details, phone_number='+91 98765 43210')
        self.assertEqual(booking['phone_number'], '9876543210')
        self.assertEqual(json.loads(self.bookings.read_text())['bookings'][0]['phone_number'], '9876543210')

    def test_legacy_country_code_matches_owned_booking(self):
        booking = bs.book_appointment(**self.details, phone_number='9876543210')
        data = json.loads(self.bookings.read_text())
        data['bookings'][0]['phone_number'] = '+919876543210'
        self.bookings.write_text(json.dumps(data))
        existing = bs.get_existing_bookings('9876543210', [booking['booking_reference']])
        self.assertEqual(len(existing), 1)
        self.assertEqual(bs.get_existing_bookings('9876543210', []), [])


if __name__ == '__main__':
    unittest.main()
