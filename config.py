"""
All the numbers and rules you may want to tweak, in one place.

Only plain values live here. The logic that uses them is in world.py.
Times are in seconds, chances are between 0.0 (never) and 1.0 (always).
"""
from __future__ import annotations

# --- map ---
NUM_LOCATIONS = 48
MIN_DISTANCE = 55.0  # smallest gap between two locations, in pixels
MIN_TRADERS = 6
MAX_TRADERS = 10
MIN_ANOMALIES = 8

# --- factions: name -> color (red, green, blue) ---
# The first letter is used in member names ("Human D4"), so keep the letters different
FACTIONS = {
    "Loners": (180, 200, 120),
    "Duty": (220, 80, 80),
    "Freedom": (90, 160, 220),
    "Bandits": (215, 150, 50),
    "Scientists": (170, 140, 230),
}

# Fixed diplomacy: these pairs fight each other, everyone else is at peace
HOSTILE_PAIRS = [
    ("Duty", "Freedom"),
    ("Bandits", "Loners"),
    ("Bandits", "Duty"),
    ("Bandits", "Freedom"),
    ("Bandits", "Scientists"),
]


def are_hostile(a: str, b: str) -> bool:
    """True if factions a and b fight each other (the order does not matter)."""
    return (a, b) in HOSTILE_PAIRS or (b, a) in HOSTILE_PAIRS


# --- squads ---
SQUAD_SIZE = 5
# Random number per faction, from-to. One squad guards the base, so keep at least 2.
START_SQUADS = (2, 6)
MAX_SQUADS = 20  # per faction
SQUAD_LIMITS = {"Scientists": 5}  # exceptions to MAX_SQUADS
TRAVEL_SPEED = 35.0  # pixels per second

# --- tasks (ranges are counted in nodes, not pixels) ---
ENGAGE_RANGE = 3  # defend our nodes, or ambush, up to this many nodes away
SECURE_RANGE = 6  # look for nodes to take over up to this many nodes away
RIVAL_RANGE = 8  # how far Duty and Freedom march to attack each other
TASK_INTERVAL = 3.0  # a waiting squad looks for a new task this often

# --- money ---
START_MONEY = (100, 500)  # each starting squad gets a random amount in this range
BASE_START_MONEY = 2000
DEPOSIT_ABOVE = 1000  # squads with more money than this take it to their base
KEEP_MONEY = 300  # what they keep after depositing
MEMBER_PRICE = 1000
SQUAD_PRICE = 5000

# --- supplies ---
MAX_SUPPLIES = 100.0
SUPPLY_PRICE = 2  # money per unit
LOW_SUPPLIES = 20.0  # below this, a squad goes shopping
REFILL_BELOW = 70.0  # a squad already at a shop refills if it has less than this
RESUPPLY_TIME = 3.0  # seconds it takes to buy supplies at a shop
DRAIN_NORMAL = 0.3  # units per second: walking or standing
DRAIN_SEARCH = 0.5
DRAIN_COMBAT = 3.0
NO_SUPPLIES_FACTOR = 0.5  # walking speed and strength at 0 supplies

# --- artifacts ---
# Anomaly type -> list of (name, price, chance weight)
# Weights 60/30/10 mean: 60% common, 30% uncommon, 10% rare
ANOMALY_ARTIFACTS = {
    "Electro": [("Sparkler", 400, 60), ("Flash", 900, 30), ("Moonlight", 2000, 10)],
    "Burner": [("Droplets", 300, 60), ("Fireball", 800, 30), ("Crystal", 1800, 10)],
    "Vortex": [("Stone Flower", 500, 60), ("Night Star", 1000, 30), ("Gravi", 2200, 10)],
    "Fruit Punch": [("Slime", 300, 60), ("Slug", 800, 30), ("Mica", 1900, 10)],
}
# The same data as a simple price list: {"Sparkler": 200, "Flash": 450, ...}
ARTIFACT_PRICES = {
    name: price for options in ANOMALY_ARTIFACTS.values() for name, price, _ in options
}
MAX_ANOMALY_ARTIFACTS = 3  # an anomaly never holds more than this
ARTIFACT_SPAWN_TIME = 90.0  # a new artifact appears this often, if there is room
SEARCH_TIME = 4.0
FIND_CHANCE = 0.15
DEATH_CHANCE = 0.02
SECOND_DEATH_CHANCE = 0.2  # when someone dies, chance that a second one does too
HUNT_TIME_LIMIT = 30.0  # how long a squad keeps hunting after its first artifact

# --- combat ---
# How much of the attackers' hit chance the defenders' cover removes.
# Only the owner of a place gets this bonus.
DEFENCE_BONUS = {"anomaly": 0.0, "camp": 0.15, "ruins": 0.30, "trader": 0.30, "base": 0.50}
ROUND_TIME = 1.0
HIT_CHANCE = 0.07  # per member per round: chance to kill one enemy
FLEE_BELOW = 0.5  # a squad reduced to this part of its size may flee...
FLEE_CHANCE = 0.4  # ...with this chance per round
# A squad attacks only if its odds are at least this good (1.0 = an equal fight).
# Squads close enough to help are counted on both sides.
MIN_ATTACK_ODDS = 0.8

# --- area control (every node except bases) ---
SECURE_TIME = 10.0  # how long a squad must stand on a node to take it
TRADER_INCOME = 200  # money a trader pays its owner...
INCOME_INTERVAL = 60.0  # ...every this many seconds

# --- bases ---
GUARD_TIME = 60.0  # a guard can be relieved after this long

# --- faction behaviour (the logic is in World._choose_job) ---
RIVALS = {"Duty": "Freedom", "Freedom": "Duty"}
SURPLUS_MONEY = 2000  # rivals attack only with this much stored in their bases...
SURPLUS_SQUADS = 3  # ...and at least this many squads
WEAK_SQUAD = 3  # Bandits ambush squads with this many members or fewer

# --- emissions ---
EMISSION_MIN_GAP = 180.0  # never two emissions closer together than this
EMISSION_CHANCE = 1 / 120  # per second after that gap, so about every 5 minutes
EMISSION_WARNING = (5.0, 15.0)  # random time to find shelter
# Safe places, best first
SHELTER_KINDS = ["base", "trader", "ruins"]
