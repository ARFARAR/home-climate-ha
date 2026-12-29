"""The rail rule: the towel rail heated in runs while the sensor lying on it shows a wet towel."""
import math

from .model import RailReport, SetRail

RULE = "rail"  # the name its commands carry
# Magnus formula, saturation vapour pressure over water: hPa at 0 °C, the factor and the temperature in °C.
MAGNUS_PRESSURE = 6.112
MAGNUS_FACTOR = 17.62
MAGNUS_TEMPERATURE = 243.12


def rail(snapshot):
    """The commands and the report of the towel rail."""
    device, settings = snapshot.rail, snapshot.settings.rail
    if device is None:
        return [], None
    if device.on is None:
        return [], RailReport(None, None, "plug unreachable")
    if settings is None:  # a rail that is on must not heat without its limits
        return [SetRail(RULE, False)] if device.on else [], RailReport(None, None, "setting missing")
    wet = _wet(device, settings)
    wanted = _stays_on(device, settings) if device.on else wet and _may_start(device, settings)
    commands = [] if wanted == device.on else [SetRail(RULE, wanted)]
    return commands, RailReport(wet, wanted, None)


def _stays_on(device, settings):
    """Whether a rail that is on may go on heating."""
    ran_long = device.changed_ago is not None and device.changed_ago >= settings.tuning.max_on
    return (_trusted(device, settings.tuning) and not ran_long
            and device.temperature.value < min(settings.high, settings.tuning.safety))


def _may_start(device, settings):
    """Whether a rail that is off is cool and rested."""
    rested = device.changed_ago is not None and device.changed_ago >= settings.tuning.rest
    return _trusted(device, settings.tuning) and rested and device.temperature.value <= settings.low


def _trusted(device, tuning):
    """Whether the temperature is known and the sensor still reports: either of its readings shows that."""
    ages = [reading.age for reading in (device.temperature, device.humidity) if reading is not None]
    return device.temperature is not None and min(ages) < tuning.stale


def _wet(device, settings):
    """Whether the towel is wet. A reading below the hall's is never wet, whatever its conversion says."""
    if device.humidity is None:
        return False
    humidity, hall = device.humidity.value, device.hall_humidity
    if hall is None:
        return humidity > settings.fallback
    if humidity > hall + settings.margin:
        return True
    if humidity < hall or device.temperature is None or device.hall_temperature is None:
        return False
    # A warm sensor shows less for the same moisture: what it would show at the hall's temperature.
    converted = humidity * _saturation(device.temperature.value) / _saturation(device.hall_temperature)
    return converted > hall + settings.margin_warm


def _saturation(temperature):
    """The saturation vapour pressure at this temperature, hPa."""
    return MAGNUS_PRESSURE * math.exp(MAGNUS_FACTOR * temperature / (MAGNUS_TEMPERATURE + temperature))
