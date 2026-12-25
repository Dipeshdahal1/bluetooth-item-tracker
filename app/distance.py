"""How far away is the tag, going by how strong its Bluetooth signal is?

Run this file to check it and see an example.

Math topics: logarithms (precalculus) and linear regression (statistics)

Signal strength is measured in dBm. It is negative, and closer to 0 is stronger.
Every time the distance multiplies by 10, the signal drops by about the same
number of dBm. So strength against log10(distance) is roughly a straight line:

    strength = a + b * log10(distance)

    a   the strength at 1 meter, because log10(1) = 0
    b   the slope: how many dBm it changes when the distance multiplies by 10.
        It must be negative, because farther means weaker.

fit() finds a and b from readings at distances you measured. distance() then
runs the line backwards: from a strength to a distance.

Walls, bodies and how the tag is turned change the signal too, so the answer
is a range and not one number.
"""

from math import log10, sqrt

# The signal wanders by at least this many dBm indoors, even if a few readings
# happen to sit neatly on the line. An assumed value, not a measured one.
SMALLEST_SPREAD = 5


def fit(readings):
    """Return (a, b, spread) for the line that fits the readings best.

    readings is a list of (distance in meters, strength in dBm).
    """
    if len({distance for distance, _ in readings}) < 3:
        raise ValueError("Measure at 3 or more different distances.")
    # 1. Take the logarithm of each distance. That is what makes the line straight.
    xs = [log10(distance) for distance, _ in readings]
    ys = [strength for _, strength in readings]
    n = len(readings)
    # 2. Linear regression: the line goes through the middle of the readings.
    x_mean, y_mean = sum(xs) / n, sum(ys) / n
    b = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / sum((x - x_mean) ** 2 for x in xs)
    a = y_mean - b * x_mean
    if b > -5:
        raise ValueError("The signal didn't get weaker with distance, so these readings can't be used.")
    # 3. How far the readings sit from the line, as a standard deviation.
    #    Divide by n - 2, because a and b were worked out from the same readings.
    misses = [y - (a + b * x) for x, y in zip(xs, ys)]
    spread = sqrt(sum(m**2 for m in misses) / (n - 2))
    return a, b, max(spread, SMALLEST_SPREAD)


def distance(strength, a, b, spread):
    """Return (low, middle, high) in meters for one strength.

    low and high are one standard deviation away. If the errors follow a normal
    curve, the tag is between them about 2 times out of 3.
    """
    def undo(s):
        # The line solved for distance: log10(distance) = (s - a) / b
        return 10 ** ((s - a) / b)

    return undo(strength + spread), undo(strength), undo(strength - spread)


def check():
    # Readings made from a = -60 and b = -20 should give those numbers back.
    a, b, spread = fit([(1, -60), (10, -80), (100, -100)])
    assert_close((a, b, spread), (-60, -20, SMALLEST_SPREAD))
    # -80 is 20 weaker than at 1 meter, so the distance is 10 times bigger.
    low, middle, high = distance(-80, -60, -20, 10)
    assert_close((low, middle, high), (10 / sqrt(10), 10, 10 * sqrt(10)))
    # Readings off the line. By hand: x = 0, 1, 2, so b = (-100 + 60) / 2 = -20,
    # a = -82 + 20 = -62. The misses are 2, -4, 2, so spread = square root of 24.
    assert_close(fit([(1, -60), (10, -86), (100, -100)]), (-62, -20, max(sqrt(24), SMALLEST_SPREAD)))
    # Bigger misses (4, -8, 4) go past the smallest spread.
    assert_close(fit([(1, -58), (10, -90), (100, -98)]), (-62, -20, sqrt(96)))
    # Too few distances, or a signal that doesn't fade, must be refused.
    for bad in ([(1, -60), (1, -61), (10, -80)], [(1, -80), (10, -70), (100, -60)]):
        try:
            fit(bad)
        except ValueError:
            continue
        raise AssertionError(f"fit({bad}) should have been refused")
    print("All checks passed!")


def assert_close(got, want):
    if any(abs(g - w) > 1e-6 for g, w in zip(got, want, strict=True)):
        raise AssertionError(f"Got {got}, but expected {want}")


if __name__ == "__main__":
    check()
    # Made-up readings: (meters, dBm).
    line = fit([(1, -58), (2, -66), (4, -69), (8, -78)])
    print(f"Strength at 1 meter: {line[0]:.0f} dBm. Drop for 10 times farther: {-line[1]:.0f} dBm.")
    for strength in (-60, -70, -80):
        low, middle, high = distance(strength, *line)
        print(f"{strength} dBm: about {middle:.1f} m, probably {low:.1f} to {high:.1f} m")
