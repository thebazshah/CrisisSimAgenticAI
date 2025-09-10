\
import random

def spread_fires(model):
    """
    Spread fires to adjacent flammable cells, but not more than 3 cells.
    """
    new_fires = set()
    for y in range(model.height):
        for x in range(model.width):
            if model.cell_types[y][x] == "fire":
                for dx, dy in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < model.width and 0 <= ny < model.height:
                        # Fires can spread to roads, buildings, and rubble
                        if model.cell_types[ny][nx] in ("road", "building", "rubble", "empty"):
                            if random.random() < model.p_fire_spread:
                                new_fires.add((nx, ny))
    
    if len(new_fires) > 3:
        new_fires = random.sample(list(new_fires), 3)

    for (x, y) in new_fires:
        model.cell_types[y][x] = "fire"

def trigger_aftershocks(model):
    """
    Randomly trigger aftershocks that can create new rubble or fires.
    """
    if random.random() < model.p_aftershock:
        x = random.randrange(model.width)
        y = random.randrange(model.height)
        # Aftershocks can turn roads or buildings into rubble
        if model.cell_types[y][x] in ("road", "building"):
            model.cell_types[y][x] = "rubble"
        # There's also a chance an aftershock starts a new fire
        elif random.random() < 0.1:
             model.cell_types[y][x] = "fire"
