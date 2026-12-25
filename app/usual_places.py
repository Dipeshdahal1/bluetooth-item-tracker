"""Which places are normal for the tag, and is it somewhere unusual now?

Run this file to check it and see an example.

Math topics: clustering (data science), and the distance formula (geometry)

The idea is called DBSCAN. A normal version counts how many points are close
together. This one counts how many different DAYS the tag was near a spot,
because a hundred sightings in one afternoon don't make a place usual.

    1. A visit is one day at one place: (day, latitude, longitude).
    2. Two visits are neighbors if they are within NEAR meters of each other.
    3. A visit is a core visit if its neighbors, and itself, cover DAYS or more days.
    4. Core visits that are neighbors belong to the same usual place.
    5. Anywhere within NEAR meters of a core visit is usual. Anywhere else isn't.
"""

from math import hypot

from to_meters import to_meters

NEAR = 150  # meters. About the error of a rough sighting.
DAYS = 3  # how many different days make a place usual
LEARN_DAYS = 5  # how many different days of sightings are needed before trusting this
HOURS = 2  # how long the tag must have been somewhere unusual before it matters


def is_near(a, b):
    """True if two (latitude, longitude) spots are within NEAR meters."""
    east, north = to_meters(*a, *b)
    return hypot(east, north) <= NEAR  # hypot is Pythagoras: square root of (east**2 + north**2)


def usual_places(visits):
    """Return a list of usual places. Each one is the list of its core spots."""
    cores = []
    for _, *spot in visits:
        days = {day for day, *other in visits if is_near(spot, other)}
        if len(days) >= DAYS:
            cores.append(tuple(spot))
    places = []
    while cores:
        # Start a place with one core spot, then keep adding core spots that touch it.
        place = [cores.pop()]
        for spot in place:  # the list grows while we go through it, so new spots get their turn
            place += [c for c in cores if is_near(spot, c)]
            cores = [c for c in cores if not is_near(spot, c)]
        places.append(place)
    return places


def is_usual(spot, places):
    """True if the spot is near any usual place."""
    return any(is_near(spot, core) for place in places for core in place)


def has_learned(visits):
    """True once there are enough different days to say what is usual."""
    return len({day for day, *_ in visits}) >= LEARN_DAYS


def should_alert(spot, hours_there, sightings_there, visits):
    """True if the tag seems to have been left somewhere unusual.

    One sighting could be a phone passing in traffic, so it takes 2 or more.
    This knows where the tag is, but not whether you are with it.
    """
    return (has_learned(visits) and sightings_there >= 2 and hours_there >= HOURS
            and not is_usual(spot, usual_places(visits)))


HOME, WORK, CAFE = (50.0, 10.0), (50.02, 10.0), (50.0, 10.03)  # made-up places, 2 km apart


def check():
    # 0.001 degrees north is 111 m, which is near. 0.002 is 222 m, which isn't.
    expect(is_near((50, 10), (50.001, 10)), True)
    expect(is_near((50, 10), (50.002, 10)), False)
    # Home on 5 days and work on 3 are usual. A cafe on 2 days isn't.
    visits = [(d, *HOME) for d in range(5)] + [(d, *WORK) for d in range(3)] + [(d, *CAFE) for d in range(2)]
    places = usual_places(visits)
    expect(sorted(len(p) for p in places), [3, 5])
    expect([is_usual(s, places) for s in (HOME, WORK, CAFE)], [True, True, False])
    # Many visits on one day still count as one day.
    expect(usual_places([(1, *HOME)] * 50), [])
    # Spots that touch in a chain are one place, even when its ends are far apart.
    chain = [(d, 50 + i * 0.001, 10) for i in range(4) for d in range(3)]
    expect(len(usual_places(chain)), 1)
    # The alert: only when unusual, there long enough, seen twice, and done learning.
    expect(should_alert(CAFE, 3, 4, visits), True)
    expect(should_alert(HOME, 30, 9, visits), False)
    expect(should_alert(CAFE, 1.9, 4, visits), False)
    expect(should_alert(CAFE, 3, 1, visits), False)
    expect(should_alert(CAFE, 3, 4, [v for v in visits if v[0] < 4]), False)
    print("All checks passed!")


def expect(got, want):
    if got != want:
        raise AssertionError(f"Got {got}, but expected {want}")


if __name__ == "__main__":
    check()
    week = [(d, *HOME) for d in range(6)] + [(d, *WORK) for d in range(4)] + [(5, *CAFE)]
    print(f"{len(usual_places(week))} usual places found in a made-up week.")
    print("Left at the cafe for 3 hours, alert?", should_alert(CAFE, 3, 4, week))
    print("At work for 3 hours, alert?", should_alert(WORK, 3, 4, week))
