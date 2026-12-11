import json
import logging
import re
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from filelock import FileLock
from config import SLOTS_PATH, BOOKINGS_PATH, TIMEZONE
from services.business_rules import get_service_details, fits_working_hours

logger = logging.getLogger(__name__)


def save_json(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding='utf-8')
    temp.replace(path)


def validate_phone_number(phone):
    """Validate Indian mobile-number format and return the 10-digit number."""
    error = 'Please enter a valid 10-digit Indian mobile number, optionally starting with +91.'
    if not isinstance(phone, str):
        raise ValueError(error)
    # Allow common formatting, but never silently discard letters or extra digits.
    number = re.sub(r'[\s()-]', '', phone)
    if number.startswith('+91'):
        number = number[3:]
    if not re.fullmatch(r'[6-9][0-9]{9}', number):
        raise ValueError(error)
    return number


def normalize_phone(phone):
    # Keep existing-record comparisons compatible with previously stored numbers.
    try:
        return validate_phone_number(phone)
    except ValueError:
        return re.sub(r'[^0-9]', '', phone)


def is_active(booking):
    return booking.get('status', 'confirmed') == 'confirmed'


def appointment_start(booking):
    return datetime.fromisoformat(f"{booking['date']}T{booking['time']}").replace(tzinfo=ZoneInfo(TIMEZONE))


def cancellation_fee(booking, now=None):
    now = now or datetime.now(ZoneInfo(TIMEZONE))
    remaining = appointment_start(booking) - now
    if remaining <= timedelta(0):
        raise ValueError('Only upcoming appointments can be replaced.')
    return 0 if remaining >= timedelta(hours=4) else 300


def get_existing_bookings(phone_number, owned_references):
    # A phone number alone is not authorization to see another customer's data.
    now = datetime.now(ZoneInfo(TIMEZONE))
    with FileLock(str(SLOTS_PATH) + '.lock'):
        data = json.loads(BOOKINGS_PATH.read_text(encoding='utf-8'))
        return [b for b in data['bookings'] if is_active(b)
                and b['booking_reference'] in owned_references
                and normalize_phone(b['phone_number']) == normalize_phone(phone_number)
                and appointment_start(b) > now]


def effective_availability(slot, bookings):
    records = [b for b in bookings if b['slot_id'] == slot['id']]
    if any(is_active(b) for b in records):
        return False
    if any(b.get('status') == 'cancelled' for b in records):
        return True
    return slot['available']


def qualifies_for_loaner(services):
    """Duration eligibility only; availability and licence are not verified."""
    return bool(services) and get_service_details(services)['total_duration'] > 120


def book_appointment(customer_name, phone_number, car_make, car_model,
                     services, slot_id, *, replace_reference=None,
                     expected_fee=None, owned_references=(), expected_existing=None,
                     loaner_requested=False):
    with FileLock(str(SLOTS_PATH) + '.lock'):
        slots_data = json.loads(SLOTS_PATH.read_text(encoding='utf-8'))
        bookings_data = json.loads(BOOKINGS_PATH.read_text(encoding='utf-8'))
        bookings = bookings_data['bookings']
        now = datetime.now(ZoneInfo(TIMEZONE))
        if not all(isinstance(v, str) and v.strip() for v in
                   (customer_name, phone_number, car_make, car_model)):
            raise ValueError('Missing customer details.')
        phone_number = validate_phone_number(phone_number)
        details = get_service_details(services)
        if type(loaner_requested) is not bool:
            raise ValueError('Choose whether to request a loaner car.')
        if loaner_requested and not qualifies_for_loaner(services):
            raise ValueError('Free loaner cars require a service duration over two hours.')
        existing = [b for b in bookings if is_active(b)
                    and b['booking_reference'] in owned_references
                    and normalize_phone(b['phone_number']) == normalize_phone(phone_number)
                    and appointment_start(b) > now]
        if expected_existing is not None and set(expected_existing) != {b['booking_reference'] for b in existing}:
            raise ValueError('Your existing appointments changed. Review the booking options again.')
        old = None
        if replace_reference:
            old = next((b for b in existing if b['booking_reference'] == replace_reference), None)
            if old is None:
                raise ValueError('The previous appointment is no longer eligible for replacement.')
            if cancellation_fee(old, now) != expected_fee:
                raise ValueError('The cancellation fee changed. Review the new fee before confirming.')
        slot = next((s for s in slots_data['slots'] if s['id'] == slot_id), None)
        if (slot is None or not effective_availability(slot, bookings)
                or appointment_start(slot) <= now or not fits_working_hours(slot, services)):
            raise ValueError('The new slot is unavailable or ineligible.')
        reference = 'GM-' + uuid.uuid4().hex[:10].upper()
        booking = dict(booking_reference=reference, customer_name=customer_name,
                       phone_number=phone_number, car_make=car_make, car_model=car_model,
                       services=services, slot_id=slot_id, date=slot['date'],
                       time=slot['time'], status='confirmed',
                       loaner_requested=loaner_requested, **details)
        if old is not None:
            old.update(status='cancelled', cancelled_at=now.isoformat(),
                       cancellation_fee=expected_fee, replaced_by=reference)
            booking['replaces'] = replace_reference
        bookings.append(booking)
        # Both booking status changes commit together in the authoritative file.
        save_json(BOOKINGS_PATH, bookings_data)
        # slots.json is a projection; readers reconcile it against booking records.
        for item in slots_data['slots']:
            item['available'] = effective_availability(item, bookings)
        try:
            save_json(SLOTS_PATH, slots_data)
        except OSError:
            logger.exception('Booking committed; slot projection could not be refreshed.')
        return booking
