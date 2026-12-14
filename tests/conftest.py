"""Isolated booking data for the new regression tests."""
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from config import TIMEZONE
from agent.booking_state import new_booking_state, update_booking_details
from services import availability_service as av, booking_service as bs


@pytest.fixture
def booking_data(tmp_path, monkeypatch):
    day = datetime.now(ZoneInfo(TIMEZONE)).date() + timedelta(days=7)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    slots = tmp_path / 'slots.json'
    bookings = tmp_path / 'bookings.json'
    slots.write_text(json.dumps({'slots': [
        {'id': 'S01', 'date': day.isoformat(), 'time': '09:00', 'available': True},
        {'id': 'S02', 'date': day.isoformat(), 'time': '16:00', 'available': True},
    ]}), encoding='utf-8')
    bookings.write_text('{"bookings": []}', encoding='utf-8')
    for module in (av, bs):
        monkeypatch.setattr(module, 'SLOTS_PATH', slots)
        monkeypatch.setattr(module, 'BOOKINGS_PATH', bookings)
    return slots, bookings


@pytest.fixture
def complete_draft(booking_data):
    state = new_booking_state()
    update_booking_details(
        state, customer_name='Test Customer', phone_number='9999999999',
        car_make='Hyundai', car_model='i20', services=['oil_change'],
        slot_id='S01',
    )
    return state
