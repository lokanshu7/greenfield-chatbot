from copy import deepcopy

from services.availability_service import get_available_slots
from services.business_rules import get_service_details
from services.booking_service import qualifies_for_loaner, validate_phone_number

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
        'loaner_requested': None,
    }


def missing_fields(state):
    missing = [field for field in REQUIRED_FIELDS if not state.get(field)]
    # An older in-progress session may contain an invalid phone number.
    if 'phone_number' not in missing:
        try:
            validate_phone_number(state['phone_number'])
        except ValueError:
            missing.append('phone_number')
    return missing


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
        if field == 'phone_number':
            value = validate_phone_number(changes[field])
        else:
            value = changes[field].strip()
            if not value:
                raise ValueError(f'{field} cannot be empty.')
        draft[field] = value

    if 'services' in changes:
        services = list(dict.fromkeys(changes['services']))
        get_service_details(services)
        if services != draft['services']:
            # A changed service selection requires a fresh preference.
            draft['loaner_requested'] = None
        draft['services'] = services

    if 'loaner_requested' in changes:
        preference = changes['loaner_requested']
        if type(preference) is not bool:
            raise ValueError('Loaner preference must be true or false.')
        if preference and not qualifies_for_loaner(draft['services']):
            raise ValueError('Free loaner cars require a service duration over two hours.')
        draft['loaner_requested'] = preference

    if draft['services'] and not qualifies_for_loaner(draft['services']):
        draft['loaner_requested'] = False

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
        result['loaner_eligible'] = qualifies_for_loaner(draft['services'])
    return result
