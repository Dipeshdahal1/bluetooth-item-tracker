"""Follow the tag in both directions, one sighting at a time.

Uses kalman_step() to blend sightings and has_left() to start over.
Run this file to check it and see an example.

Math topics: probability and statistics (the same ones as kalman.py and has_left.py),
    and coordinates: a place is two numbers, east and north, and each gets its own filter.

For each new sighting:
    1. If it is too far away, east or north, the tag has left. Start fresh there.
    2. If not, run one Kalman step for east and one for north.
"""

from math import isclose

from best_guess import best_guess
from has_left import has_left
from kalman import kalman_step


def follow(sightings):
    """Take sightings of (hours, east, north, error), oldest first.

    Return one (east, north, error, fresh) after each sighting.
    fresh is True when the filter started over at that sighting.
    """
    guesses = []
    for time, seen_east, seen_north, seen_error in sightings:
        fresh = True  # the first sighting is always a fresh start
        if guesses:
            hours = time - last_time
            fresh = (has_left(east, error, seen_east, seen_error, hours)
                     or has_left(north, error, seen_north, seen_error, hours))
        if fresh:
            east, north, error = seen_east, seen_north, seen_error
        else:
            # Both directions share the same errors and time, so both steps give the same new error.
            east, _ = kalman_step(east, error, seen_east, seen_error, hours)
            north, error = kalman_step(north, error, seen_north, seen_error, hours)
        last_time = time
        guesses.append((east, north, error, fresh))
    return guesses


def check():
    # One sighting on its own should come back unchanged.
    assert_close(follow([(0, 5, 7, 10)])[-1], (5, 7, 10, True))
    # If no time passes, the filter must give the same answer as best_guess.
    still = [(40, 10, 20), (100, 70, 60), (55, 5, 30)]
    assert_close(follow([(0, *s) for s in still])[-1], (*best_guess(still), False))
    # Leaving to the north only, or to the west only, is still leaving.
    assert_close(follow([(0, 0, 0, 30), (1, 0, 5000, 40)])[-1], (0, 5000, 40, True))
    assert_close(follow([(0, 0, 0, 30), (1, -5000, 0, 40)])[-1], (-5000, 0, 40, True))
    # It uses the time since the last sighting: 5.12 hours makes both equally unsure, so meet in the middle.
    assert_close(follow([(10, 40, 0, 20), (15.12, 100, 60, 60)])[-1], (70, 30, 1800**0.5, False))
    print("All checks passed!")


def assert_close(got, want):
    if not all(isclose(g, w, abs_tol=1e-6) for g, w in zip(got, want, strict=True)):
        raise AssertionError(f"Got {got}, but expected {want}")


if __name__ == "__main__":
    check()
    # Made-up sightings: (time in hours, meters east, meters north, error in meters).
    # The tag sits at home, then goes to a shop.
    sightings = [
        (0.0, 10, -5, 30),
        (0.5, -5, 10, 20),
        (1.0, 15, 0, 60),
        (2.0, 1200, 900, 30),
        (2.2, 1185, 915, 40),
    ]
    for (time, *_), (east, north, error, fresh) in zip(sightings, follow(sightings)):
        note = "  <- start fresh" if fresh else ""
        print(f"Hour {time}: {east:.0f} m east, {north:.0f} m north, give or take {error:.0f} m{note}")
