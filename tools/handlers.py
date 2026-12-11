from rag.retriever import retrieve
from services import availability_service


def search_knowledge_base(query: str) -> dict:
    return {'query': query, 'results': retrieve(query)}


def check_availability(services: list[str], date=None, time=None,
                       time_preference=None) -> dict:
    slots = availability_service.check_availability(
        services, date, time, time_preference
    )
    return {'services': services, 'slots': slots,
            'service_eligibility_checked': bool(services)}


def recommend_next_available_slots(services: list[str], preferred_date=None,
                                   preferred_time=None, time_preference=None) -> dict:
    slots = availability_service.recommend_next_available_slots(
        services, preferred_date, preferred_time, time_preference
    )
    return {'services': services, 'slots': slots,
            'time_preference': time_preference,
            'service_eligibility_checked': bool(services)}


# Explicit allowlist. The booking service is NOT exposed yet.
TOOL_HANDLERS = {
    'search_knowledge_base': search_knowledge_base,
    'check_availability': check_availability,
    'recommend_next_available_slots': recommend_next_available_slots,
}
