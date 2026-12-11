import re
from copy import deepcopy

from agent.booking_state import missing_fields
from services.availability_service import get_available_slots, recommend_next_available_slots
from services.booking_service import book_appointment, get_existing_bookings, cancellation_fee
from services.business_rules import SERVICE_CATALOGUE, get_service_details

FIELDS = ('customer_name', 'phone_number', 'car_make', 'car_model', 'services', 'slot_id')


def is_confirmation(query):
    return bool(re.fullmatch(
        r'yes(?:,?\s*(?:please(?:\s+confirm(?:\s+it)?)?|confirm(?:\s+it)?|book\s+it))?[.!]?',
        query.strip(), re.IGNORECASE))


def response(text, debug=None):
    return {'response': text, 'tool_calls': debug or []}


def clear_authorization(state):
    for key in ('confirmation_snapshot', 'existing_choice', 'existing_options'):
        state.pop(key, None)
    if state['status'] in ('awaiting_confirmation', 'awaiting_existing_choice'):
        state['status'] = 'details_complete'


def show_summary(state):
    if missing_fields(state) or state['status'] == 'booked':
        return None
    slot = next((s for s in get_available_slots(state['services']) if s['id'] == state['slot_id']), None)
    if slot is None:
        clear_authorization(state)
        state.update(slot_id=None, selected_slot=None, status='collecting_details')
        return 'That slot is no longer available. Please choose another slot.'
    state['selected_slot'] = slot
    existing = get_existing_bookings(state['phone_number'], state.get('owned_references', []))
    options = {b['booking_reference']: cancellation_fee(b) for b in existing}
    choice = state.get('existing_choice')
    if options and (not choice or choice['options'] != options):
        state.pop('confirmation_snapshot', None)
        state.pop('existing_choice', None)
        state.update(status='awaiting_existing_choice', existing_options=options)
        lines = []
        for b in existing:
            ref = b['booking_reference']
            names = ', '.join(SERVICE_CATALOGUE[s]['name'] for s in b['services'])
            lines.append(f"- **{ref}** — {b['date']} at {b['time']}, {names}. Cancellation fee: ₹{options[ref]}.")
        return ('You already have an upcoming appointment:\n\n' + '\n'.join(lines)
                + f"\n\nNew appointment: {slot['date']} at {slot['time']}."
                + '\n\nReply **Keep** to keep your existing appointment(s) and book the new one, or '
                + ('**Replace** to cancel the existing appointment when the new one is booked.' if len(options) == 1
                   else '**Replace GM-...** with the reference of the appointment to replace.')
                + '\nNo appointment will be changed until you confirm the final summary.')
    if not options:
        choice = {'options': {}, 'replace_reference': None, 'fee': None}
    details = get_service_details(state['services'])
    names = ', '.join(SERVICE_CATALOGUE[s]['name'] for s in state['services'])
    state['confirmation_snapshot'] = deepcopy({k: state[k] for k in FIELDS})
    state['existing_choice'] = deepcopy(choice)
    state['status'] = 'awaiting_confirmation'
    action = ''
    if choice['replace_reference']:
        action = (f"\n- Replace appointment: {choice['replace_reference']}"
                  f"\n- Cancellation fee: ₹{choice['fee']} (recorded, not collected online)")
    elif options:
        action = '\n- Existing appointments: Keep all'
    return (f"**Booking summary**\n\n- Name: {state['customer_name']}\n- Phone: {state['phone_number']}"
            f"\n- Vehicle: {state['car_make']} {state['car_model']}\n- Services: {names}"
            f"\n- Appointment: {slot['date']} at {slot['time']} ({slot['id']})"
            f"\n- Estimated duration: {details['total_duration']} minutes"
            f"\n- Base price: ₹{details['total_price']:,}" + action
            + '\n\nReply **Yes** to confirm, or tell me what to change.')


def confirm_booking(query, state):
    text = query.strip().rstrip('.!').strip()
    if state['status'] == 'awaiting_existing_choice':
        options = state.get('existing_options', {})
        ref = None
        if re.fullmatch(r'keep(?: (?:both|all|existing(?: appointment)?))?', text, re.I):
            pass
        elif text.lower() == 'replace' and len(options) == 1:
            ref = next(iter(options))
        elif re.fullmatch(r'replace GM-[A-Z0-9]+', text, re.I):
            ref = text.split()[-1].upper()
            if ref not in options:
                return response('Please choose one of the displayed booking references.')
        elif is_confirmation(query) or text.lower() == 'replace':
            return response('Please reply Keep, or Replace with the booking reference if there are multiple appointments. Nothing has changed.')
        else:
            return None  # other requests go through the regular conversation
        state['existing_choice'] = {'options': deepcopy(options), 'replace_reference': ref,
                                    'fee': options[ref] if ref else None}
        return response(show_summary(state))
    if not is_confirmation(query):
        return None
    if state['status'] == 'booked':
        return response(f"Your appointment is already booked. Reference: {state['booking_reference']}.")
    snapshot = state.get('confirmation_snapshot')
    choice = state.get('existing_choice')
    if state['status'] != 'awaiting_confirmation' or not snapshot or choice is None:
        return None
    if missing_fields(state) or snapshot != {k: state[k] for k in FIELDS}:
        clear_authorization(state)
        return response('The booking details changed. Please review them before confirming.')
    clear_authorization(state)
    debug = [{'tool': 'book_appointment', 'arguments': deepcopy(snapshot)}]
    try:
        booking = book_appointment(**snapshot, replace_reference=choice['replace_reference'],
                                   expected_fee=choice['fee'], owned_references=state.get('owned_references', []),
                                   expected_existing=list(choice['options']))
    except ValueError as error:
        debug[0]['result'] = {'error': str(error)}
        if any(s['id'] == state['slot_id'] for s in get_available_slots(state['services'])):
            return response(str(error) + '\n\n' + (show_summary(state) or ''), debug)
        old_slot = state.get('selected_slot') or {}
        state.update(slot_id=None, selected_slot=None, status='collecting_details')
        alternatives = recommend_next_available_slots(state['services'], preferred_date=old_slot.get('date'),
                                                       preferred_time=old_slot.get('time'))
        debug.append({'tool': 'recommend_next_available_slots', 'result': alternatives})
        lines = '\n'.join(f"- {s['date']} at {s['time']} ({s['id']})" for s in alternatives)
        return response('The new appointment could not be booked. Your existing appointments remain unchanged.'
                        + ('\n\nAvailable alternatives:\n' + lines if lines else '\n\nPlease call 080-1234-5678.'), debug)
    ref = booking['booking_reference']
    state.setdefault('owned_references', []).append(ref)
    state.update(status='booked', booking_reference=ref)
    debug[0]['result'] = booking
    extra = (f"\n\nPrevious appointment {choice['replace_reference']} cancelled. Cancellation fee: ₹{choice['fee']}."
             if choice['replace_reference'] else '')
    return response(f"Your appointment has been successfully booked!\n\n**Booking reference: {ref}**"
                    f"\n\nWe look forward to seeing you on {booking['date']} at {booking['time']}." + extra, debug)
