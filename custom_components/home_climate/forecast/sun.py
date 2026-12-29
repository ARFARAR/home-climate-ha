"""Where the sun stands and how much of it falls on a facade."""
import dataclasses
import datetime
import math

# The Astronomical Almanac's low-precision formulas of the sun (0.01° between 1950 and 2050), degrees and degrees
# per day since the epoch J2000.
J2000 = datetime.datetime(2000, 1, 1, 12, tzinfo=datetime.timezone.utc)
MEAN_LONGITUDE, MEAN_LONGITUDE_RATE = 280.460, 0.9856474
MEAN_ANOMALY, MEAN_ANOMALY_RATE = 357.528, 0.9856003
CENTRE, CENTRE_TWICE = 1.915, 0.020  # the ellipse of the orbit: factors of the sines of the anomaly and its double
OBLIQUITY, OBLIQUITY_RATE = 23.439, -0.0000004  # the tilt of the Earth's axis
SIDEREAL, SIDEREAL_RATE = 280.46062, 360.98564737  # the rotation of the Earth against the stars, at Greenwich
FULL_CIRCLE = 360.0

# Haurwitz 1945: global radiation on the ground under a clear sky, W/m² and the dimming by the air's thickness.
CLEAR_SKY, CLEAR_SKY_DIMMING = 1098.0, 0.057
# Kasten and Czeplak 1980, for a cloud cover as a share of the whole sky (N/8 with N in oktas, percent / 12.5).
CLOUD_CUT, CLOUD_CUT_POWER = 0.75, 3.4  # what an overcast sky takes of the global radiation
DIFFUSE_CLEAR, DIFFUSE_CLOUD, DIFFUSE_POWER = 0.3, 0.7, 2  # the diffuse share: of a clear sky, added by cloud
PERCENT_AN_OKTA, OKTAS = 12.5, 8
ALBEDO = 0.2  # the share of the radiation the ground reflects; the usual value for a town and for grass
HALF = 0.5  # a wall sees half of the sky and half of the ground


@dataclasses.dataclass(frozen=True)
class Place:
    """A place on the Earth, degrees north and east."""

    latitude: float
    longitude: float


@dataclasses.dataclass(frozen=True)
class Facade:
    """A facade of a room."""

    azimuth: float  # degrees of the compass its normal points to: 0 north, 90 east
    share: float  # the part of the room's glazing on it


def utc(when: datetime.datetime) -> datetime.datetime:
    """The moment in UTC, where a difference of two times is the time that passed; a naive time is refused."""
    if when.utcoffset() is None:
        raise ValueError(f"{when} has no time zone")
    return when.astimezone(datetime.timezone.utc)


def position(when: datetime.datetime, place: Place) -> tuple[float, float]:
    """The sun's elevation and compass azimuth in degrees, without the refraction of the air."""
    days = (utc(when) - J2000) / datetime.timedelta(days=1)
    anomaly = math.radians(MEAN_ANOMALY + MEAN_ANOMALY_RATE * days)
    ecliptic = math.radians(MEAN_LONGITUDE + MEAN_LONGITUDE_RATE * days
                            + CENTRE * math.sin(anomaly) + CENTRE_TWICE * math.sin(2 * anomaly))
    tilt = math.radians(OBLIQUITY + OBLIQUITY_RATE * days)
    ascension = math.atan2(math.cos(tilt) * math.sin(ecliptic), math.cos(ecliptic))
    declination = math.asin(math.sin(tilt) * math.sin(ecliptic))
    hour_angle = math.radians(SIDEREAL + SIDEREAL_RATE * days + place.longitude) - ascension  # 0 at noon, then west
    latitude = math.radians(place.latitude)
    up = (math.sin(latitude) * math.sin(declination)
          + math.cos(latitude) * math.cos(declination) * math.cos(hour_angle))
    north = (math.cos(latitude) * math.sin(declination)
             - math.sin(latitude) * math.cos(declination) * math.cos(hour_angle))
    east = -math.cos(declination) * math.sin(hour_angle)
    return math.degrees(math.atan2(up, math.hypot(north, east))), math.degrees(math.atan2(east, north)) % FULL_CIRCLE


def facade_irradiance(elevation: float, azimuth: float, cloud: float | None, facade_azimuth: float) -> float | None:
    """W/m² on a vertical facade under this cloud cover (%); None when the cover is unknown and the sun is up."""
    if elevation <= 0:
        return 0.0
    if cloud is None:
        return None
    height = math.sin(math.radians(elevation))  # the cosine of the zenith angle
    clouded = cloud / PERCENT_AN_OKTA / OKTAS
    # The exponential falls faster than the height, so the beam below stays bounded down to the horizon.
    clear = CLEAR_SKY * height * math.exp(-CLEAR_SKY_DIMMING / height)
    total = clear * (1 - CLOUD_CUT * clouded ** CLOUD_CUT_POWER)
    diffuse = total * (DIFFUSE_CLEAR + DIFFUSE_CLOUD * clouded ** DIFFUSE_POWER)
    beam = (total - diffuse) / height  # on a surface that faces the sun
    facing = math.cos(math.radians(elevation)) * math.cos(math.radians(azimuth - facade_azimuth))
    return beam * max(0.0, facing) + HALF * diffuse + HALF * ALBEDO * total
