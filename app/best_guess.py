"""Sharper location: combine several sightings into one best guess.

Run this file to check it and see an example.

Math topic: weighted least squares (inverse-variance weighting)
    weight       w = 1 / error**2
    best guess   x = sum(w * position) / sum(w)      (once for east, once for north)
    new error    e = 1 / sqrt(sum(w))
"""

from math import isclose, sqrt

# Made-up sightings: (meters east, meters north, error in meters).
# A small error means a sharp sighting, so it should count more.
SIGHTINGS = [
    (40, 10, 20),
    (100, 70, 60),
    (55, 5, 30),
]


def best_guess(sightings):
    """Return (east, north, error) for the combined best guess."""
    total_w = 0
    total_ew = 0
    total_nw = 0
    for east, north, error in sightings:
        weight = 1 / error**2
        total_w += weight
        total_ew += east*weight
        total_nw += north*weight
    best_east = total_ew / total_w
    best_north = total_nw / total_w
    new_error = 1 / sqrt(total_w)
    return best_east, best_north, new_error


def check():
    # One sighting on its own should come back unchanged.
    assert_close(best_guess([(5, 7, 10)]), (5, 7, 10))
    # Two equally good sightings should meet in the middle.
    assert_close(best_guess([(0, 0, 10), (10, 20, 10)]), (5, 10, 10 / sqrt(2)))
    # The example from the math guide: 40 +/- 20 and 100 +/- 60 gives 46 +/- 19.
    assert_close(best_guess([(40, 0, 20), (100, 0, 60)]), (46, 0, sqrt(360)))
    print("All checks passed!")


def assert_close(got, want):
    if not all(isclose(g, w, abs_tol=1e-6) for g, w in zip(got, want, strict=True)):
        raise AssertionError(f"Got {got}, but expected {want}")


if __name__ == "__main__":
    check()
    east, north, error = best_guess(SIGHTINGS)
    print(f"Best guess: {east:.1f} m east, {north:.1f} m north, give or take {error:.1f} m")
