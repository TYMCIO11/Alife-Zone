# Python 3.8 (Mu): use Optional[...] instead of World | None (that needs 3.10+).
from __future__ import annotations

from typing import Optional

# =============================================================================
# Mu Editor: Tryb (Mode) -> Pygame Zero -> OK
# Open THIS file and press Run (Wykonuj). Keep the other .py files in the same folder.
#
# Pygame Zero automatically looks for special function names:
#   update(dt)  - called every frame; dt = seconds since last frame
#   draw()      - called every frame to paint the window
# It also injects global names you did not import: screen, keys, Rect, etc.
# =============================================================================

import config
from storage import SaveError, load_game, save_game
from world import World

# Window size (Pygame Zero reads WIDTH and HEIGHT at module level)
WIDTH = 1200
HEIGHT = 800
# The map uses the left part of the window, the rest is the side panel
MAP_WIDTH = 880
PANEL_X = MAP_WIDTH + 12  # where the panel's text starts

# Same SEED => same map every time (until you press R)
SEED = 42

world: Optional[World] = None  # created on first use, see _ensure_world
paused = False
speed = 1  # 1, 2 or 5 (how many simulation ticks run per frame)
selected_location_id: Optional[int] = None  # the location you clicked

# Clickable speed buttons in the side panel: (label, speed_value, (x, y, w, h))
SPEED_BUTTONS = [
    ("1x", 1, (PANEL_X + 185, 43, 34, 20)),
    ("2x", 2, (PANEL_X + 224, 43, 34, 20)),
    ("5x", 5, (PANEL_X + 263, 43, 34, 20)),
]

# Short message such as "Game saved", and how many seconds it stays visible
message = ""
message_time_left = 0.0


def _show_message(text: str) -> None:
    """Show a message at the top of the panel for a few seconds."""
    global message, message_time_left
    message = text
    message_time_left = 4.0


def _ensure_world() -> World:
    """Create the World once, on first use."""
    global world
    if world is None:
        world = World(width=MAP_WIDTH, height=HEIGHT, seed=SEED)
    return world


def update(dt: float) -> None:
    """Simulation step. dt is usually ~0.016 (60 frames per second)."""
    global message_time_left
    w = _ensure_world()
    # Count down even while paused, so messages still disappear
    message_time_left = max(0.0, message_time_left - dt)
    if not paused:
        # Run multiple normal-sized ticks so timers and combat stay accurate at 5x
        for _ in range(speed):
            w.tick(dt)


def on_key_down(key) -> None:
    """Pygame Zero calls this when a key is pressed."""
    global paused, speed, world, SEED, selected_location_id

    if key == keys.SPACE:
        paused = not paused

    if key == keys.K_1:
        speed = 1
    if key == keys.K_2:
        speed = 2
    if key == keys.K_5:
        speed = 5

    if key == keys.R:
        # New seed => new random map; % 10000 keeps the number readable
        SEED = (SEED + 1) % 10_000
        world = World(width=MAP_WIDTH, height=HEIGHT, seed=SEED)
        selected_location_id = None

    if key == keys.C:
        selected_location_id = None

    if key == keys.F5:
        # try/except: if saving fails we show why, instead of crashing
        try:
            _show_message(save_game(_ensure_world()))
        except SaveError as error:
            _show_message(str(error))

    if key == keys.F9:
        try:
            # If load_game fails, this line stops early and the old world is kept
            world = load_game()
            SEED = world.seed  # so R continues from the loaded map's seed
            selected_location_id = None
            _show_message("Game loaded")
        except SaveError as error:
            _show_message(str(error))


def on_mouse_down(pos) -> None:
    """Handle speed button clicks, or select the location closest to the click."""
    global selected_location_id, speed
    mx, my = pos
    for _, value, (bx, by, bw, bh) in SPEED_BUTTONS:
        if bx <= mx <= bx + bw and by <= my <= by + bh:
            speed = value
            return

    w = _ensure_world()
    best_id = None
    best_d = 35**2  # we compare squared distances, which avoids square roots
    for loc in w.locations:
        d = (loc.x - mx) ** 2 + (loc.y - my) ** 2
        if d < best_d:
            best_d = d
            best_id = loc.id
    selected_location_id = best_id


def _location_color(loc):
    """Bases use their owner's color, anomalies the color of their type."""
    if loc.kind == "base":
        return config.FACTIONS[loc.owner]
    colors = {
        "camp": "dimgray",
        "ruins": "saddlebrown",
        "trader": "gold",
        "Electro": "deepskyblue",
        "Burner": "orangered",
        "Vortex": "purple",
        "Fruit Punch": "limegreen",
    }
    # "a or b" gives b when a is empty: the anomaly type if there is one, else the kind
    return colors.get(loc.anomaly_type or loc.kind, "gray")


def draw() -> None:
    """Paint everything. Order matters: later things are drawn on top."""
    w = _ensure_world()
    # Red sky while an emission strikes, a hint of red while it is coming
    if w.emission_flash > 0:
        background = (130, 25, 20)
    elif w.emission_warning is not None:
        background = (60, 28, 24)
    else:
        background = (28, 32, 28)
    screen.fill(background)
    _draw_map(w)
    _draw_squads(w)
    if w.emission_warning is not None:
        screen.draw.text(
            f"EMISSION IN {w.emission_warning:.0f} s",
            midtop=(MAP_WIDTH / 2, 8),
            fontsize=36,
            color="orange",
        )
    _draw_panel(w)


def _draw_map(w: World) -> None:
    for a_id, b_id in w.edges:
        a = w.location_by_id(a_id)
        b = w.location_by_id(b_id)
        screen.draw.line((a.x, a.y), (b.x, b.y), (65, 75, 65))

    for loc in w.locations:
        color = _location_color(loc)
        if loc.kind == "base":
            # Bases are squares. Rect(left, top, width, height)
            screen.draw.filled_rect(Rect(int(loc.x) - 13, int(loc.y) - 13, 26, 26), color)
            screen.draw.rect(Rect(int(loc.x) - 14, int(loc.y) - 14, 28, 28), "white")
        else:
            if loc.owner:
                # A bigger circle behind the node looks like a ring in the owner's color
                screen.draw.filled_circle((loc.x, loc.y), 16, config.FACTIONS[loc.owner])
                screen.draw.filled_circle((loc.x, loc.y), 13, (28, 32, 28))
            screen.draw.filled_circle((loc.x, loc.y), 11, color)
        if selected_location_id == loc.id:
            screen.draw.circle((loc.x, loc.y), 34, "white")

        name = f"L{loc.id}"
        if loc.kind == "base":
            name += f" {loc.owner} base"
        elif loc.anomaly_type:
            name += f" {loc.anomaly_type} ({loc.artifacts_left})"  # artifacts left
        screen.draw.text(name, midbottom=(loc.x, loc.y - 32), fontsize=14, color="lightgray")


def _draw_squads(w: World) -> None:
    for group in w.groups:
        color = config.FACTIONS[group.faction]
        for x, y in w.member_positions(group):
            # A dark outline keeps dots visible on top of a base of the same color
            screen.draw.filled_circle((x, y), 4, "black")
            screen.draw.filled_circle((x, y), 3, color)
        cx, cy = w.group_anchor(group)
        if group.fighting:
            screen.draw.circle((cx, cy), 13, "red")
        elif group.searching:
            screen.draw.circle((cx, cy), int(11 + group.search_progress * 8), "magenta")


def _draw_panel(w: World) -> None:
    """The right side: status, factions, selected location, recent events."""
    screen.draw.filled_rect(Rect(MAP_WIDTH, 0, WIDTH - MAP_WIDTH, HEIGHT), (18, 20, 18))

    status = "PAUSED" if paused else f"running ({speed}x)"
    screen.draw.text(f"seed {w.seed}   tick {w.tick_count}   {status}", (PANEL_X, 10), fontsize=18)
    screen.draw.text(
        "SPACE pause | R new map | click location | C clear", (PANEL_X, 32), fontsize=14, color="gray"
    )
    screen.draw.text("F5 save | F9 load", (PANEL_X, 47), fontsize=14, color="gray")
    for label, value, (bx, by, bw, bh) in SPEED_BUTTONS:
        active = speed == value
        fill = (70, 95, 70) if active else (35, 40, 35)
        border = "yellow" if active else "gray"
        screen.draw.filled_rect(Rect(bx, by, bw, bh), fill)
        screen.draw.rect(Rect(bx, by, bw, bh), border)
        screen.draw.text(
            label,
            center=(bx + bw // 2, by + bh // 2),
            fontsize=14,
            color="yellow" if active else "lightgray",
        )
    if message_time_left > 0:
        screen.draw.text(message, (PANEL_X, 64), fontsize=16, color="yellow")

    # --- faction table ---
    columns = [PANEL_X + dx for dx in (0, 78, 122, 176, 216, 256)]
    for x, title in zip(columns, ["faction", "squads", "members", "bases", "nodes", "stored"]):
        screen.draw.text(title, (x, 88), fontsize=14, color="gray")
    for row, (faction, color) in enumerate(config.FACTIONS.items()):
        squads = w.squads_of(faction)
        bases = w.bases(faction)
        values = [
            faction,
            len(squads),
            sum(g.count for g in squads),
            len(bases),
            # Owned places that are not bases
            sum(loc.owner == faction and loc.kind != "base" for loc in w.locations),
            sum(base.money for base in bases),
        ]
        for x, value in zip(columns, values):
            screen.draw.text(str(value), (x, 105 + row * 17), fontsize=15, color=color)

    # --- selected location ---
    if selected_location_id is not None:
        lines = _location_lines(w, selected_location_id)
        max_lines = 24
        if len(lines) > max_lines:
            lines = lines[: max_lines - 1] + [("... more squads here", "gray")]
        for i, (text, color) in enumerate(lines):
            screen.draw.text(text, (PANEL_X, 205 + i * 16), fontsize=14, color=color)

    # --- recent events, newest at the bottom ---
    for i, event in enumerate(w.events):
        screen.draw.text(event, (PANEL_X, 612 + i * 15), fontsize=14, color="lightgray")


def _location_lines(w: World, loc_id: int) -> list:
    """The text for the selected location, as a list of (text, color)."""
    loc = w.location_by_id(loc_id)
    bonus = w.defence_bonus(loc, loc.owner) if loc.owner else 0.0  # only owners get one
    title = f"L{loc.id} {loc.anomaly_type} {loc.kind}".replace("  ", " ")
    # :.0% shows 0.3 as 30%
    lines = [(f"{title}, defence bonus {bonus:.0%}", "white")]
    if loc.kind == "base":
        lines.append((f"owner: {loc.owner}, stored money: {loc.money}", "white"))
    else:
        lines.append((f"controlled by: {loc.owner or 'nobody'}", "white"))
    if loc.kind == "trader" and loc.owner:
        remaining = max(0.0, config.INCOME_INTERVAL - loc.income_time)
        lines.append(
            (f"next payout: {config.TRADER_INCOME} in {remaining:.0f} s", "gold")
        )
    if loc.kind == "anomaly":
        text = f"artifacts here: {loc.artifacts_left} of {config.MAX_ANOMALY_ARTIFACTS}"
        if loc.artifacts_left < config.MAX_ANOMALY_ARTIFACTS:
            text += f", next in {config.ARTIFACT_SPAWN_TIME - loc.spawn_time:.0f} s"
        lines.append((text, "white"))

    squads = w.standing_at(loc_id)
    if not squads:
        lines.append(("no squads here", "gray"))
    for group in squads:
        status = " [fighting]" if group.fighting else f" [{group.task}]"
        color = config.FACTIONS[group.faction]
        # :.0f shows a number without decimals
        lines.append(
            (f"{group.name}{status}: {group.money} money, {group.supplies:.0f} supplies", color)
        )
        lines.append(("   " + ", ".join(m.name for m in group.members), "lightgray"))
        if group.artifacts:
            time_left = group.hunt_time_left or 0
            lines.append((f"   {len(group.artifacts)} artifacts, hunt ends in {time_left:.0f} s", "gray"))
            # 4 artifacts per line, so the text fits in the panel
            for start in range(0, len(group.artifacts), 4):
                lines.append(("   " + ", ".join(group.artifacts[start : start + 4]), "gray"))
    return lines
