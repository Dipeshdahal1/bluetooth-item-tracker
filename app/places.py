"""Turns sightings into stops, using follow(): the Kalman filter, plus has_left() to notice when the tag has gone.

Then usual_places.py says which stops are normal and whether the tag was left somewhere unusual.
"""
from datetime import date

import usual_places
from follow import follow
from to_meters import to_meters

SMALLEST_ERROR_M = 5  # a phone can report 0, which would count infinitely much


def from_meters(east, north, start_lat, start_lon):
    """The way back from to_meters(), for drawing on the map."""
    east_per_degree, _ = to_meters(start_lat, start_lon + 1, start_lat, start_lon)
    _, north_per_degree = to_meters(start_lat + 1, start_lon, start_lat, start_lon)
    return start_lat + north / north_per_degree, start_lon + east / east_per_degree


def stops(sightings):
    """Sightings (oldest first) until the tag leaves become one stop. The newest stop comes first."""
    found, first = [], 0
    while first < len(sightings):
        # Each stop measures from its own first sighting, because to_meters() is only right for a few miles.
        rest, start = sightings[first:], (sightings[first]["lat"], sightings[first]["lon"])
        guesses = follow([(s["time"] / 3600, *to_meters(s["lat"], s["lon"], *start), max(s["accuracy"], SMALLEST_ERROR_M))
                          for s in rest])
        count = next((i for i, (*_, fresh) in enumerate(guesses) if fresh and i), len(rest))
        east, north, error, _ = guesses[count - 1]
        lat, lon = from_meters(east, north, *start)
        # The filter's error assumes every phone is wrong in its own way. Phones in one spot are often wrong together,
        # so the map never promises better than the sharpest single sighting.
        accuracy = max(10, error, min(s["accuracy"] for s in rest[:count]))
        found.append({"lat": lat, "lon": lon, "accuracy": accuracy, "from": rest[0]["time"], "to": rest[count - 1]["time"],
                      "first": first, "count": count})
        first += count
    return found[::-1]


def habits(sightings, stops, now):
    """Marks each stop as usual or not, and says whether the tag seems left behind. Marks nothing while still learning."""
    visits = [(day, s["lat"], s["lon"]) for s in stops
              for day in {date.fromtimestamp(seen["time"]) for seen in sightings[s["first"]:s["first"] + s["count"]]}]
    learned = usual_places.has_learned(visits)
    usual = usual_places.usual_places(visits) if learned else []
    for s in stops:
        s["usual"] = usual_places.is_usual((s["lat"], s["lon"]), usual) if learned else None
    last = stops[0] if stops else None
    alert = bool(last) and usual_places.should_alert((last["lat"], last["lon"]), (now - last["from"]) / 3600, last["count"], visits)
    return {"days": len({day for day, *_ in visits}), "needed": usual_places.LEARN_DAYS, "alert": alert}
