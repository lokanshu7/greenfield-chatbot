import re
from datetime import datetime, timedelta
from config import KNOWLEDGE_BASE_PATH


def load_service_catalogue():
    document = KNOWLEDGE_BASE_PATH.read_text(encoding="utf-8")

    catalogue = {}

    for line in document.splitlines():
        if not line.startswith("|") or "₹" not in line:
            continue

        name, price, duration = [
            value.strip() for value in line.strip("|").split("|")
        ]

        service_id = re.sub(
            r"[^a-z0-9]+", "_", name.lower()
        ).strip("_")

        minutes = int(re.search(r"\d+", duration).group())

        if "hour" in duration:
            minutes *= 60

        catalogue[service_id] = {
            "name": name,
            "price": int(price.replace("₹", "").replace(",", "")),
            "duration_minutes": minutes
        }

    return catalogue


SERVICE_CATALOGUE = load_service_catalogue()


def get_service_details(services: list[str]):
    if not services:
        raise ValueError("At least one service is required")

    for service in services:
        if service not in SERVICE_CATALOGUE:
            raise ValueError(f"Unknown service: {service}")

    return {
        "total_price": sum(
            SERVICE_CATALOGUE[s]["price"] for s in services
        ),
        "total_duration": sum(
            SERVICE_CATALOGUE[s]["duration_minutes"] for s in services
        )
    }


def fits_working_hours(slot: dict, services: list[str]):
    start = datetime.fromisoformat(
        f"{slot['date']}T{slot['time']}"
    )

    weekday = start.weekday()

    if weekday == 6:
        return False

    opening_hour = 9 if weekday == 5 else 8
    closing_hour = 14 if weekday == 5 else 18

    opening = start.replace(hour=opening_hour, minute=0)
    closing = start.replace(hour=closing_hour, minute=0)

    duration = get_service_details(services)["total_duration"]
    end = start + timedelta(minutes=duration)

    return start >= opening and end <= closing
