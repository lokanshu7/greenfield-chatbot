"""Booking persistence and conversation orchestration regression tests."""
import json
from unittest.mock import patch

import pytest

from agent import orchestrator as o
from agent.confirmation import show_summary
from services import booking_service as bs, availability_service as av


def records(booking_data):
    return json.loads(booking_data[1].read_text())['bookings']


def test_successful_booking_persists_data(complete_draft, booking_data):
    show_summary(complete_draft)
    assert records(booking_data) == []
    with patch.object(o, 'call_moonshot') as llm:
        result = o.generate_response('Yes', [], complete_draft)
    llm.assert_not_called()
    assert len(records(booking_data)) == 1
    booking = records(booking_data)[0]
    assert booking['booking_reference'] in result['response']
    assert booking['status'] == 'confirmed'
    assert complete_draft['status'] == 'booked'
    slots = json.loads(booking_data[0].read_text())['slots']
    assert next(s for s in slots if s['id'] == 'S01')['available'] is False


def test_same_slot_cannot_be_booked_twice(booking_data):
    details = dict(customer_name='Test Customer', phone_number='9999999999',
                   car_make='Hyundai', car_model='i20', services=['oil_change'],
                   slot_id='S01')
    bs.book_appointment(**details)
    with pytest.raises(ValueError):
        bs.book_appointment(**details)
    assert len(records(booking_data)) == 1
    assert 'S01' not in [s['id'] for s in av.get_available_slots(['oil_change'])]


def test_information_does_not_reauthorize_booking(complete_draft, booking_data):
    show_summary(complete_draft)
    answer = 'An oil change takes 45 minutes.'
    with patch.object(o, 'call_moonshot', return_value={'content': answer}):
        result = o.generate_response('How long does an oil change take?', [], complete_draft)
    assert result['response'] == answer
    assert complete_draft['status'] != 'awaiting_confirmation'
    assert 'confirmation_snapshot' not in complete_draft
    assert records(booking_data) == []


def test_service_exploration_does_not_authorize_booking(complete_draft, booking_data):
    show_summary(complete_draft)
    answer = 'You could add a general service. Which service would you prefer?'
    with patch.object(o, 'call_moonshot', return_value={'content': answer}):
        result = o.generate_response('What can I add to qualify for a loaner?', [], complete_draft)
    assert result['response'] == answer
    assert complete_draft['services'] == ['oil_change']
    assert complete_draft['status'] != 'awaiting_confirmation'
    assert 'confirmation_snapshot' not in complete_draft
    assert records(booking_data) == []


def test_successful_update_produces_one_official_summary(complete_draft, booking_data):
    show_summary(complete_draft)
    update = {'content': None, 'tool_calls': [{
        'id': 'call1', 'function': {'name': 'update_booking_details',
                                   'arguments': json.dumps({'car_model': 'Creta'})},
    }]}
    # Simulate the exact kind of duplicate summary emitted by the model.
    final = {'content': '**Booking summary**\nVehicle: Hyundai Creta\nReply Yes.'}
    with patch.object(o, 'call_moonshot', side_effect=[update, final]):
        result = o.generate_response('Change my car to a Hyundai Creta', [], complete_draft)
    assert result['response'].lower().count('booking summary') == 1
    assert 'Hyundai Creta' in result['response']
    assert complete_draft['confirmation_snapshot']['car_model'] == 'Creta'
    assert records(booking_data) == []
