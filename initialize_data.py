import shutil
import json

from config import STARTER_DATA_DIR, SLOTS_PATH, BOOKINGS_PATH


def initialize_data():
    if not SLOTS_PATH.exists():
        shutil.copy(
            STARTER_DATA_DIR / "slots.json",
            SLOTS_PATH
        )

    if not BOOKINGS_PATH.exists():
        BOOKINGS_PATH.write_text(
            json.dumps({"bookings": []}, indent=4)
        )

    print("Data initialized successfully")


if __name__ == "__main__":
    initialize_data()
    