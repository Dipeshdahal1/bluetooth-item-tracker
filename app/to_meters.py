"""Latitude and longitude to meters, so real sightings can go into best_guess().

Run this file to check it.

Math topic: trigonometry (cosine), on a small flat patch of a round Earth
    north = (lat - start_lat) * 111,000
    east  = (lon - start_lon) * 111,000 * cos(start_lat)
"""

from math import cos, isclose, radians

from best_guess import best_guess

# One degree of latitude is about 111,000 meters everywhere on Earth.
METERS_PER_DEGREE = 111_000


def to_meters(lat, lon, start_lat, start_lon):
    """Return (east, north): how many meters a place is from the starting point.

    West and south come out negative. Only use it for places a few miles apart.
    """
    # 1. How many degrees did we move from the starting point?
    degrees_north = lat - start_lat
    degrees_east = lon - start_lon

    # 2. Longitude lines squeeze together toward the poles, so a degree east
    #    is worth less there. cos() says how much: 1 at the equator, 0 at a pole.
    #    Python's cos() wants radians, not degrees, so convert first.
    shrink = cos(radians(start_lat))

    # 3. Turn degrees into meters.
    north = degrees_north * METERS_PER_DEGREE
    east = degrees_east * METERS_PER_DEGREE * shrink
    return east, north


def check():
    # The starting point is 0 meters from itself.
    assert_close(to_meters(50, 10, 50, 10), (0, 0))
    # A thousandth of a degree north is 111 meters.
    assert_close(to_meters(50.001, 10, 50, 10), (0, 111))
    # On the equator, a thousandth of a degree east is also 111 meters.
    assert_close(to_meters(0, 10.001, 0, 10), (111, 0))
    # At latitude 60 the cosine is one half, so it is only 55.5 meters.
    assert_close(to_meters(60, 10.001, 60, 10), (55.5, 0))
    # West and south are negative.
    assert_close(to_meters(59.999, 9.999, 60, 10), (-55.5, -111))
    print("All checks passed!")


def assert_close(got, want):
    if not all(isclose(g, w, abs_tol=1e-6) for g, w in zip(got, want, strict=True)):
        raise AssertionError(f"Got {got}, but expected {want}")


if __name__ == "__main__":
    check()

    # Made-up sightings: (latitude, longitude, error in meters).
    places = [
        (50.0000, 10.0000, 20),
        (50.0005, 10.0008, 60),
        (50.0001, 10.0002, 30),
    ]

    # Use the first sighting as the starting point.
    start_lat, start_lon, _ = places[0]

    sightings = []
    for lat, lon, error in places:
        east, north = to_meters(lat, lon, start_lat, start_lon)
        sightings.append((east, north, error))

    east, north, error = best_guess(sightings)
    print(f"Best guess: {east:.1f} m east, {north:.1f} m north of the first sighting, give or take {error:.1f} m")
