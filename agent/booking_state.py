import re
from copy import deepcopy

from services.availability_service import get_available_slots
from services.business_rules import get_service_details

REQUIRED_FIELDS = ('services', 'slot_id', 'customer_name', 'phone_number',
                   'car_make', 'car_model')


def new_booking_state():
    return {
        'status': 'idle',
        'owned_references': [],
        'customer_name': None,
        'phone_number': None,
        'car_make': None,
        'car_model': None,
        'services': [],
        'slot_id': None,
        'selected_slot': None,
    }


def missing_fields(state):
    return [field for field in REQUIRED_FIELDS if not state.get(field)]


def update_booking_details(state, **changes):
    """Validate a proposed state update; never write an appointment."""
    if changes.get('reset'):
        owned = list(state.get('owned_references', []))
        if state.get('status') == 'booked' and state.get('booking_reference'):
            owned.append(state['booking_reference'])
        state.clear()
        state.update(new_booking_state())
        state['owned_references'] = list(dict.fromkeys(owned))
        return {'state': deepcopy(state), 'missing_fields': missing_fields(state)}

    draft = deepcopy(state)
    for field in ('customer_name', 'phone_number', 'car_make', 'car_model'):
        if field not in changes:
            continue
        value = changes[field].strip()
        if not value:
            raise ValueError(f'{field} cannot be empty.')
        if field == 'phone_number':
            value = re.sub(r'[\s()-]', '', value)
            if not re.fullmatch(r'\+?\d{7,15}', value):
                raise ValueError('Please provide a valid phone number (7–15 digits).')
        draft[field] = value

    if 'services' in changes:
        services = list(dict.fromkeys(changes['services']))
        get_service_details(services)
        draft['services'] = services

    if changes.get('clear_slot'):
        draft['slot_id'] = None
        draft['selected_slot'] = None

    if 'slot_id' in changes:
        if not draft['services']:
            raise ValueError('Please select a service before selecting a slot.')
        draft['slot_id'] = changes['slot_id']

    if draft['slot_id']:
        slot = next((s for s in get_available_slots(draft['services'])
                     if s['id'] == draft['slot_id']), None)
        if slot is None:
            if 'slot_id' in changes:
                raise ValueError('The selected slot is unavailable or ineligible.')
            # A changed service or stale selection may invalidate the slot.
            draft['slot_id'] = None
            draft['selected_slot'] = None
        else:
            draft['selected_slot'] = slot

    missing = missing_fields(draft)
    draft['status'] = 'collecting_details' if missing else 'details_complete'
    state.clear()
    state.update(draft)
    result = {'state': deepcopy(state), 'missing_fields': missing}
    if draft['services']:
        result['service_details'] = get_service_details(draft['services'])
    return result
