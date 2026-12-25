"""Kalman filter: keep one running guess while the tag moves.

Run this file to check it and see an example.

This is the simplest version: one direction only (meters east), and no speed.

Math topics: probability and statistics (variance, weighted average).
    Tracking position and speed together would add linear algebra (matrices).

The symbols:
    x   your guess, in meters
    P   how unsure the guess is: its error squared (this is called the variance)
    Q   how much more unsure you get while time passes
    z   the new sighting, in meters
    R   how unsure the sighting is: its error squared
    K   how far to move toward the sighting: 0 = stay put, 1 = go all the way

Step 1, predict: time has passed, so the tag may have moved.
    Q = MOVE**2 * hours
    P = P + Q

Step 2, update: blend in the new sighting.
    K = P / (P + R)
    x = x + K * (z - x)
    P = (1 - K) * P

The error in meters is the square root of P.
"""

from math import isclose, sqrt

# How far the tag may drift in one hour, in meters, when it isn't on a real trip.
MOVE = 25

# Made-up sightings: (time in hours, meters east, error in meters).
# The tag stays near 0 for a while, then somebody carries it about 500 m away.
SIGHTINGS = [
    (0.0, 10, 30),
    (0.5, -5, 20),
    (1.0, 15, 60),
    (9.0, 500, 30),
    (9.5, 480, 40),
]


def kalman_step(guess, guess_error, sighting, sighting_error, hours):
    """Return (new guess, new error) after one new sighting.

    hours is the time since the last sighting.
    """
    P = guess_error**2
    R = sighting_error**2
    Q = MOVE**2 * hours
    P += Q
    K = P / (P + R)
    guess = guess + K * (sighting - guess)
    P = (1 - K) * P
    return guess, sqrt(P)


def check():
    # No time has passed, so this must match best_guess: 40 +/- 20 and 100 +/- 60 gives 46 +/- 19.
    assert_close(kalman_step(40, 20, 100, 60, 0), (46, sqrt(360)))
    # Same numbers 5.12 hours later: the old guess is now just as unsure as the sighting, so meet in the middle.
    assert_close(kalman_step(40, 20, 100, 60, 5.12), (70, sqrt(1800)))
    # A sighting in the same place keeps the guess there, but makes it more certain.
    assert_close(kalman_step(10, 30, 10, 30, 0), (10, 30 / sqrt(2)))
    print("All checks passed!")


def assert_close(got, want):
    if not all(isclose(g, w, abs_tol=1e-6) for g, w in zip(got, want, strict=True)):
        raise AssertionError(f"Got {got}, but expected {want}")


if __name__ == "__main__":
    check()
    last_time, guess, error = SIGHTINGS[0]  # the first sighting is the first guess
    print(f"Hour {last_time}: guess {guess:.0f} m, give or take {error:.0f} m")
    for time, sighting, sighting_error in SIGHTINGS[1:]:
        guess, error = kalman_step(guess, error, sighting, sighting_error, time - last_time)
        last_time = time
        print(f"Hour {time}: seen at {sighting} m, guess {guess:.0f} m, give or take {error:.0f} m")
