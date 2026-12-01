"""What Genvex's Optima controllers share: how their points are built, and the points several have.

Sources:
    The gateway's addresses, scales and ranges were found in material published online.
    Genvex's Modbus register workbook, posted at
    https://community.openenergymonitor.org/t/reverse-engineer-heatpump-genvex-combi-185/15992/46,
    has a sheet for the Optima 250, 251, 260, 301 and 311-312. For an Optima behind slave device
    79250, the gateway's datapoint and setpoint numbers are taken to be the sheet's register
    numbers. Genvex's Modbus document for the OPT250 controller gives the Optima 250's registers
    and alarm bits alike. The user manuals in this repository's docs/models/genvex-optima name
    the sensors and the settings' ranges.
"""
from __future__ import annotations

from collections.abc import Mapping
from enum import IntEnum
from typing import Any

from modbus_event_connect import DataType, Key, Limits, Point, Refresh, Unit

from ._keys import PointKey
from ._points import alarm_bit, choice, command, reading, setpoint_reading, setting, switch, temperature
from ._shared import FAN_LEVEL_REREAD_AFTER
from ._states import AuxRelayFunction, ControlSensor


def optima_temperature(key: Key[float], address: int) -> Point[float]:
    """A datapoint holding a temperature in tenths of a °C above -30 °C."""
    return temperature(key, address, scale=0.1, offset=-30)


def optima_percent(key: Key[float], address: int, *, scale: float = 1) -> Point[float]:
    """A datapoint holding a percentage."""
    return reading(key, address, data_type=DataType.INT16, scale=scale, unit=Unit.PERCENT)


def optima_rpm(key: Key[int], address: int) -> Point[int]:
    """A datapoint holding a speed in revolutions per minute."""
    return reading(key, address, data_type=DataType.INT16, unit=Unit.RPM)


def optima_target(address: int, *, write_address: int | None = None) -> Point[float]:
    """The setpoint holding the target temperature, in tenths of a °C above 10 °C."""
    return setting(PointKey.TEMP_TARGET, address, Limits(10, 30, step=0.5), write_address=write_address,
                   data_type=DataType.INT16, scale=0.1, offset=10, unit=Unit.CELSIUS)


def optima_fan_presets(address: int) -> tuple[Point[float], ...]:
    """The fans' speeds at levels 1 to 3, supply fan first, in the six setpoints from `address`."""
    keys = (PointKey.FAN_LEVEL1_SUPPLY_PRESET, PointKey.FAN_LEVEL2_SUPPLY_PRESET, PointKey.FAN_LEVEL3_SUPPLY_PRESET,
            PointKey.FAN_LEVEL1_EXTRACT_PRESET, PointKey.FAN_LEVEL2_EXTRACT_PRESET, PointKey.FAN_LEVEL3_EXTRACT_PRESET)
    return tuple(setting(key, address + n, Limits(0, 100, step=1), unit=Unit.PERCENT) for n, key in enumerate(keys))


def optima_write_address(address: int) -> int:
    """Where an Optima 270 or 314 takes the write to the setpoint it reports at `address`."""
    return 2 * address + 10


def optima_270_setting[T](key: Key[T], address: int, limits: Limits | None, *,
                          data_type: DataType = DataType.UINT16, scale: float = 1, offset: float = 0,
                          unit: Unit | None = None, on_write: Refresh | None = None) -> Point[T]:
    """A setpoint of an Optima 270 or 314, written at `optima_write_address`."""
    return setting(key, address, limits, write_address=optima_write_address(address), data_type=data_type,
                   scale=scale, offset=offset, unit=unit, on_write=on_write)


def optima_270_fan_level() -> Point[int]:
    """The fan level of an Optima 270 or 314."""
    return optima_270_setting(PointKey.FAN_LEVEL, 7, Limits(0, 4, step=1), on_write=Refresh(
        [PointKey.FAN_DUTYCYCLE_SUPPLY, PointKey.FAN_DUTYCYCLE_EXTRACT, PointKey.FAN_RPM_SUPPLY,
         PointKey.FAN_RPM_EXTRACT], after=FAN_LEVEL_REREAD_AFTER))


def optima_270_switch(key: Key[bool], address: int) -> Point[bool]:
    """A switch of an Optima 270 or 314, written at `optima_write_address`."""
    return switch(key, address, write_address=optima_write_address(address))

def optima_fan_preset_readings() -> tuple[Point[float], ...]:
    """The fans' speeds at levels 4 and 1 to 3 of an Optima 270 or 314, in setpoints 8 to 15, which
    are only read: level 4's supply and extract first, then levels 1 to 3 supply, then extract."""
    keys = (PointKey.FAN_LEVEL4_SUPPLY_PRESET, PointKey.FAN_LEVEL4_EXTRACT_PRESET,
            PointKey.FAN_LEVEL1_SUPPLY_PRESET, PointKey.FAN_LEVEL2_SUPPLY_PRESET, PointKey.FAN_LEVEL3_SUPPLY_PRESET,
            PointKey.FAN_LEVEL1_EXTRACT_PRESET, PointKey.FAN_LEVEL2_EXTRACT_PRESET,
            PointKey.FAN_LEVEL3_EXTRACT_PRESET)
    return tuple(setpoint_reading(key, 8 + n, unit=Unit.PERCENT) for n, key in enumerate(keys))


def optima_tenths(key: Key[float], address: int, low: float, high: float, *, offset: float = 0) -> Point[float]:
    """A setpoint holding a temperature in tenths of a °C above `offset`, set from `low` to `high`."""
    return setting(key, address, Limits(low, high, step=0.1), scale=0.1, offset=offset, unit=Unit.CELSIUS)


def optima_whole[T](key: Key[T], address: int, low: int, high: int, unit: Unit | None) -> Point[T]:
    """A setpoint holding a whole number, set from `low` to `high`."""
    return setting(key, address, Limits(low, high, step=1), unit=unit)


def optima_control_sensor(address: int, codes: Mapping[int, IntEnum]) -> Point[ControlSensor]:
    """The setpoint naming the sensor the temperature is controlled by, numbered as `codes` says."""
    return choice(PointKey.CONTROL_SENSOR, address, codes=codes)


CONTROL_SENSORS: Mapping[int, IntEnum] = {
    0: ControlSensor.USER_PANEL, 1: ControlSensor.INLET, 2: ControlSensor.EXHAUST}
"""The regulation methods of the Optima 250, 251 and 301: the room by T2, the panel's sensor; the
supply air by T1; the extract air by T7, which a Nilan controller's "exhaust channel" is."""

AUX_RELAY_FUNCTIONS: Mapping[int, IntEnum] = {
    0: AuxRelayFunction.OFF, 1: AuxRelayFunction.RUNNING, 2: AuxRelayFunction.HEAT_DEMAND,
    3: AuxRelayFunction.FILTER_ALARM, 4: AuxRelayFunction.COOLING_DEMAND,
    5: AuxRelayFunction.EARTH_HEAT_EXCHANGER}
"""The functions of relay R9, the user manuals' "help function", by its setting."""


def optima_aux_relay(address: int) -> Point[AuxRelayFunction]:
    """The setpoint choosing what relay R9 is switched on for."""
    return choice(PointKey.AUX_RELAY_R9_FUNCTION, address, codes=AUX_RELAY_FUNCTIONS)


def optima_humidity_curve(address: int) -> tuple[Point[Any], ...]:
    """The humidity control's four settings in the setpoints from `address`: the outdoor
    temperature and the humidity at the end of its curve, how far it may move the fans and how
    often."""
    return (
        optima_whole(PointKey.TEMP_HUMIDITY_TARGET_MAX, address, 5, 25, Unit.CELSIUS),
        optima_whole(PointKey.HUMIDITY_TARGET_MAX, address + 1, 35, 85, Unit.PERCENT),
        optima_whole(PointKey.HUMIDITY_FAN_RANGE, address + 2, 5, 30, Unit.PERCENT),
        optima_whole(PointKey.HUMIDITY_REGULATION_TIME, address + 3, 1, 60, Unit.MINUTES),
    )


def optima_frost(address: int) -> tuple[Point[Any], ...]:
    """The frost reduction, and the water heater's frost protection and its temperature, in the
    setpoints from `address`."""
    return (
        optima_tenths(PointKey.TEMP_FROST_REDUCTION, address, 0, 10),
        *optima_frost_protection(address + 1),
    )


def optima_frost_protection(address: int) -> tuple[Point[Any], ...]:
    """The water heater's frost protection and its temperature, in the setpoints from `address`."""
    return (
        switch(PointKey.FROST_PROTECTION_ENABLE, address),
        optima_tenths(PointKey.TEMP_FROST_PROTECTION_THRESHOLD, address + 1, 0, 10),
    )


def optima_regulation_times(address: int) -> tuple[Point[Any], ...]:
    """How long the water valve, then an electric heater, take to regulate, in the setpoints from
    `address`."""
    return (
        optima_whole(PointKey.WATER_VALVE_REGULATION_TIME, address, 1, 250, Unit.SECONDS),
        optima_whole(PointKey.ELECTRIC_HEATER_REGULATION_TIME, address + 1, 1, 30, Unit.MINUTES),
    )


def optima_stop_from_panel(address: int) -> Point[bool]:
    """The user manuals' "system stop": on, the unit can be stopped by holding the fan level key;
    off, it cannot, which is `panel_lock_on_off`."""
    return switch(PointKey.PANEL_LOCK_ON_OFF, address, inverted=True)


def optima_heat_pump_settings() -> tuple[Point[Any], ...]:
    """The settings the Optima 301 and 312 share in setpoints 25 to 31: defrosting, the compressor,
    constant heating and the reduced supply air."""
    return (
        optima_tenths(PointKey.TEMP_DEFROST_STOP, 25, 0, 15),
        optima_tenths(PointKey.TEMP_COMPRESSOR_HYSTERESIS, 26, 0.1, 1),
        switch(PointKey.CONSTANT_HEATING_ENABLE, 27),
        optima_tenths(PointKey.TEMP_CONSTANT_HEATING, 28, 0, 10),
        switch(PointKey.SUPPLY_REDUCTION_ENABLE, 29),
        optima_tenths(PointKey.TEMP_SUPPLY_REDUCTION, 30, -15, 0, offset=-15),
        optima_whole(PointKey.SUPPLY_REDUCTION_SPEED, 31, 0, 100, Unit.PERCENT),
    )

# Datapoint 101's bit 1 is set while the filter must be changed, so it is `filter_ok` inverted, as
# every controller has that key.
FILTER_ALARM_79250 = alarm_bit(PointKey.FILTER_OK, 101, 1, inverted=True)

ALARMS_79250: tuple[Point[bool], ...] = (
    alarm_bit(PointKey.ALARM_EXTERNAL_STOP, 101, 0),
    alarm_bit(PointKey.ALARM_HIGH_PRESSURE, 101, 2),
    alarm_bit(PointKey.ALARM_FROST_FAILURE, 101, 3),
    alarm_bit(PointKey.ALARM_PANEL_COMMUNICATION, 101, 4),
    alarm_bit(PointKey.ALARM_EXTERNAL_FILTER, 101, 5),
    alarm_bit(PointKey.ALARM_FAN_ERROR, 101, 6),
)
"""Datapoint 101's alarm bits but the filter's, as Genvex's Modbus document for the OPT250
controller gives them."""

# Found in material published online alone; Genvex's Modbus document for the OPT250 controller
# leaves bit 7 unnamed.
SENSOR_ALARM_79250 = alarm_bit(PointKey.ALARM_SENSOR_ERROR, 101, 7)


SLAVE_79250_POINTS: tuple[Point[Any], ...] = (
    optima_temperature(PointKey.TEMP_SUPPLY, 0),
    optima_temperature(PointKey.TEMP_OUTSIDE, 2),
    optima_temperature(PointKey.TEMP_EXHAUST, 3),
    # reported: the workbook's 3x0008 T9, which the user manuals call the extra or auxiliary sensor
    optima_temperature(PointKey.TEMP_AUX, 8),
    optima_temperature(PointKey.TEMP_ROOM_PANEL, 9),  # reported: the workbook's 3x0009 "T2 Panel"
    reading(PointKey.HUMIDITY, 10, data_type=DataType.INT16, unit=Unit.PERCENT),
    reading(PointKey.ALARM_BITS, 101),
    FILTER_ALARM_79250,
    optima_percent(PointKey.FAN_DUTYCYCLE_SUPPLY, 102),
    optima_percent(PointKey.FAN_DUTYCYCLE_EXTRACT, 103),
    reading(PointKey.BYPASS_POSITION, 104, unit=Unit.PERCENT),  # reported: the workbook's 3x0104 "Bypass", 0-100%
    optima_percent(PointKey.WATER_VALVE_POSITION, 105),  # reported: the workbook's 3x0105 "Watervalve", 0-100%
    optima_target(0),
    switch(PointKey.FAN_LEVEL_TIMER_ENABLE, 3),
    setting(PointKey.FILTER_REPLACE_INTERVAL, 4, Limits(0, 6, step=1), unit=Unit.MONTHS),
    *optima_fan_presets(6),
    # reported: the workbook's 4x0012 "16) T2 adjustment", 0-50 at 0.1 less 5, shown -5 to 0
    optima_tenths(PointKey.TEMP_ROOM_PANEL_OFFSET, 12, -5, 0, offset=-5),
    optima_whole(PointKey.FAN_LEVEL_TIMER, 13, 1, 9, Unit.HOURS),
    switch(PointKey.FILTER_STOP_ENABLE, 14),
    *optima_regulation_times(18),
    optima_stop_from_panel(24),
    command(PointKey.FILTER_REPLACE_RESET, 105),
)
"""What the Optima 250, 251, 301 and 312 - slave device 79250 - share."""


SLAVE_79250_FAN_LEVEL = setting(PointKey.FAN_LEVEL, 100, Limits(0, 4, step=1), on_write=Refresh(
    [PointKey.FAN_DUTYCYCLE_SUPPLY, PointKey.FAN_DUTYCYCLE_EXTRACT], after=FAN_LEVEL_REREAD_AFTER))
"""The fan level of the Optima 301 and 312."""
