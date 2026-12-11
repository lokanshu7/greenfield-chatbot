import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from agent.booking_state import new_booking_state, update_booking_details
from agent.confirmation import show_summary, confirm_booking
from services import booking_service as bs, availability_service as av
from config import TIMEZONE


class ReplacementTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.slots = Path(self.temp.name) / 'slots.json'
        self.bookings = Path(self.temp.name) / 'bookings.json'
        day = datetime.now(ZoneInfo(TIMEZONE)).date() + timedelta(days=7)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        self.slots.write_text(json.dumps({'slots': [dict(id=f'S0{i}', date=day.isoformat(), time=f'{8+i:02}:00', available=True) for i in range(1, 4)]}))
        self.bookings.write_text('{"bookings": []}')
        for module in (bs, av):
            patcher = patch.multiple(module, SLOTS_PATH=self.slots, BOOKINGS_PATH=self.bookings)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.details = dict(customer_name='Test', phone_number='9999999999', car_make='Hyundai', car_model='i20', services=['oil_change'])
        self.old = bs.book_appointment(**self.details, slot_id='S01')
        self.state = new_booking_state()
        self.state['owned_references'] = [self.old['booking_reference']]
        update_booking_details(self.state, **self.details, slot_id='S02')

    def records(self):
        return json.loads(self.bookings.read_text())['bookings']

    def test_keep(self):
        self.assertIn('Keep', show_summary(self.state))
        self.assertIn('Keep all', confirm_booking('Keep', self.state)['response'])
        self.assertEqual(len(self.records()), 1)
        confirm_booking('Yes', self.state)
        self.assertEqual([b['status'] for b in self.records()], ['confirmed', 'confirmed'])

    def test_replace(self):
        show_summary(self.state)
        self.assertIn('Replace appointment', confirm_booking('Replace', self.state)['response'])
        self.assertEqual(self.records()[0]['status'], 'confirmed')
        confirm_booking('Yes', self.state)
        self.assertEqual([b['status'] for b in self.records()], ['cancelled', 'confirmed'])
        self.assertIn('S01', [s['id'] for s in av.get_available_slots(['oil_change'])])
        self.assertNotIn('S02', [s['id'] for s in av.get_available_slots(['oil_change'])])
        confirm_booking('Yes', self.state)
        self.assertEqual(len(self.records()), 2)

    def test_new_slot_taken(self):
        show_summary(self.state)
        confirm_booking('Replace', self.state)
        bs.book_appointment(**self.details, slot_id='S02')
        confirm_booking('Yes', self.state)
        self.assertEqual(self.records()[0]['status'], 'confirmed')

    def test_yes_without_choice(self):
        show_summary(self.state)
        self.assertIn('Nothing has changed', confirm_booking('Yes', self.state)['response'])
        self.assertEqual(len(self.records()), 1)

    def test_other_session(self):
        self.state['owned_references'] = []
        self.assertIn('Booking summary', show_summary(self.state))
        self.assertNotIn('Replace', show_summary(self.state))

    def test_fee(self):
        start = bs.appointment_start(self.old)
        self.assertEqual(bs.cancellation_fee(self.old, start - timedelta(hours=4)), 0)
        self.assertEqual(bs.cancellation_fee(self.old, start - timedelta(hours=3)), 300)


if __name__ == '__main__':
    unittest.main()
