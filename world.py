"""
A-Life zone simulation: map, factions, squads, bases and combat.

This file is ONLY simulation logic. The numbers it uses are in config.py, and
main.py *shows* what we compute here.

Where to start reading: World.tick() is called every frame and runs everything.
World._decide() is the "brain" of a squad.
"""
from __future__ import annotations

import heapq
import math
import random
from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

import config
from config import are_hostile


# @dataclass builds a simple "container" class for us (constructor, __repr__, etc.)
@dataclass
class Location:
    """One place on the map: a *node* in the travel graph."""

    id: int  # 0, 1, 2, ... used to look up locations and edges
    x: float
    y: float
    kind: str = "camp"  # "camp", "ruins", "anomaly", "trader" or "base"
    anomaly_type: str = ""  # e.g. "Electro"; empty if this is not an anomaly

    # Faction that controls this place; empty = nobody. Bases always have an owner.
    owner: str = ""
    money: int = 0  # money stored here (only used by bases)
    income_time: float = 0.0  # seconds since the last payment (only used by traders)

    # Only used by anomalies
    artifacts_left: int = 0  # how many artifacts can still be found here
    spawn_time: float = 0.0  # seconds since the last new artifact appeared

    round_time: float = 0.0  # seconds since the last combat round here


@dataclass
class Member:
    """One person in a squad. Each member is drawn as one dot."""

    id: int  # number inside the faction: 1, 2, 3, ...
    name: str  # e.g. "Human D4" = fourth human of Duty


@dataclass
class Group:
    """One squad. A faction can have several of them."""

    id: int
    name: str  # e.g. "Duty 2"
    faction: str  # e.g. "Duty"
    location_id: int  # where the squad is, or where it left from if it is walking
    members: list[Member] = field(default_factory=list)

    # --- walking along one edge ---
    target_location_id: Optional[int] = None  # None = standing still
    travel_progress: float = 0.0  # 0.0 = just left, 1.0 = arrived
    travel_duration: float = 1.0  # seconds, calculated from the distance
    previous_location_id: Optional[int] = None  # attackers fall back to here
    # Planned stops still ahead, e.g. [4, 0, 8]. Empty = no plan
    route: list[int] = field(default_factory=list)
    task: str = "waiting"  # what the squad is doing; "engage" also affects decisions
    think_time: float = 0.0  # seconds until a waiting squad looks for a new task
    secure_time: float = 0.0  # seconds spent securing the current node
    # The place this squad is responsible for: it secures it, then guards or hunts there
    post_id: Optional[int] = None

    # --- what the squad carries ---
    money: int = 0
    supplies: float = config.MAX_SUPPLIES
    artifacts: list[str] = field(default_factory=list)

    # --- artifact hunting ---
    searching: bool = False
    search_progress: float = 0.0
    # None = no timer; otherwise seconds left before the squad goes to sell
    hunt_time_left: Optional[float] = None

    # --- resupplying at a shop ---
    resupplying: bool = False
    resupply_progress: float = 0.0

    # --- guarding a base ---
    guarding: bool = False
    guard_time: float = 0.0

    # --- combat ---
    # All fighting squads at one location are in the same fight
    fighting: bool = False
    attacking: bool = False  # which side: True = attackers, False = defenders
    fight_start_count: int = 0  # members when this squad joined the fight

    # @property lets us write group.count (no brackets) although it is a function
    @property
    def count(self) -> int:
        return len(self.members)

    @property
    def strength(self) -> float:
        """Fighting power: number of members, reduced when supplies have run out."""
        return self.count * (1.0 if self.supplies > 0 else config.NO_SUPPLIES_FACTOR)


@dataclass
class World:
    """Everything the simulation knows. The same seed always gives the same map."""

    width: float
    height: float
    seed: int

    locations: list[Location] = field(default_factory=list)
    # Each edge is a pair of location ids: (3, 7) means L3 and L7 are connected
    edges: list[tuple[int, int]] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    tick_count: int = 0
    events: list[str] = field(default_factory=list)  # recent messages for main.py

    # --- emissions ---
    emission_warning: Optional[float] = None  # seconds until it strikes; None = calm
    calm_time: float = 0.0  # seconds since the last emission
    emission_flash: float = 0.0  # seconds the red screen still lasts (only for drawing)

    # Counters, so names and ids are never reused
    next_group_id: int = 0
    squads_made: dict[str, int] = field(default_factory=dict)  # faction -> how many so far
    members_made: dict[str, int] = field(default_factory=dict)

    _rng: random.Random = field(init=False, repr=False)
    # For each location id -> ids of its neighbors, e.g. _adjacency[3] == [1, 5, 8]
    _adjacency: dict[int, list[int]] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        """Dataclass calls this right after __init__: build the whole zone."""
        self._rng = random.Random(self.seed)
        self._build_map()
        self._create_factions()

    # =========================================================================
    # Building the map
    # =========================================================================

    def _build_map(self) -> None:
        """Scatter locations, decide what each one is, and connect them with paths."""
        margin = 60.0  # keep circles away from the border
        points: list[tuple[float, float]] = []
        # Try random points, keeping only those far enough from all the others
        for _ in range(config.NUM_LOCATIONS * 200):
            if len(points) >= config.NUM_LOCATIONS:
                break
            x, y = self._random_point(margin)
            if all(math.hypot(x - px, y - py) >= config.MIN_DISTANCE for px, py in points):
                points.append((x, y))
        # If the map is too crowded for that, place the rest anywhere
        while len(points) < config.NUM_LOCATIONS:
            points.append(self._random_point(margin))

        kinds = ["camp", "ruins", "anomaly", "trader"]
        # enumerate gives (index, value), so each id matches its position in the list
        self.locations = [
            Location(i, x, y, self._rng.choice(kinds)) for i, (x, y) in enumerate(points)
        ]
        self._place_bases()
        self._limit_traders()
        self._ensure_kind("trader", config.MIN_TRADERS)
        self._ensure_kind("anomaly", config.MIN_ANOMALIES)
        for loc in self.locations:
            if loc.kind == "anomaly":
                loc.anomaly_type = self._rng.choice(list(config.ANOMALY_ARTIFACTS))
                loc.artifacts_left = self._rng.randint(1, config.MAX_ANOMALY_ARTIFACTS)

        # Connect every pair of locations that are close to each other
        connect_radius = min(self.width, self.height) * 0.16
        self.edges = []
        self._adjacency = {loc.id: [] for loc in self.locations}
        for i, a in enumerate(self.locations):
            for b in self.locations[i + 1 :]:  # i + 1: look at each pair only once
                if self._distance(a, b) <= connect_radius:
                    self._add_edge(a.id, b.id)
        # Short paths alone can leave separate "islands", so join them together
        self._connect_islands()

    def _random_point(self, margin: float) -> tuple[float, float]:
        return (
            self._rng.uniform(margin, self.width - margin),
            self._rng.uniform(margin, self.height - margin),
        )

    def _place_bases(self) -> None:
        """Give each faction one base, spread as far apart as possible."""
        bases = [self._rng.choice(self.locations)]
        while len(bases) < len(config.FACTIONS):
            # For each location: how far is the closest base? Take the one where
            # that distance is the largest.
            bases.append(
                max(self.locations, key=lambda loc: min(self._distance(loc, b) for b in bases))
            )
        owners = list(config.FACTIONS)
        self._rng.shuffle(owners)
        # zip pairs up two lists: first base with first owner, and so on
        for base, owner in zip(bases, owners):
            base.kind = "base"
            base.owner = owner
            base.money = config.BASE_START_MONEY

    def _limit_traders(self) -> None:
        """Turn random traders into camps or ruins until there are few enough."""
        traders = [loc for loc in self.locations if loc.kind == "trader"]
        self._rng.shuffle(traders)
        # [MAX_TRADERS:] skips the ones we keep and gives us the rest
        for loc in traders[config.MAX_TRADERS :]:
            loc.kind = self._rng.choice(["camp", "ruins"])

    def _ensure_kind(self, kind: str, minimum: int) -> None:
        """Turn camps or ruins into `kind` until there are at least `minimum` of them."""
        while sum(loc.kind == kind for loc in self.locations) < minimum:
            candidates = [loc for loc in self.locations if loc.kind in ("camp", "ruins")]
            if not candidates:
                return
            self._rng.choice(candidates).kind = kind

    def _add_edge(self, a_id: int, b_id: int) -> None:
        """Create a two-way path between two locations."""
        self.edges.append((a_id, b_id))
        self._adjacency[a_id].append(b_id)
        self._adjacency[b_id].append(a_id)

    def _reachable_from(self, start_id: int) -> set[int]:
        """
        All location ids you can walk to from start_id (including itself).

        This is a "flood fill": visit a place, note its neighbors, visit those,
        and so on until there is nowhere new to go.
        """
        visited = {start_id}
        to_visit = [start_id]
        while to_visit:
            current = to_visit.pop()
            for neighbor in self._adjacency[current]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    to_visit.append(neighbor)
        return visited

    def _connect_islands(self) -> None:
        """Add the shortest missing paths until every location is reachable."""
        while True:
            inside = self._reachable_from(self.locations[0].id)
            if len(inside) == len(self.locations):
                return
            # Every pair with one end inside our island and the other end outside
            pairs = [
                (a, b)
                for a in self.locations
                if a.id in inside
                for b in self.locations
                if b.id not in inside
            ]
            a, b = min(pairs, key=lambda pair: self._distance(pair[0], pair[1]))
            self._add_edge(a.id, b.id)

    # =========================================================================
    # Creating squads
    # =========================================================================

    def _create_factions(self) -> None:
        """Put the starting squads into each faction's base."""
        for base in self.bases():
            # The * unpacks the pair: randint(*(2, 6)) is the same as randint(2, 6)
            number = self._rng.randint(*config.START_SQUADS)
            for _ in range(min(number, self.max_squads(base.owner))):
                squad = self._create_squad(base.owner, base.id)
                squad.money = self._rng.randint(*config.START_MONEY)
        self._update_bases()  # chooses the guards
        self.events = []

    def _create_squad(self, faction: str, location_id: int) -> Group:
        self.squads_made[faction] = self.squads_made.get(faction, 0) + 1
        squad = Group(
            id=self.next_group_id,
            name=f"{faction} {self.squads_made[faction]}",
            faction=faction,
            location_id=location_id,
        )
        self.next_group_id += 1
        for _ in range(config.SQUAD_SIZE):
            self._add_member(squad)
        self.groups.append(squad)
        return squad

    def _add_member(self, group: Group) -> Member:
        """Create a new person with the next free number in the faction."""
        number = self.members_made.get(group.faction, 0) + 1
        self.members_made[group.faction] = number
        # faction[0] is the first letter: "Duty" -> "D", giving "Human D1"
        member = Member(id=number, name=f"Human {group.faction[0]}{number}")
        group.members.append(member)
        return member

    # =========================================================================
    # Saving and loading
    # =========================================================================

    def to_dict(self) -> dict:
        """Turn the whole world into plain dicts and lists, ready to be saved as JSON."""
        version, numbers, gauss = self._rng.getstate()
        return {
            "width": self.width,
            "height": self.height,
            "seed": self.seed,
            "tick_count": self.tick_count,
            "next_group_id": self.next_group_id,
            "squads_made": dict(self.squads_made),
            "members_made": dict(self.members_made),
            "locations": [asdict(loc) for loc in self.locations],
            "edges": [list(edge) for edge in self.edges],
            "groups": [asdict(group) for group in self.groups],
            "events": list(self.events),
            "emission_warning": self.emission_warning,
            "calm_time": self.calm_time,
            "emission_flash": self.emission_flash,
            # Saving the generator means future "random" choices also continue
            "rng_state": [version, list(numbers), gauss],
        }

    @classmethod
    def from_dict(cls, data: dict) -> World:
        """The reverse of to_dict: rebuild a World from saved data."""
        # This generates a fresh map first; we then replace it with the saved one
        world = cls(width=data["width"], height=data["height"], seed=data["seed"])
        world.tick_count = data["tick_count"]
        world.next_group_id = data["next_group_id"]
        world.squads_made = dict(data["squads_made"])
        world.members_made = dict(data["members_made"])
        world.events = list(data["events"])
        world.emission_warning = data["emission_warning"]
        world.calm_time = data["calm_time"]
        world.emission_flash = data["emission_flash"]

        # Location(**d) passes each dict entry as a named argument (id=..., x=..., ...)
        world.locations = [Location(**d) for d in data["locations"]]
        world.edges = []
        world._adjacency = {loc.id: [] for loc in world.locations}
        for a_id, b_id in data["edges"]:
            world._add_edge(a_id, b_id)

        world.groups = []
        for d in data["groups"]:
            fields = dict(d)  # copy, so we do not modify the caller's data
            fields["members"] = [Member(**m) for m in d["members"]]
            world.groups.append(Group(**fields))

        version, numbers, gauss = data["rng_state"]
        world._rng.setstate((version, tuple(numbers), gauss))
        return world

    # =========================================================================
    # Looking things up
    # =========================================================================

    def location_by_id(self, loc_id: int) -> Location:
        return self.locations[loc_id]  # ids match list positions

    def neighbors(self, loc_id: int) -> list[int]:
        """All location ids reachable in one travel step from loc_id."""
        return list(self._adjacency.get(loc_id, []))

    def bases(self, faction: Optional[str] = None) -> list[Location]:
        """All bases, or only those owned by one faction."""
        return [
            loc
            for loc in self.locations
            if loc.kind == "base" and (faction is None or loc.owner == faction)
        ]

    def squads_of(self, faction: str) -> list[Group]:
        return [g for g in self.groups if g.faction == faction and g.members]

    def standing_at(self, loc_id: int) -> list[Group]:
        """Living squads that are at a location and not walking."""
        return [
            g
            for g in self.groups
            if g.members and g.target_location_id is None and g.location_id == loc_id
        ]

    def guard_of(self, base_id: int) -> Optional[Group]:
        # next(..., None) gives the first match, or None if there is no match
        return next((g for g in self.standing_at(base_id) if g.guarding), None)

    def _enemies_at(self, loc_id: int, faction: str) -> list[Group]:
        return [g for g in self.standing_at(loc_id) if are_hostile(g.faction, faction)]

    def _is_dangerous(self, loc: Location, faction: str) -> bool:
        """Enemy bases and places with enemy squads: only enter these to attack."""
        enemy_base = loc.kind == "base" and are_hostile(loc.owner, faction)
        return enemy_base or bool(self._enemies_at(loc.id, faction))

    def _is_shop_for(self, loc: Location, faction: str) -> bool:
        """Traders and bases serve everyone except enemies of their owner."""
        return loc.kind in ("trader", "base") and not are_hostile(loc.owner, faction)

    def max_squads(self, faction: str) -> int:
        return config.SQUAD_LIMITS.get(faction, config.MAX_SQUADS)

    def _is_free(self, loc: Location) -> bool:
        """Nobody owns it, or its owner has no squads and no bases left."""
        return not self.squads_of(loc.owner) and not self.bases(loc.owner)

    def _can_secure(self, loc: Location, faction: str) -> bool:
        """True if this faction may take the place: it is free, or owned by an enemy."""
        if loc.kind == "base" or loc.owner == faction:
            return False
        if faction == "Bandits" and loc.kind in ("anomaly", "trader"):
            return False
        if faction == "Scientists" and (
            loc.kind != "anomaly" or self.owns_kind("Scientists", "anomaly")
        ):
            return False
        return self._is_free(loc) or are_hostile(loc.owner, faction)

    def owns_kind(self, faction: str, kind: str) -> bool:
        return any(loc.kind == kind and loc.owner == faction for loc in self.locations)

    def defence_bonus(self, loc: Location, faction: str) -> float:
        """Cover for a faction defending this place. Only the owner gets any."""
        return config.DEFENCE_BONUS[loc.kind] if loc.owner == faction else 0.0

    @staticmethod
    def _distance(a: Location, b: Location) -> float:
        return math.hypot(a.x - b.x, a.y - b.y)  # straight line (Pythagoras)

    def _log_event(self, text: str) -> None:
        """Record a short message and keep only the latest 12."""
        self.events.append(text)
        self.events = self.events[-12:]

    # =========================================================================
    # The main step
    # =========================================================================

    def tick(self, dt: float) -> None:
        """Advance the whole simulation by dt seconds."""
        self.tick_count += 1
        for group in self.groups:
            if group.members:
                self._tick_group(group, dt)
        for loc in self.locations:
            self._tick_fight(loc, dt)
            self._tick_anomaly(loc, dt)
            self._tick_income(loc, dt)
        self._tick_emission(dt)
        self.groups = [g for g in self.groups if g.members]  # remove wiped-out squads
        self._update_bases()
        self._buy_squads()

    def _tick_group(self, group: Group, dt: float) -> None:
        """Use supplies, run timers, then continue whatever the squad is doing."""
        if group.fighting:
            drain = config.DRAIN_COMBAT
        elif group.searching:
            drain = config.DRAIN_SEARCH
        else:
            drain = config.DRAIN_NORMAL
        group.supplies = max(0.0, group.supplies - drain * dt)

        if group.hunt_time_left is not None:
            group.hunt_time_left = max(0.0, group.hunt_time_left - dt)

        if group.fighting:
            return  # _tick_fight takes care of fighting squads

        if group.target_location_id is not None:
            speed = 1.0 if group.supplies > 0 else config.NO_SUPPLIES_FACTOR
            group.travel_progress += dt * speed / group.travel_duration
            if group.travel_progress >= 1.0:
                self._arrive(group)
            return

        if group.searching:
            group.search_progress += dt / config.SEARCH_TIME
            if group.search_progress >= 1.0:
                self._finish_artifact_search(group)
            return

        if group.resupplying:
            group.resupply_progress += dt / config.RESUPPLY_TIME
            if group.resupply_progress >= 1.0:
                self._finish_resupply(group)
            return

        self._decide(group, dt)

    # =========================================================================
    # Decisions
    # =========================================================================

    def _decide(self, group: Group, dt: float) -> None:
        """
        A standing squad chooses what to do. The order is the priority: the first
        thing that applies wins, and `return` skips everything below it.
        """
        here = self.location_by_id(group.location_id)
        if self.emission_warning is not None:
            self._seek_shelter(group, here)
            return

        if not group.guarding and self._handle_enemies_here(group):
            return

        if self._is_shop_for(here, group.faction):
            if self._use_shop(group, here):
                return  # squad started resupplying; wait until it finishes

        if group.guarding:
            group.guard_time += dt
            return  # guards stay until somebody relieves them

        if group.route:
            # Stop and capture unowned/enemy nodes along the road before moving on
            if (
                group.task not in ("retreat", "aid", "shelter")
                and self._can_secure(here, group.faction)
                and self._keep_securing(group, here, dt)
            ):
                return
            if self._next_stop_is_ok(group):
                self._start_walking(group, group.route.pop(0))  # take the next stop
                return
            group.route = []  # the way is blocked or the target is gone: think again
        elif group.task == "secure" and self._keep_securing(group, here, dt):
            return

        # Thinking every frame would be wasteful, so waiting squads do it now and then
        group.think_time -= dt
        if group.think_time > 0:
            return
        group.think_time = config.TASK_INTERVAL
        group.task = "waiting"

        if group.supplies < config.LOW_SUPPLIES and self._go_shopping(group):
            return

        if group.artifacts:
            if group.hunt_time_left and here.artifacts_left > 0 and here.owner == group.faction:
                self._start_search(group)  # still time left: keep hunting
                return
            if self._go_to_nearest(
                group, "sell", lambda loc: self._is_shop_for(loc, group.faction)
            ):
                return

        if self._wants_own_base(group) and self._go_to_nearest(
            group, "go to base", lambda loc: loc.kind == "base" and loc.owner == group.faction
        ):
            return

        if self._go_to_unguarded_base(group):
            return

        self._choose_job(group)

    # =========================================================================
    # Faction behaviour
    # =========================================================================

    def _choose_job(self, group: Group) -> None:
        """
        What the squad does when nothing is urgent. Each faction has its own style:

        - Loners: want a trader and an anomaly, then only take free places
        - Duty, Freedom: the same start, then attack and expand towards their rival
        - Bandits: want a trader, then ambush and expand, but never claim anomalies
        - Scientists: want one anomaly, everybody else stays at the base
        """
        faction = group.faction

        # Without an anomaly squad a faction earns little, so this comes before guarding
        # traders. It matters most after an emission, when all anomalies lose their owner.
        if faction != "Bandits" and not self._has_anomaly_squad(faction):
            if self._take_post(
                group, lambda loc: loc.owner == faction and loc.kind == "anomaly"
            ):
                return
            if self._take_post(
                group,
                lambda loc: loc.kind == "anomaly" and self._can_secure(loc, faction),
                config.SECURE_RANGE,
            ):
                return

        # Squads at our anomalies and traders keep their post
        post = self._valid_post(group)
        if faction == "Scientists" and post is not None and post.kind != "anomaly":
            group.post_id = post = None  # Scientists guard nothing except anomalies
        if post is not None and post.kind in ("anomaly", "trader") and self._go_to_post(group):
            return

        # Everybody defends places they own
        if self._go_engage(group, lambda loc: loc.owner == faction, config.ENGAGE_RANGE):
            return

        # One squad for each of our anomalies and traders
        for kind in ("anomaly",) if faction == "Scientists" else ("anomaly", "trader"):
            if self._take_post(group, lambda loc: loc.owner == faction and loc.kind == kind):
                return

        # Something important is missing: take it, by force if we have good odds
        needed = self._needed_kinds(faction)
        if needed:
            if self._take_post(
                group,
                lambda loc: loc.kind in needed and self._can_secure(loc, faction),
                config.SECURE_RANGE,
            ):
                return
            if self._go_engage(
                group,
                lambda loc: loc.kind in needed and self._can_secure(loc, faction),
                config.SECURE_RANGE,
            ):
                return

        if faction in config.RIVALS and self._has_surplus(faction):
            rival = config.RIVALS[faction]
            if self._go_engage(
                group, lambda loc: self._belongs_to(loc, rival), config.RIVAL_RANGE
            ):
                return
        if faction == "Bandits":
            # Bandits want at least one camp/ruins next to an anomaly to stage ambushes
            if not self._owns_ambush_node("Bandits"):
                if self._take_post(
                    group,
                    lambda loc: self._next_to_anomaly(loc) and self._can_secure(loc, "Bandits"),
                    config.SECURE_RANGE,
                ):
                    return
            # Ambush any weak/hunting enemy next to our nodes
            if self._go_engage(group, self._is_ambush_target, config.ENGAGE_RANGE):
                return
            # Surplus Bandits wait at owned nodes adjacent to anomalies for prey
            if self._take_post(
                group, lambda loc: loc.owner == "Bandits" and self._next_to_anomaly(loc)
            ):
                return

        # Guard our ruins, then our camps. The squad's own post counts as a candidate too.
        for kind in () if faction == "Scientists" else ("ruins", "camp"):
            if self._take_post(group, lambda loc: loc.owner == faction and loc.kind == kind):
                return

        if self._take_post(
            group, lambda loc: self._wants_to_expand_to(faction, loc), config.SECURE_RANGE
        ):
            return

        # Nothing to do: wait at the base
        self._go_to_nearest(
            group, "go to base", lambda loc: loc.kind == "base" and loc.owner == faction
        )

    def _has_anomaly_squad(self, faction: str) -> bool:
        """Is any squad of this faction working at an anomaly, or on its way to one?"""
        return any(
            g.post_id is not None and self.location_by_id(g.post_id).kind == "anomaly"
            for g in self.squads_of(faction)
        )

    def _needed_kinds(self, faction: str) -> list[str]:
        """Which important kinds of places this faction does not own yet."""
        if faction == "Bandits":
            wanted: list[str] = []
        elif faction == "Scientists":
            wanted = ["anomaly"]
        else:
            wanted = ["trader", "anomaly"]
        return [kind for kind in wanted if not self.owns_kind(faction, kind)]

    def _has_surplus(self, faction: str) -> bool:
        stored = sum(base.money for base in self.bases(faction))
        return (
            stored >= config.SURPLUS_MONEY
            and len(self.squads_of(faction)) >= config.SURPLUS_SQUADS
        )

    def _next_to_anomaly(self, loc: Location) -> bool:
        """True if this camp or ruins is directly adjacent to an anomaly."""
        return loc.kind in ("camp", "ruins") and any(
            self.location_by_id(n).kind == "anomaly" for n in self.neighbors(loc.id)
        )

    def _owns_ambush_node(self, faction: str) -> bool:
        return any(loc.owner == faction and self._next_to_anomaly(loc) for loc in self.locations)

    def _belongs_to(self, loc: Location, faction: str) -> bool:
        """The faction owns this place or has a squad standing on it."""
        return loc.owner == faction or any(
            g.faction == faction for g in self.standing_at(loc.id)
        )

    def _is_ambush_target(self, loc: Location) -> bool:
        """For Bandits: a hunting or weak enemy squad right next to one of their places."""
        if not any(
            self.location_by_id(n).owner == "Bandits" for n in self.neighbors(loc.id)
        ):
            return False
        return any(
            loc.kind == "anomaly" and g.post_id == loc.id  # a squad working at an anomaly
            or g.count <= config.WEAK_SQUAD
            or g.supplies <= 0
            for g in self._enemies_at(loc.id, "Bandits")
        )

    def _wants_to_expand_to(self, faction: str, loc: Location) -> bool:
        """Is this a place the faction would take although it does not need it?"""
        if not self._can_secure(loc, faction) or faction == "Scientists":
            return False
        if faction == "Bandits":
            return loc.kind not in ("anomaly", "trader")
        if faction == "Loners" or self._needed_kinds(faction):
            return self._is_free(loc)

        # Duty and Freedom: the rival's places, or free ones on the rival's side
        rival = config.RIVALS[faction]
        if loc.owner == rival:
            return True
        our_bases, rival_bases = self.bases(faction), self.bases(rival)
        if not our_bases or not rival_bases:
            return self._is_free(loc)
        to_rival = min(self._distance(loc, base) for base in rival_bases)
        between_bases = min(self._distance(a, b) for a in our_bases for b in rival_bases)
        return self._is_free(loc) and to_rival < between_bases

    # =========================================================================
    # Posts: places a squad is responsible for
    # =========================================================================

    def _valid_post(self, group: Group) -> Optional[Location]:
        """The squad's post, or None if it has none or may no longer have it."""
        if group.post_id is None:
            return None
        post = self.location_by_id(group.post_id)
        if post.owner == group.faction or self._can_secure(post, group.faction):
            return post
        group.post_id = None
        return None

    def _take_post(
        self,
        group: Group,
        is_wanted: Callable[[Location], bool],
        max_stops: Optional[int] = None,
    ) -> bool:
        """Become responsible for the nearest wanted place that no other squad has."""
        taken = {g.post_id for g in self.squads_of(group.faction) if g is not group}

        def is_target(loc: Location) -> bool:
            return loc.id not in taken and is_wanted(loc)

        if is_target(self.location_by_id(group.location_id)):
            group.post_id = group.location_id
        else:
            route = self._find_route(group, is_target, max_stops)
            if not route:
                return False
            group.post_id = route[-1]
        return self._go_to_post(group)

    def _go_to_post(self, group: Group) -> bool:
        """Walk to the post, or do its work if we are there. False if we cannot reach it."""
        post = self.location_by_id(group.post_id)
        if group.location_id != post.id:
            if post.owner != group.faction:
                task = "secure"
            else:
                task = "hunt" if post.kind == "anomaly" else "garrison"
            if self._go_to_nearest(group, task, lambda loc: loc.id == post.id):
                return True
            group.post_id = None
            return False

        if post.owner != group.faction:
            group.task = "secure"
            group.secure_time = 0.0
        elif post.kind != "anomaly":
            if group.faction == "Bandits" and self._next_to_anomaly(post):
                group.task = "ambush"
            else:
                group.task = "garrison"
        elif post.artifacts_left > 0:
            self._start_search(group)
        else:
            group.task = "wait for artifacts"
        return True

    def _keep_securing(self, group: Group, here: Location, dt: float) -> bool:
        """Stand here until the place is ours. False when the job is over."""
        if not self._can_secure(here, group.faction):
            return False  # it is ours now, or a peaceful faction was faster
        group.secure_time += dt
        if group.secure_time >= config.SECURE_TIME:
            here.owner = group.faction
            here.income_time = 0.0
            group.think_time = 0.0
            self._log_event(f"{group.name} secured the {here.kind} L{here.id}")
        return True

    def _next_stop_is_ok(self, group: Group) -> bool:
        """Check the next stop again, because things may have changed since we planned."""
        stop = self.location_by_id(group.route[0])
        dangerous = self._is_dangerous(stop, group.faction)
        if group.task == "engage" and len(group.route) == 1:
            # Last step before the attack: is the enemy still there, and still beatable?
            return dangerous and self._attack_odds(group, stop) >= config.MIN_ATTACK_ODDS
        return not dangerous

    def _go_to_nearest(
        self, group: Group, task: str, is_goal: Callable[[Location], bool]
    ) -> bool:
        """Plan a safe route to the nearest matching location. False if there is no trip."""
        group.route = self._find_route(group, is_goal)
        if group.route:
            group.task = task
        return bool(group.route)  # an empty list counts as False

    def _go_engage(
        self, group: Group, is_wanted: Callable[[Location], bool], max_stops: int
    ) -> bool:
        """Attack the closest wanted place with enemies, if we have a good chance to win."""

        def is_target(loc: Location) -> bool:
            return (
                loc.id != group.location_id
                and is_wanted(loc)
                and self._is_dangerous(loc, group.faction)
                and self._attack_odds(group, loc) >= config.MIN_ATTACK_ODDS
            )

        group.route = self._find_route(group, is_target, max_stops, attack=True)
        if group.route:
            group.task = "engage"
        return bool(group.route)

    def _go_shopping(self, group: Group) -> bool:
        """Head for a place where this squad can actually pay for supplies."""
        enough = int(config.LOW_SUPPLIES) * config.SUPPLY_PRICE
        if group.money >= enough or group.artifacts:
            return self._go_to_nearest(
                group, "resupply", lambda loc: self._is_shop_for(loc, group.faction)
            )
        # No money: only our own base can help, because the base pays
        return self._go_to_nearest(
            group,
            "resupply",
            lambda loc: loc.kind == "base" and loc.owner == group.faction and loc.money >= enough,
        )

    def _wants_own_base(self, group: Group) -> bool:
        """Is there money to deposit, or a missing member we can pay for?"""
        if group.money > config.DEPOSIT_ABOVE:
            return True
        stored = max((base.money for base in self.bases(group.faction)), default=0)
        return group.count < config.SQUAD_SIZE and group.money + stored >= config.MEMBER_PRICE

    def _go_to_unguarded_base(self, group: Group) -> bool:
        """Return to defend one of our bases, unless another squad is already on its way."""
        for base in self.bases(group.faction):
            if self.guard_of(base.id) is not None:
                continue
            someone_coming = any(
                base.id == g.target_location_id or base.id in g.route
                for g in self.squads_of(group.faction)
            )
            if not someone_coming and self._go_to_nearest(
                group, "defend base", lambda loc: loc.id == base.id
            ):
                return True
        return False

    # =========================================================================
    # Walking
    # =========================================================================

    def _find_route(
        self,
        group: Group,
        is_goal: Callable[[Location], bool],
        max_stops: Optional[int] = None,
        attack: bool = False,
    ) -> list[int]:
        """
        Route to the nearest location where is_goal(location) is True.

        Returns the stops to visit (without the start), or [] if there is nowhere to go.
        Dangerous places are never walked through. Only an attack may end in one.

        With max_stops, "nearest" means the fewest nodes; otherwise the shortest walk.

        This is Dijkstra's algorithm: always continue from the cheapest place
        reached so far. The first goal we reach is therefore the nearest one.
        """
        # A heap is a list that always hands back its smallest item first.
        # Each item is (cost, location id, walking distance, stops on the way)
        to_visit: list = [((0, 0.0), group.location_id, 0.0, [])]
        visited: set[int] = set()
        while to_visit:
            _, current_id, distance, path = heapq.heappop(to_visit)
            if current_id in visited:
                continue  # we already found a better way here
            visited.add(current_id)
            current = self.location_by_id(current_id)
            blocked = bool(path) and self._is_dangerous(current, group.faction)
            if (attack or not blocked) and is_goal(current):
                return path
            if blocked or (max_stops is not None and len(path) >= max_stops):
                continue  # do not walk any further from here
            for next_id in self.neighbors(current_id):
                if next_id in visited:
                    continue
                new_distance = distance + self._distance(current, self.location_by_id(next_id))
                new_path = path + [next_id]
                # Tuples are compared left to right: stops first, then distance
                stops = len(new_path) if max_stops is not None else 0
                heapq.heappush(to_visit, ((stops, new_distance), next_id, new_distance, new_path))
        return []

    def _start_walking(self, group: Group, target_id: int) -> None:
        """Send the squad along one edge. time = distance / speed"""
        here = self.location_by_id(group.location_id)
        there = self.location_by_id(target_id)
        group.target_location_id = target_id
        group.travel_duration = max(self._distance(here, there) / config.TRAVEL_SPEED, 0.2)
        group.travel_progress = 0.0
        group.searching = False
        group.resupplying = False
        group.guarding = False

    def _arrive(self, group: Group) -> None:
        """The squad reaches the end of an edge."""
        group.previous_location_id = group.location_id
        group.location_id = group.target_location_id
        group.target_location_id = None
        group.travel_progress = 0.0
        group.secure_time = 0.0  # fresh capture timer at the new node
        group.think_time = 0.0  # decide what to do next right away

        if self.emission_warning is not None:
            return  # _seek_shelter decides what happens next
        if self._join_fight(group) or self._handle_enemies_here(group):
            return

        # Relieve a guard who has been on duty long enough
        here = self.location_by_id(group.location_id)
        if here.kind == "base" and here.owner == group.faction:
            guard = self.guard_of(here.id)
            if (
                guard is not None
                and not guard.fighting
                and guard.guard_time >= config.GUARD_TIME
                and group.count >= guard.count
            ):
                guard.guarding = False
                self._make_guard(group)

    # =========================================================================
    # Shops and bases
    # =========================================================================

    def _use_shop(self, group: Group, here: Location) -> bool:
        """
        Sell artifacts, hire, deposit, and start timed resupplying if needed.
        Returns True if the squad began resupplying (so it waits before leaving).
        """
        own_base = here.kind == "base" and here.owner == group.faction

        if group.artifacts:
            earned = sum(config.ARTIFACT_PRICES[name] for name in group.artifacts)
            self._log_event(
                f"{group.name} sold {len(group.artifacts)} artifact(s) at L{here.id} for {earned}"
            )
            group.money += earned
            group.artifacts = []
            group.hunt_time_left = None

        if own_base:
            while (
                group.count < config.SQUAD_SIZE and group.money + here.money >= config.MEMBER_PRICE
            ):
                self._pay(group, here, config.MEMBER_PRICE)
                member = self._add_member(group)
                self._log_event(f"{group.name} hired {member.name} at L{here.id}")

            if group.money > config.DEPOSIT_ABOVE:
                deposit = group.money - config.KEEP_MONEY
                group.money -= deposit
                here.money += deposit
                self._log_event(f"{group.name} stored {deposit} at L{here.id}")

        if group.supplies < config.REFILL_BELOW:
            available = group.money + (here.money if own_base else 0)
            missing = int(config.MAX_SUPPLIES - group.supplies)
            if min(missing, available // config.SUPPLY_PRICE) > 0:
                group.resupplying = True
                group.resupply_progress = 0.0
                group.task = "resupply"
                return True
        return False

    def _finish_resupply(self, group: Group) -> None:
        """Complete buying supplies after RESUPPLY_TIME seconds at the shop."""
        group.resupplying = False
        group.resupply_progress = 0.0
        here = self.location_by_id(group.location_id)
        if not self._is_shop_for(here, group.faction):
            return
        own_base = here.kind == "base" and here.owner == group.faction
        available = group.money + (here.money if own_base else 0)
        missing = int(config.MAX_SUPPLIES - group.supplies)
        units = min(missing, available // config.SUPPLY_PRICE)
        if units > 0:
            self._pay(group, here, units * config.SUPPLY_PRICE)
            group.supplies += units
        group.think_time = 0.0

    def _tick_income(self, loc: Location, dt: float) -> None:
        """An owned trader regularly pays its owner's nearest base."""
        if loc.kind != "trader" or not loc.owner:
            return
        loc.income_time += dt
        if loc.income_time < config.INCOME_INTERVAL:
            return
        loc.income_time = 0.0
        bases = self.bases(loc.owner)
        if bases:
            nearest = min(bases, key=lambda base: self._distance(loc, base))
            nearest.money += config.TRADER_INCOME
            self._log_event(
                f"Trader L{loc.id} paid {config.TRADER_INCOME} to {loc.owner} (L{nearest.id})"
            )

    def _pay(self, group: Group, base: Location, price: int) -> None:
        """The squad pays first; the base covers whatever the squad cannot."""
        from_squad = min(group.money, price)
        group.money -= from_squad
        base.money -= price - from_squad

    def _make_guard(self, group: Group) -> None:
        group.guarding = True
        group.guard_time = 0.0
        group.route = []
        group.task = "guard"
        group.post_id = None

    def _update_bases(self) -> None:
        """Every base without a guard gets one, if a suitable squad is standing there."""
        for base in self.bases():
            if self.guard_of(base.id) is not None:
                continue
            present = self.standing_at(base.id)
            owners = [g for g in present if g.faction == base.owner]
            if owners:
                free = [g for g in owners if not g.fighting]
                if free:
                    self._make_guard(free[0])
                continue  # the owners are still here, so nobody can capture the base

            enemies = [
                g for g in present if not g.fighting and are_hostile(g.faction, base.owner)
            ]
            if enemies:
                winner = enemies[0]
                self._log_event(f"{winner.name} captured the {base.owner} base L{base.id}!")
                base.owner = winner.faction
                self._make_guard(winner)

    def _buy_squads(self) -> None:
        """A base with enough money buys a new squad for its faction."""
        for base in self.bases():
            if base.money < config.SQUAD_PRICE:
                continue
            if len(self.squads_of(base.owner)) >= self.max_squads(base.owner):
                continue
            if any(g.fighting for g in self.standing_at(base.id)):
                continue  # not in the middle of a fight
            base.money -= config.SQUAD_PRICE
            squad = self._create_squad(base.owner, base.id)
            self._log_event(f"{base.owner} bought a new squad: {squad.name}")

    # =========================================================================
    # Artifact hunting
    # =========================================================================

    def _tick_anomaly(self, loc: Location, dt: float) -> None:
        """Let a new artifact appear from time to time, up to the maximum."""
        if loc.kind != "anomaly" or loc.artifacts_left >= config.MAX_ANOMALY_ARTIFACTS:
            return
        loc.spawn_time += dt
        if loc.spawn_time >= config.ARTIFACT_SPAWN_TIME:
            loc.spawn_time = 0.0
            loc.artifacts_left += 1

    def _start_search(self, group: Group) -> None:
        group.searching = True
        group.search_progress = 0.0
        group.task = "hunt"

    def _finish_artifact_search(self, group: Group) -> None:
        """Did anybody die? Did we find anything?"""
        here = self.location_by_id(group.location_id)
        group.searching = False
        group.search_progress = 0.0
        someone_died = False

        if self._rng.random() < config.DEATH_CHANCE:
            someone_died = True
            deaths = 2 if self._rng.random() < config.SECOND_DEATH_CHANCE else 1
            lost_names = []
            for _ in range(min(deaths, group.count)):
                victim = self._rng.choice(group.members)
                group.members.remove(victim)
                lost_names.append(victim.name)
            self._log_event(f"{', '.join(lost_names)} perished at L{here.id}")
            if not group.members:
                self._log_event(f"{group.name} was wiped out by an anomaly!")
                return

        # Another squad may have taken the last artifact while we were searching
        if here.artifacts_left > 0 and self._rng.random() < config.FIND_CHANCE:
            here.artifacts_left -= 1
            options = config.ANOMALY_ARTIFACTS[here.anomaly_type]
            weights = [weight for _, _, weight in options]
            # choices() picks using the weights and returns a list, so [0] takes the one item
            name, price, _ = self._rng.choices(options, weights=weights)[0]
            group.artifacts.append(name)
            self._log_event(f"{group.name} found {name} at L{here.id} (worth {price})")
            if group.hunt_time_left is None:
                group.hunt_time_left = config.HUNT_TIME_LIMIT
            # Waiting Bandits on neighbouring nodes spring their ambush on the finder
            if group.faction != "Bandits" and self.emission_warning is None:
                for bandit in self._helpers_near(here.id, "Bandits"):
                    bandit.route = []
                    bandit.task = "engage"
                    self._start_walking(bandit, here.id)
                    self._log_event(f"{bandit.name} ambushes {group.name} at L{here.id}!")

        # A death ends the hunt: go and sell, or retreat if there is nothing to sell
        if someone_died:
            if group.artifacts:
                group.hunt_time_left = 0.0
            else:
                self._go_to_nearest(group, "retreat", lambda loc: loc.kind != "anomaly")

    # =========================================================================
    # Combat
    # =========================================================================

    def _helpers_near(self, loc_id: int, faction: str) -> list[Group]:
        """Free squads of a faction on the adjacent nodes. Guards never leave their base."""
        return [
            g
            for next_id in self.neighbors(loc_id)
            for g in self.standing_at(next_id)
            if g.faction == faction and not g.fighting and not g.guarding and g.supplies > 0
        ]

    def _faction_to_attack(self, group: Group, loc: Location) -> Optional[str]:
        """Which enemy faction we would fight at this location, or None if there is none."""
        enemies = self._enemies_at(loc.id, group.faction)
        if not enemies:
            return None
        # Guards must be beaten first, then the smallest squad.
        # (False sorts before True, so "not guarding" puts guards at the front.)
        return min(enemies, key=lambda g: (not g.guarding, g.count)).faction

    def _attack_odds(self, group: Group, loc: Location) -> float:
        """Our strength compared to theirs, counting helpers. 1.0 = an equal fight."""
        enemy_faction = self._faction_to_attack(group, loc)
        if enemy_faction is None:
            return math.inf  # nobody is there to stop us
        present = self.standing_at(loc.id)
        if any(g.fighting for g in present):
            return 0.0  # stay out of other people's fights

        # A dict keyed by id makes sure that no squad is counted twice
        friends = {group.id: group}
        for g in present + self._helpers_near(loc.id, group.faction):
            if g.faction == group.faction:
                friends[g.id] = g
        defenders = [g for g in present if g.faction == enemy_faction]
        defenders += self._helpers_near(loc.id, enemy_faction)

        cover = self.defence_bonus(loc, enemy_faction)
        ours = sum(g.strength for g in friends.values()) * (1.0 - cover)
        return ours / sum(g.strength for g in defenders)

    def _handle_enemies_here(self, group: Group) -> bool:
        """
        Enemies never share a node in peace: attack or leave. True if we did either.
        """
        here = self.location_by_id(group.location_id)
        if not self._enemies_at(here.id, group.faction):
            return False

        # We checked the odds just before the last step, so an "engage" squad attacks
        # now. Others only meet enemies by accident and check their odds first.
        busy = any(g.fighting for g in self.standing_at(here.id))
        planned = group.task == "engage" and not group.route
        if not busy and (
            planned or self._attack_odds(group, here) >= config.MIN_ATTACK_ODDS
        ):
            self._start_fight(group, here)
        else:
            self._run_away(group)
        return True

    def _start_fight(self, group: Group, here: Location) -> None:
        """Everybody of the two factions joins in: those present now, neighbors soon."""
        enemy_faction = self._faction_to_attack(group, here)
        here.round_time = 0.0
        for squad in self.standing_at(here.id):
            if squad.faction in (group.faction, enemy_faction):
                self._enter_fight(squad, attacking=squad.faction == group.faction)
        self._log_event(f"{group.name} attacked {enemy_faction} at L{here.id}")

        if self.emission_warning is not None:
            return  # nobody leaves shelter to help
        for faction in (group.faction, enemy_faction):
            for helper in self._helpers_near(here.id, faction):
                helper.route = []
                helper.task = "aid"
                self._start_walking(helper, here.id)
                self._log_event(f"{helper.name} comes to help at L{here.id}")

    def _enter_fight(self, group: Group, attacking: bool) -> None:
        group.fighting = True
        group.attacking = attacking
        group.fight_start_count = group.count
        group.searching = False
        group.resupplying = False
        group.route = []

    def _join_fight(self, group: Group) -> bool:
        """If our faction is fighting where we just arrived, take its side."""
        for g in self.standing_at(group.location_id):
            if g.fighting and g.faction == group.faction:
                self._enter_fight(group, attacking=g.attacking)
                return True
        return False

    def _tick_fight(self, here: Location, dt: float) -> None:
        """Run one round of combat every ROUND_TIME seconds, if there is a fight here."""
        fighters = [g for g in self.standing_at(here.id) if g.fighting]
        if not fighters:
            return
        here.round_time += dt
        if here.round_time < config.ROUND_TIME:
            return
        here.round_time = 0.0

        attackers = [g for g in fighters if g.attacking]
        defenders = [g for g in fighters if not g.attacking]
        cover = self.defence_bonus(here, defenders[0].faction) if defenders else 0.0
        # Count both sides' hits before removing anyone, so both shoot at the same time
        hits_on_defenders = self._count_hits(attackers, config.HIT_CHANCE * (1.0 - cover))
        hits_on_attackers = self._count_hits(defenders, config.HIT_CHANCE)
        self._remove_members(defenders, hits_on_defenders)
        self._remove_members(attackers, hits_on_attackers)

        for side, enemies in ((defenders, attackers), (attackers, defenders)):
            for squad in side:
                if not squad.members:
                    self._log_event(f"{squad.name} was wiped out at L{here.id}!")
                    self._stop_fighting(squad)
                    self._hand_over_goods(squad, enemies)

        for side, enemies in ((defenders, attackers), (attackers, defenders)):
            for squad in side:
                if not any(g.fighting for g in enemies):
                    break  # no enemies left, so there is nothing to flee from
                if squad.fighting and self._wants_to_flee(squad):
                    self._stop_fighting(squad)
                    if side is defenders:
                        # Fleeing defenders lose their goods, attackers keep theirs
                        self._hand_over_goods(squad, enemies)
                    self._run_away(squad)
                    self._log_event(f"{squad.name} fled from L{here.id}")

        # The fight is over when one side has nobody left
        if not (any(g.fighting for g in attackers) and any(g.fighting for g in defenders)):
            for squad in fighters:
                if squad.fighting:
                    self._stop_fighting(squad)
                    self._log_event(f"{squad.name} won at L{here.id}")

    def _count_hits(self, side: list[Group], chance: float) -> int:
        """Every living member shoots once; squads without supplies shoot worse."""
        hits = 0
        for squad in side:
            factor = 1.0 if squad.supplies > 0 else config.NO_SUPPLIES_FACTOR
            hits += sum(self._rng.random() < chance * factor for _ in squad.members)
        return hits

    def _remove_members(self, side: list[Group], hits: int) -> None:
        """Each hit kills a random member of a random squad on this side."""
        for _ in range(hits):
            targets = [(squad, member) for squad in side for member in squad.members]
            if not targets:
                return
            squad, member = self._rng.choice(targets)
            squad.members.remove(member)

    def _wants_to_flee(self, group: Group) -> bool:
        badly_hurt = group.count <= group.fight_start_count * config.FLEE_BELOW
        return badly_hurt and self._rng.random() < config.FLEE_CHANCE

    def _stop_fighting(self, group: Group) -> None:
        group.fighting = False
        group.attacking = False
        group.task = "waiting"
        group.think_time = 0.0

    def _hand_over_goods(self, loser: Group, enemies: list[Group]) -> None:
        """Money and artifacts go to the strongest enemy squad still in the fight."""
        alive = [g for g in enemies if g.members and g.fighting]
        if alive:
            winner = max(alive, key=lambda g: g.strength)
            winner.money += loser.money
            winner.artifacts += loser.artifacts
            if loser.artifacts and winner.hunt_time_left is None:
                winner.hunt_time_left = 0.0  # looted artifacts: go and sell them
        loser.money = 0
        loser.artifacts = []
        loser.hunt_time_left = None

    def _run_away(self, group: Group) -> None:
        """Go back where we came from if that is safe, else to the nearest safe neighbor."""
        here = self.location_by_id(group.location_id)

        def preference(loc_id: int) -> tuple[bool, bool, float]:
            loc = self.location_by_id(loc_id)
            return (
                self._is_dangerous(loc, group.faction),  # safe places first
                loc_id != group.previous_location_id,  # then the previous node
                self._distance(here, loc),  # then the closest
            )

        group.route = []
        group.task = "retreat"
        self._start_walking(group, min(self.neighbors(here.id), key=preference))

    # =========================================================================
    # Emissions
    # =========================================================================

    def _tick_emission(self, dt: float) -> None:
        """Calm -> warning -> strike -> calm again."""
        self.emission_flash = max(0.0, self.emission_flash - dt)
        if self.emission_warning is not None:
            self.emission_warning -= dt
            if self.emission_warning <= 0:
                self._emission_strikes()
            return

        self.calm_time += dt
        if self.calm_time < config.EMISSION_MIN_GAP:
            return
        if self._rng.random() < config.EMISSION_CHANCE * dt:
            self.emission_warning = self._rng.uniform(*config.EMISSION_WARNING)
            self._log_event(f"Emission in {self.emission_warning:.0f} s! Find shelter!")
            for group in self.groups:
                group.searching = False
                group.resupplying = False
                group.route = []
                # Fighting in the open would kill both sides, so they break it off
                if group.fighting and not self._is_shelter(group.location_id):
                    self._stop_fighting(group)

    def _is_shelter(self, loc_id: int) -> bool:
        return self.location_by_id(loc_id).kind in config.SHELTER_KINDS

    def _seek_shelter(self, group: Group, here: Location) -> None:
        """What a standing squad does during an emission warning."""
        if group.guarding:
            return  # a base is a shelter already
        group.task = "shelter"

        if self._is_shelter(here.id):
            if self._join_fight(group):
                return
            # Enemies do not share a shelter: whoever comes second has to attack
            busy = any(g.fighting for g in self.standing_at(here.id))
            if self._enemies_at(here.id, group.faction) and not busy:
                self._start_fight(group, here)
            return

        def preference(loc_id: int) -> tuple[int, int, float]:
            loc = self.location_by_id(loc_id)
            if loc.owner == group.faction:
                relation = 0  # ours first
            elif are_hostile(loc.owner, group.faction):
                relation = 2  # enemy shelters only if there is nothing else
            else:
                relation = 1  # peaceful or unowned
            # index() gives the position in the list: base 0, trader 1, ruins 2
            kind = config.SHELTER_KINDS.index(loc.kind)
            return relation, kind, self._distance(here, loc)

        adjacent = [n for n in self.neighbors(here.id) if self._is_shelter(n)]
        if adjacent:
            self._start_walking(group, min(adjacent, key=preference))
            return

        # Nothing next to us: run to the nearest one, through enemies only if we must
        for attack in (False, True):
            route = self._find_route(
                group, lambda loc: self._is_shelter(loc.id), attack=attack
            )
            if route:
                self._start_walking(group, route[0])
                return

    def _emission_strikes(self) -> None:
        """Kill everybody outside, then reshuffle the camps and anomalies."""
        self.emission_warning = None
        self.calm_time = 0.0
        self.emission_flash = 3.0

        lost = 0
        for group in self.groups:
            if not group.members:
                continue
            walking = group.target_location_id is not None
            # Attackers who are still fighting never got inside
            if walking or group.attacking or not self._is_shelter(group.location_id):
                group.members = []
                lost += 1
            elif group.fighting:
                self._stop_fighting(group)
            group.route = []
            group.think_time = 0.0
        self._log_event(f"The emission killed {lost} squad(s)")

        # Deal the same kinds out again in a random order, like shuffled cards
        changing = [loc for loc in self.locations if loc.kind not in config.SHELTER_KINDS]
        kinds = [loc.kind for loc in changing]
        self._rng.shuffle(kinds)
        for loc, kind in zip(changing, kinds):
            loc.kind = kind
            loc.owner = ""
            loc.spawn_time = 0.0
            loc.anomaly_type = ""
            loc.artifacts_left = 0
            if kind == "anomaly":
                loc.anomaly_type = self._rng.choice(list(config.ANOMALY_ARTIFACTS))
                loc.artifacts_left = config.MAX_ANOMALY_ARTIFACTS

        changed_ids = {loc.id for loc in changing}
        for group in self.groups:
            if group.task != "guard":
                group.task = "waiting"
            if group.post_id in changed_ids:
                group.post_id = None

    # =========================================================================
    # Helpers for drawing
    # =========================================================================

    def group_anchor(self, group: Group) -> tuple[float, float]:
        """
        The center of the squad on the map.

        While walking: position = start + (end - start) * progress
        """
        here = self.location_by_id(group.location_id)
        x, y = here.x, here.y
        if group.target_location_id is not None:
            there = self.location_by_id(group.target_location_id)
            t = min(max(group.travel_progress, 0.0), 1.0)
            x += (there.x - here.x) * t
            y += (there.y - here.y) * t
        # Each squad keeps its own small offset, so squads in one place do not overlap
        angle = group.id * 2.39996
        return x + math.cos(angle) * 20, y + math.sin(angle) * 20

    def member_positions(self, group: Group) -> list[tuple[float, float]]:
        """One dot per member, in a small ring around the squad's center."""
        cx, cy = self.group_anchor(group)
        positions = []
        for k in range(group.count):
            angle = 2 * math.pi * k / group.count
            positions.append((cx + math.cos(angle) * 7, cy + math.sin(angle) * 7))
        return positions
