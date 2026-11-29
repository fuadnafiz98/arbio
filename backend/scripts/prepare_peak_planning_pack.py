"""Prepare a separate replay pack for a live-workflow demonstration."""

import argparse
import copy
import json
import shutil
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "data" / "pack"
OUTPUT = SOURCE.parent / ".peak-planning-demo"

LOFT = "unt-01c572fed84c"
WORK = "unt-467bd4d4d64f"
BALCONY = "unt-6afae923ccc8"
WORK_CHECKOUT = "rsv-c3c3c18f9dec"
BALCONY_CHECKOUT = "rsv-03585cf0370c"
WORK_ARRIVAL = "rsv-peak-workstay"


def prep(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for source in SOURCE.glob("*.json"):
        shutil.copyfile(source, destination / source.name)

    def read(name):
        return json.loads((destination / name).read_text())

    def write(name, content):
        (destination / name).write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n")

    stays = read("reservations.json")
    indexed = {row["resourceId"]: row for row in stays}
    indexed[WORK_CHECKOUT].update(departureDate="2026-11-28", checkOutTime="11:15")
    indexed[BALCONY_CHECKOUT].update(departureDate="2026-11-26", lifecycleState="completed")
    incoming = copy.deepcopy(indexed["rsv-7d4f21c4d58c"])
    incoming.update(
        resourceId=WORK_ARRIVAL,
        externalId="98000627",
        channelReservationId="DIR-PEAK-WORK",
        unitResourceId=WORK,
        listingName="Kanalblick Work and Stay",
        checkInTime="15:30",
        departureDate="2026-12-03",
        channelName="direct",
    )
    incoming["guest"].update(
        firstName="Mina",
        lastName="Schneider",
        fullName="Mina Schneider",
        email="mina.schneider@example.test",
        phone=None,
    )
    stays.append(incoming)
    write("reservations.json", stays)

    jobs = read("cleaning_and_repairs.json")
    for job in jobs:
        if job["reservationResourceId"] == WORK_CHECKOUT:
            job.update(scheduledDate="2026-11-28", scheduledTime="11:30")
        if job["reservationResourceId"] == BALCONY_CHECKOUT:
            job.update(
                status="finished",
                statusName="Finished",
                scheduledDate="2026-11-26",
                finishedAt="2026-11-26T12:30:00+01:00",
            )
    jobs.extend(
        [
            {
                "jobId": 39801101,
                "unitResourceId": LOFT,
                "listingExternalId": "LST-7305",
                "reservationResourceId": None,
                "name": "Secure the loose vanity panel before cleaning",
                "department": "maintenance",
                "status": "not_started",
                "statusName": "Not Started",
                "assignees": [],
                "planning": {
                    "ready": True,
                    "required_before_arrival": True,
                    "duration_minutes": 45,
                    "skills": ["on_site_check"],
                    "created_at": "2026-11-25T14:00:00+01:00",
                },
            },
            {
                "jobId": 39801102,
                "unitResourceId": BALCONY,
                "listingExternalId": "LST-7302",
                "reservationResourceId": None,
                "name": "Secure the coat hook",
                "department": "maintenance",
                "status": "not_started",
                "statusName": "Not Started",
                "assignees": [],
                "planning": {
                    "ready": True,
                    "duration_minutes": 30,
                    "skills": ["on_site_check"],
                    "created_at": "2026-11-18T14:00:00+01:00",
                },
            },
        ]
    )
    write("cleaning_and_repairs.json", jobs)
    # Checkout, acceptance, absence, and evidence are supplied through the real UI/API.
    write("situations.json", [])
    meta = read("_meta.json")
    for name, count in (
        ("situations", 0),
        ("reservations", len(stays)),
        ("cleaning_and_repairs", len(jobs)),
    ):
        meta["counts"][f"{name}.json"] = count
    write("_meta.json", meta)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    target = parser.parse_args().output.resolve()
    if target == SOURCE:
        parser.error("Specify a destination other than the source pack.")
    prep(target)
    print(target)
