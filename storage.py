"""
Saving and loading the simulation.

saves/savegame.json  - the real save: map, squads, members, progress
saves/squads.csv     - a view-only copy of the squad list (for Excel); never loaded
"""
from __future__ import annotations

import csv
import json
import math
import os
from pathlib import Path

from config import ANOMALY_ARTIFACTS, ARTIFACT_PRICES, DEFENCE_BONUS, FACTIONS
from world import World

# Fixed paths next to this file, so they never depend on user input
SAVE_DIR = Path(__file__).resolve().parent / "saves"
SAVE_FILE = SAVE_DIR / "savegame.json"
CSV_FILE = SAVE_DIR / "squads.csv"

# Increase this if the save format changes, so old saves can be recognised
SAVE_VERSION = 8


class SaveError(Exception):
    """Raised when saving or loading fails, with a message to show the player."""


def save_game(world: World) -> str:
    """Write the save file and the CSV. Returns a message to show on screen."""
    data = {"save_version": SAVE_VERSION, "world": world.to_dict()}
    temp_file = SAVE_FILE.with_suffix(".tmp")
    try:
        SAVE_DIR.mkdir(exist_ok=True)
        # Write to a temporary file first, then swap it in. If something goes
        # wrong halfway, the previous save is still intact.
        temp_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(temp_file, SAVE_FILE)
    except OSError as error:
        raise SaveError("Could not write the save file") from error

    try:
        _write_squads_csv(world)
    except OSError:
        # Windows blocks writing while Excel has the file open. The real save is fine.
        return "Game saved, but squads.csv is locked (open in Excel?)"
    return "Game saved"


def _write_squads_csv(world: World) -> None:
    """One row per squad member."""
    # ";" and "utf-8-sig" make the file open correctly in Polish Excel.
    # newline="" stops the csv module from producing blank lines on Windows.
    with open(CSV_FILE, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(
            [
                "faction",
                "squad",
                "member_id",
                "member_name",
                "location",
                "travelling_to",
                "squad_money",
                "squad_supplies",
                "squad_artifacts",
            ]
        )
        for group in world.groups:
            target = group.target_location_id
            travelling_to = "" if target is None else f"L{target}"
            for member in group.members:
                writer.writerow(
                    [
                        group.faction,
                        group.name,
                        member.id,
                        member.name,
                        f"L{group.location_id}",
                        travelling_to,
                        group.money,
                        round(group.supplies),
                        ", ".join(group.artifacts),
                    ]
                )


def load_game() -> World:
    """Read the save file and return a new World, or raise SaveError."""
    try:
        data = json.loads(SAVE_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise SaveError("No saved game yet (press F5 to save)") from error
    except OSError as error:
        raise SaveError("Could not read the save file") from error
    except (ValueError, RecursionError) as error:  # not valid JSON or text
        raise SaveError("The save file is damaged") from error

    # A save can be edited by hand, so check it before trusting it
    try:
        if data["save_version"] != SAVE_VERSION:
            raise SaveError("This save is from a different version")
        _check(data["world"])
        return World.from_dict(data["world"])
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError) as error:
        raise SaveError("The save file is damaged") from error


def _require(condition: bool) -> None:
    """Small helper: stop loading if a check is not true."""
    if not condition:
        raise ValueError("invalid save data")


def _is_int(value: object) -> bool:
    # type(...) is int, because isinstance(True, int) is surprisingly True
    return type(value) is int


def _is_number(value: object) -> bool:
    # isfinite rejects the special values "infinity" and "not a number"
    return type(value) in (int, float) and math.isfinite(value)


def _check(world: dict) -> None:
    """Raise an error if the saved values could break the simulation."""
    _require(_is_number(world["width"]) and world["width"] > 0)
    _require(_is_number(world["height"]) and world["height"] > 0)
    _require(_is_int(world["seed"]) and _is_int(world["tick_count"]))

    warning = world["emission_warning"]
    _require(warning is None or _is_number(warning))
    _require(_is_number(world["calm_time"]) and _is_number(world["emission_flash"]))

    locations = world["locations"]
    _require(len(locations) > 0)
    for index, loc in enumerate(locations):
        # location_by_id relies on each id matching its position in the list
        _require(_is_int(loc["id"]) and loc["id"] == index)
        _require(_is_number(loc["x"]) and _is_number(loc["y"]))
        _require(loc["kind"] in DEFENCE_BONUS)
        _require(isinstance(loc["anomaly_type"], str))
        if loc["kind"] == "anomaly":
            _require(loc["anomaly_type"] in ANOMALY_ARTIFACTS)
        # Only a base must have an owner; other places may have none ("")
        _require(loc["owner"] in FACTIONS or (loc["owner"] == "" and loc["kind"] != "base"))
        _require(_is_number(loc["income_time"]))
        _require(_is_int(loc["money"]) and loc["money"] >= 0)
        _require(_is_int(loc["artifacts_left"]) and loc["artifacts_left"] >= 0)
        _require(_is_number(loc["spawn_time"]) and _is_number(loc["round_time"]))

    def valid_location(value: object) -> bool:
        return _is_int(value) and 0 <= value < len(locations)

    connected = set()
    for a_id, b_id in world["edges"]:
        _require(valid_location(a_id) and valid_location(b_id))
        connected.update((a_id, b_id))
    _require(len(connected) == len(locations))  # every location has at least one path

    for counters in (world["squads_made"], world["members_made"]):
        _require(isinstance(counters, dict))
        _require(all(name in FACTIONS and _is_int(n) for name, n in counters.items()))

    groups = {group["id"]: group for group in world["groups"]}
    _require(len(groups) == len(world["groups"]))  # no id is used twice
    _require(_is_int(world["next_group_id"]))
    _require(all(_is_int(id_) and id_ < world["next_group_id"] for id_ in groups))

    for group in world["groups"]:
        _require(isinstance(group["name"], str))
        _require(group["faction"] in FACTIONS)
        _require(valid_location(group["location_id"]))
        for key in ("target_location_id", "previous_location_id", "post_id"):
            _require(group[key] is None or valid_location(group[key]))
        _require(_is_number(group["travel_progress"]))
        _require(_is_number(group["travel_duration"]) and group["travel_duration"] > 0)
        for key in ("searching", "resupplying", "guarding", "fighting", "attacking"):
            _require(type(group[key]) is bool)
        for key in (
            "search_progress",
            "resupply_progress",
            "guard_time",
            "think_time",
            "secure_time",
            "supplies",
        ):
            _require(_is_number(group[key]))
        _require(_is_int(group["fight_start_count"]))
        _require(isinstance(group["task"], str))
        if group["fighting"]:
            _require(group["target_location_id"] is None)  # nobody fights while walking

        _require(_is_int(group["money"]) and group["money"] >= 0)
        _require(isinstance(group["artifacts"], list))
        _require(all(name in ARTIFACT_PRICES for name in group["artifacts"]))
        _require(group["hunt_time_left"] is None or _is_number(group["hunt_time_left"]))
        _require(isinstance(group["route"], list))
        _require(all(valid_location(stop) for stop in group["route"]))
        _require(len(group["members"]) > 0)
        for member in group["members"]:
            _require(_is_int(member["id"]) and isinstance(member["name"], str))

    events = world["events"]
    _require(isinstance(events, list) and all(isinstance(e, str) for e in events))
