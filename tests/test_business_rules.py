"""Service catalogue calculations and operating-hour boundaries."""
import pytest

from services.business_rules import fits_working_hours, get_service_details


def test_individual_service_price_and_duration():
    assert get_service_details(['oil_change']) == {
        'total_price': 2500, 'total_duration': 45,
    }


def test_combined_service_price_and_duration():
    assert get_service_details(['oil_change', 'tyre_rotation']) == {
        'total_price': 3700, 'total_duration': 75,
    }


def test_invalid_service_selection():
    for services in ([], ['nonexistent_service']):
        with pytest.raises(ValueError):
            get_service_details(services)


def test_sunday_closed():
    assert not fits_working_hours({'date': '2027-01-17', 'time': '09:00'}, ['oil_change'])


def test_exact_closing_time_allowed():
    assert fits_working_hours({'date': '2027-01-11', 'time': '15:00'}, ['general_service'])


def test_service_exceeding_closing_time_rejected():
    for slot in ({'date': '2027-01-13', 'time': '16:00'},
                 {'date': '2027-01-16', 'time': '12:30'}):
        assert not fits_working_hours(slot, ['general_service'])
