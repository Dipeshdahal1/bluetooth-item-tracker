"""Has the tag really left? If so, start fresh instead of blending.

Run this file to check it and see an example.

Math topic: statistics (standard deviation, z-score)

The idea: measure how far the sighting is from the guess, then ask whether
the errors could explain a gap that big. Gaps of 1 or 2 standard deviations
are normal. More than 3 almost never happens by luck, so the tag must have left.

The symbols:
    P   how unsure the guess is after the predict step, same as in kalman_step
    R   how unsure the sighting is, same as in kalman_step
    s   the size of a normal gap, in meters (the standard deviation)
    d   how many normal gaps away the sighting is (the z-score)

    P = guess error squared + MOVE**2 * hours
    R = sighting error squared
    s = square root of (P + R)
    d = size of the gap / s
    The tag has left if d is more than LIMIT.
"""

from math import sqrt

from kalman import MOVE, kalman_step

LIMIT = 3

# Made-up sightings: (time in hours, meters east, error in meters).
# The tag sits near 0, then rides 5 km in a car.
SIGHTINGS = [
    (0.0, 10, 30),
    (0.5, -5, 20),
    (1.5, 5000, 30),
    (2.0, 4990, 40),
]


def has_left(guess, guess_error, sighting, sighting_error, hours):
    """Return True if the sighting is too far away to be the same place, or False if not.

    hours is the time since the last sighting.
    """
    # How unsure the guess is now (it grows with time), and how unsure the sighting is.
    P = guess_error**2 + MOVE**2 * hours
    R = sighting_error**2
    # The size of a normal gap, in meters.
    s = sqrt(P + R)
    # How many normal gaps away the sighting is. abs() makes a negative gap positive.
    d = abs(sighting - guess) / s
    return d > LIMIT


def check():
    # Errors of 30 and 40 make a normal gap of 50 m, so 100 m is only 2 normal gaps.
    expect(False, 0, 30, 100, 40, 0)
    # 200 m is 4 normal gaps, so the tag has left. The direction doesn't matter.
    expect(True, 0, 30, 200, 40, 0)
    expect(True, 0, 30, -200, 40, 0)
    # After 4 hours a normal gap is about 71 m, so 200 m is fine but 220 m is not.
    expect(False, 0, 30, 200, 40, 4)
    expect(True, 0, 30, 220, 40, 4)
    print("All checks passed!")


def expect(want, *numbers):
    got = has_left(*numbers)
    if got is not want:
        raise AssertionError(f"has_left{numbers} gave {got}, but expected {want}")


if __name__ == "__main__":
    check()
    last_time, guess, error = SIGHTINGS[0]  # the first sighting is the first guess
    blended, blended_error = guess, error  # the same filter, but it never starts fresh
    for time, sighting, sighting_error in SIGHTINGS[1:]:
        hours = time - last_time
        blended, blended_error = kalman_step(blended, blended_error, sighting, sighting_error, hours)
        if has_left(guess, error, sighting, sighting_error, hours):
            guess, error = sighting, sighting_error
            note = "  <- it left, so start fresh"
        else:
            guess, error = kalman_step(guess, error, sighting, sighting_error, hours)
            note = ""
        last_time = time
        print(f"Hour {time}: seen at {sighting} m, guess {guess:.0f} m (always blending: {blended:.0f} m){note}")
