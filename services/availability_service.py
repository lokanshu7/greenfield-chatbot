import json
from datetime import date as Date, datetime, time as Time
from zoneinfo import ZoneInfo

from config import SLOTS_PATH, BOOKINGS_PATH, TIMEZONE, MAX_RECOMMENDED_SLOTS
from services.business_rules import fits_working_hours, get_service_details
from services.booking_service import effective_availability

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

TIME_RANGES = {
    'morning': ('00:00', '12:00'),
    'afternoon': ('12:00', '17:00'),
    'evening': ('17:00', '24:00'),
}


def _validate_preferences(date, time, time_preference):
    if date is not None:
        if Date.fromisoformat(date).isoformat() != date:
            raise ValueError('Use YYYY-MM-DD for dates.')
        if Date.fromisoformat(date) < datetime.now(ZoneInfo(TIMEZONE)).date():
            raise ValueError('Please choose a date that is not in the past.')
    if time is not None:
        if Time.fromisoformat(time).strftime('%H:%M') != time or len(time) != 5:
            raise ValueError('Use HH:MM in 24-hour format.')
    if time_preference is not None and time_preference not in TIME_RANGES:
        raise ValueError('Use morning, afternoon or evening.')


def _matches_period(slot, preference):
    if preference is None:
        return True
    start, end = TIME_RANGES[preference]
    return start <= slot['time'] < end


def get_available_slots(services: list[str]):
    if services:
        get_service_details(services)
    data = json.loads(SLOTS_PATH.read_text(encoding='utf-8'))
    bookings = json.loads(BOOKINGS_PATH.read_text(encoding='utf-8'))
    now = datetime.now(ZoneInfo(TIMEZONE))
    results = []
    for slot in data['slots']:
        start = datetime.fromisoformat(
            f"{slot['date']}T{slot['time']}"
        ).replace(tzinfo=ZoneInfo(TIMEZONE))
        if not effective_availability(slot, bookings['bookings']) or start <= now:
            continue
        if services and not fits_working_hours(slot, services):
            continue
        results.append(dict(slot, available=True))
    return sorted(results, key=lambda s: (s['date'], s['time']))


def check_availability(services: list[str], date=None, time=None, time_preference=None):
    _validate_preferences(date, time, time_preference)
    return [s for s in get_available_slots(services)
            if (date is None or s['date'] == date)
            and (time is None or s['time'] == time)
            and _matches_period(s, time_preference)]


def recommend_next_available_slots(services: list[str], preferred_date=None,
                                   preferred_time=None, time_preference=None,
                                   preferred_weekday=None):
    _validate_preferences(preferred_date, preferred_time, time_preference)
    if preferred_weekday is not None:
        if not isinstance(preferred_weekday, str) or preferred_weekday.lower() not in WEEKDAYS:
            raise ValueError('Use a weekday from Monday to Sunday.')
        preferred_weekday = preferred_weekday.lower()
    if preferred_time and not preferred_date:
        preferred_date = datetime.now(ZoneInfo(TIMEZONE)).date().isoformat()
    slots = get_available_slots(services)
    if preferred_date:
        start = (preferred_date, preferred_time or '00:00')
        slots = [s for s in slots if (s['date'], s['time']) >= start]

    def rank(slot):
        weekday_matches = (preferred_weekday is None or
                           WEEKDAYS[Date.fromisoformat(slot['date']).weekday()] == preferred_weekday)
        return (not weekday_matches,
                not _matches_period(slot, time_preference),
                slot['date'], slot['time'])

    # Keep the ranked order: preferred weekday first, then preferred period,
    # then chronological order. Never invent slots to fill the limit.
    return sorted(slots, key=rank)[:MAX_RECOMMENDED_SLOTS]
