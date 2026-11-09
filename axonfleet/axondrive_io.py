"""AxonDrive's system configuration (systems/*.json) as an AxonFleet configuration payload, and back.

The payload keeps the whole file under "system" so nothing is lost; motors are matched by id when two versions are compared.
"""
import json
import os

FORMAT = "axondrive.system/1"


def from_system(system: dict) -> dict:
    if not isinstance(system, dict) or "motors" not in system:
        raise ValueError("not an AxonDrive system configuration (no motors)")
    return {"format": FORMAT, "system": system}


def to_system(payload: dict) -> dict:
    if payload.get("format") != FORMAT:
        raise ValueError("not an AxonDrive system payload")
    return payload["system"]


def robot_type_of(system: dict) -> str:
    return str(system.get("robot") or "unknown")


def load_file(path):
    with open(path, encoding="utf-8") as fh:
        system = json.load(fh)
    return from_system(system), robot_type_of(system), os.path.splitext(os.path.basename(path))[0]


def save_file(payload, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(to_system(payload), fh, indent=2)
