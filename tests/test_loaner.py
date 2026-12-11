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


class LoanerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.slots = Path(temp.name) / 'slots.json'
        self.bookings = Path(temp.name) / 'bookings.json'
        day = datetime.now(ZoneInfo(TIMEZONE)).date() + timedelta(days=7)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        self.slots.write_text(json.dumps({'slots': [
            dict(id='S01', date=day.isoformat(), time='09:00', available=True),
            dict(id='S02', date=day.isoformat(), time='13:00', available=True),
        ]}))
        self.bookings.write_text('{"bookings": []}')
        for module in (bs, av):
            patcher = patch.multiple(module, SLOTS_PATH=self.slots, BOOKINGS_PATH=self.bookings)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.details = dict(customer_name='Test', phone_number='9999999999',
                            car_make='Hyundai', car_model='i20')
        self.state = new_booking_state()

    def draft(self, services, **extra):
        update_booking_details(self.state, **self.details, services=services,
                               slot_id='S01', **extra)

    def records(self):
        return json.loads(self.bookings.read_text())['bookings']

    def test_eligible_yes_requires_second_confirmation(self):
        self.draft(['general_service'])
        self.assertIn('Would you like to request one', show_summary(self.state))
        self.assertEqual(self.state['status'], 'awaiting_loaner_choice')
        self.assertIn('Requested', confirm_booking('Yes', self.state)['response'])
        self.assertEqual(self.records(), [])
        self.assertEqual(self.state['status'], 'awaiting_confirmation')
        result = confirm_booking('Yes', self.state)
        self.assertIn('subject to availability', result['response'])
        self.assertIs(self.records()[0]['loaner_requested'], True)
        confirm_booking('Yes', self.state)
        self.assertEqual(len(self.records()), 1)

    def test_decline(self):
        self.draft(['general_service'])
        show_summary(self.state)
        self.assertIn('Not requested', confirm_booking('No', self.state)['response'])
        self.assertEqual(self.records(), [])
        confirm_booking('Yes', self.state)
        self.assertIs(self.records()[0]['loaner_requested'], False)

    def test_105_and_exactly_120_minutes(self):
        for services in (['oil_change', 'ac_check_refill'],
                         ['ac_check_refill', 'tyre_rotation', 'brake_inspection']):
            self.state = new_booking_state()
            self.draft(services)
            self.assertIn('Booking summary', show_summary(self.state))
            self.assertEqual(self.state['status'], 'awaiting_confirmation')
            self.assertFalse(self.state['loaner_requested'])
            with self.assertRaises(ValueError):
                update_booking_details(self.state, loaner_requested=True)

    def test_service_change_revalidates(self):
        self.draft(['general_service'], loaner_requested=True)
        self.assertIn('Requested', show_summary(self.state))
        update_booking_details(self.state, services=['oil_change'])
        self.assertFalse(self.state['loaner_requested'])
        self.assertIsNone(confirm_booking('Yes', self.state))
        self.assertEqual(self.records(), [])
        show_summary(self.state)
        confirm_booking('Yes', self.state)
        self.assertFalse(self.records()[0]['loaner_requested'])

    def test_early_request(self):
        self.draft(['general_service'], loaner_requested=True)
        self.assertIn('Requested', show_summary(self.state))
        self.assertEqual(self.state['status'], 'awaiting_confirmation')
        confirm_booking('Yes', self.state)
        self.assertTrue(self.records()[0]['loaner_requested'])

    def test_backend_rejects_ineligible(self):
        with self.assertRaises(ValueError):
            bs.book_appointment(**self.details, services=['oil_change'],
                                slot_id='S01', loaner_requested=True)
        self.assertEqual(self.records(), [])

    def test_replacement_after_loaner_choice(self):
        old = bs.book_appointment(**self.details, services=['oil_change'], slot_id='S02')
        self.state['owned_references'] = [old['booking_reference']]
        self.draft(['general_service'])
        show_summary(self.state)
        self.assertIn('Keep', confirm_booking('Yes', self.state)['response'])
        self.assertIn('Requested', confirm_booking('Replace', self.state)['response'])
        self.assertEqual(self.records()[0]['status'], 'confirmed')
        confirm_booking('Yes', self.state)
        self.assertEqual([b['status'] for b in self.records()], ['cancelled', 'confirmed'])
        self.assertTrue(self.records()[1]['loaner_requested'])

    def test_confirmation_snapshot_includes_preference(self):
        self.draft(['general_service'], loaner_requested=True)
        show_summary(self.state)
        self.state['loaner_requested'] = False
        self.assertIn('changed', confirm_booking('Yes', self.state)['response'])
        self.assertEqual(self.records(), [])

    def test_early_offer_before_slot_and_customer_details(self):
        update_booking_details(self.state, services=[
            'oil_change', 'tyre_rotation', 'ac_check_refill'])
        offer = show_summary(self.state)
        self.assertIn('2 hours 15 minutes', offer)
        self.assertIn('₹5,500', offer)
        self.assertIn('Would you like to request one', offer)
        self.assertEqual(self.state['status'], 'awaiting_loaner_choice')
        self.assertIsNone(self.state['slot_id'])
        self.assertIsNone(self.state['customer_name'])
        result = confirm_booking('Yes', self.state)
        self.assertTrue(result['resume_booking'])
        self.assertTrue(self.state['loaner_requested'])
        self.assertEqual(self.state['status'], 'collecting_details')
        self.assertIsNone(show_summary(self.state))
        self.assertEqual(self.records(), [])
        self.assertIsNone(confirm_booking('Yes', self.state))
        self.draft(['oil_change', 'tyre_rotation', 'ac_check_refill'])
        self.assertIn('Requested', show_summary(self.state))
        confirm_booking('Yes', self.state)
        self.assertTrue(self.records()[0]['loaner_requested'])

    def test_early_decline_and_ineligible(self):
        update_booking_details(self.state, services=['general_service'])
        show_summary(self.state)
        self.assertTrue(confirm_booking('No', self.state)['resume_booking'])
        self.assertFalse(self.state['loaner_requested'])
        self.assertIsNone(show_summary(self.state))
        update_booking_details(self.state, services=['oil_change'])
        self.assertIsNone(show_summary(self.state))
        update_booking_details(self.state, services=['general_service'])
        self.assertIn('Would you like to request one', show_summary(self.state))

    def test_orchestrator_offers_then_resumes(self):
        from agent import orchestrator as o
        selection = {'content': None, 'tool_calls': [{
            'id': 'call1', 'function': {'name': 'update_booking_details',
            'arguments': json.dumps({'services': ['oil_change', 'tyre_rotation', 'ac_check_refill']})}}]}
        with patch.object(o, 'call_moonshot', side_effect=[selection,
                {'content': 'What date and time would work for you?'}]):
            result = o.generate_response('I want oil change, tyre rotation and AC check', [], self.state)
        self.assertIn('2 hours 15 minutes', result['response'])
        self.assertNotIn('What date and time', result['response'])
        self.assertEqual(len(result['tool_calls']), 1)
        with patch.object(o, 'call_moonshot', return_value={
                'content': 'Loaner request noted. Would you prefer Monday morning or afternoon?'}) as llm:
            result = o.generate_response('Yes', [{'role': 'user', 'content': 'I prefer Monday'}], self.state)
        self.assertIn('Monday morning or afternoon', result['response'])
        self.assertIn('not as appointment confirmation', llm.call_args.args[0][0]['content'])
        self.assertIn('I prefer Monday', str(llm.call_args.args[0]))
        self.assertTrue(self.state['loaner_requested'])
        self.assertEqual(self.records(), [])


if __name__ == '__main__':
    unittest.main()
