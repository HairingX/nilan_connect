"""Nilan's CTS400 as a model: its points, and how its gateway is talked to over micro_nabto.

Sources:
    Nilan, "Protocol description Nilan CTS400 Modbus version 1.0", doc. version 1.10,
    22-08-2024: the addresses, decimals, data types and limits of every CTS400 register.
    Nilan, "Software instructions Comfort CTS400" (S75), version 1.30, 20-01-2025: the sensors,
    T1 outdoor, T2 supply, T3 extract, T4 discharge and T7 supply air after an after-heating
    element, the alarm codes, and what the settings for the options, the user selections and the
    fire automation mean.
    Both are in this repository's docs/models/nilan-cts400.

Over micro_nabto a CTS400 is read at the manual's own addresses. What has been read on a unit and
matched to what it showed is verified; the rest of the manual's registers are reported.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from modbus_event_connect import DataType, Key, Limits, Point, PollRate, Quality, Refresh, Scan, Transforms, Unit
from modbus_event_connect.micro_nabto import MicroNabtoModel

from ._keys import PointKey
from ._points import (
    choice,
    command,
    reading,
    section,
    setpoint_reading,
    setting,
    state,
    switch,
    temperature,
)
from ._shared import (
    ANSWER_WAIT,
    FAN_LEVEL_REREAD_AFTER,
    FAST_INTERVAL,
    MAX_REGISTERS,
    READ_BACK_AFTER,
    SLOW_INTERVAL,
    WRITE_RETRY,
    ZEROS,
)
from ._states import Alarm, ExtraSensor, InstalledOption

CTS400_ALARMS: Mapping[int, Alarm] = {
    0: Alarm.NONE, 1: Alarm.CHANGE_FILTER, 15: Alarm.DEFROST_TIMEOUT_EXCHANGER,
    16: Alarm.SENSOR_T1_OPEN, 17: Alarm.SENSOR_T1_SHORT, 18: Alarm.SENSOR_T2_OPEN, 19: Alarm.SENSOR_T2_SHORT,
    20: Alarm.SENSOR_T3_OPEN, 21: Alarm.SENSOR_T3_SHORT, 22: Alarm.SENSOR_T4_OPEN, 23: Alarm.SENSOR_T4_SHORT,
    24: Alarm.SENSOR_T7_OPEN, 25: Alarm.SENSOR_T7_SHORT, 26: Alarm.HUMIDITY_SENSOR_ERROR, 27: Alarm.CO2_SENSOR_ERROR,
    28: Alarm.AFTERHEAT_FROST_THERMOSTAT_ERROR, 29: Alarm.AFTERHEAT_FROST_RISK, 48: Alarm.FIRE_INPUT, 49: Alarm.FIRE,
    50: Alarm.AFTERHEAT_FROST, 51: Alarm.ROOM_TEMPERATURE_LOW, 52: Alarm.EMERGENCY_STOP,
}
"""What each of a CTS400's alarm codes means (software instructions S75, pages 23-24); 0 is none."""

FILTER_RESET_REREADS = Refresh(
    [PointKey.FILTER_OK, PointKey.ALARM_STATUS, PointKey.FILTER_REPLACE_TIME_AGO, PointKey.FILTER_REPLACE_TIME_REMAIN],
    after=2.0,  # measured on a CTS400: all four changed within 1.0 s of a filter reset (HairingX/nilan_connect#4)
)
"""What a filter reset changes, read again once the controller has taken the reset; the wait leaves
room for a unit slower than the one it was measured on."""

FILTER_INTERVAL_REREADS = Refresh(
    [PointKey.FILTER_REPLACE_TIME_REMAIN],
    after=2.0,  # measured on a CTS400: the days left changed 1.0 s after a filter interval (HairingX/nilan_connect#4)
)
"""The days left until the filter change follow the interval, once the controller has taken it."""

FAN_LEVEL_REREADS = Refresh(
    [PointKey.FAN_LEVEL_CURRENT, PointKey.FAN_DUTYCYCLE_EXTRACT, PointKey.FAN_DUTYCYCLE_SUPPLY],
    after=FAN_LEVEL_REREAD_AFTER,
)
"""The level the fans run at and their speeds follow the fan level, once the controller has taken it."""


def _temperature_setting(key: Key[float], address: int, minimum: float, maximum: float) -> Point[float]:
    return setting(key, address, Limits(minimum, maximum, step=0.5), data_type=DataType.INT16, scale=0.1,
                   unit=Unit.CELSIUS)


def _fan_speed(key: Key[float], address: int) -> Point[float]:
    return setting(key, address, Limits(20, 100, step=1), scale=0.1, unit=Unit.PERCENT)


def _history(key: Key[Alarm], code: Key[int], address: int) -> tuple[Point[Any], Point[Any]]:
    """One place of a list of the latest incidents: what it was, and the controller's own code."""
    return reading(key, address, codes=CTS400_ALARMS), reading(code, address)


CTS400_POINTS: tuple[Point[Any], ...] = (
    state(PointKey.DIGITAL_INPUT_1, 20),
    state(PointKey.DIGITAL_INPUT_2, 21),
    state(PointKey.DIGITAL_INPUT_3, 22),
    state(PointKey.BYPASS_ACTIVE, 23),
    reading(PointKey.FAN_DUTYCYCLE_EXTRACT, 24, scale=0.1, unit=Unit.PERCENT),
    reading(PointKey.FAN_DUTYCYCLE_SUPPLY, 25, scale=0.1, unit=Unit.PERCENT),
    reading(PointKey.REHEAT_OUTPUT, 26, scale=0.1, unit=Unit.PERCENT),
    temperature(PointKey.TEMP_OUTSIDE, 27, scale=0.1),                             # T1
    temperature(PointKey.TEMP_SUPPLY, 28, scale=0.1),                              # T2
    temperature(PointKey.TEMP_EXTRACT, 29, scale=0.1),                             # T3
    temperature(PointKey.TEMP_EXHAUST, 30, scale=0.1),                             # T4
    reading(PointKey.HUMIDITY, 31, scale=0.1, unit=Unit.PERCENT),
    reading(PointKey.HUMIDITY_AVG, 46, scale=0.1, unit=Unit.PERCENT),
    reading(PointKey.CO2_LEVEL, 47, unit=Unit.PPM),
    reading(PointKey.VOC_LEVEL, 48, unit=Unit.PPM),
    state(PointKey.FILTER_OK, 49, inverted=True),                                  # 1 = filter change must be made
    state(PointKey.ALARM_STATUS, 50),
    # The latest incidents for information, the newest first, kept once they are over. A real CTS400
    # had 1, 1, 1, 15, 15 here with no alarm active, and 1, 1, 1, 1, 15 once its filter alarm had
    # come. The manual names the first three.
    *_history(PointKey.INFO_HISTORY_1, PointKey.INFO_HISTORY_1_CODE, 56),
    *_history(PointKey.INFO_HISTORY_2, PointKey.INFO_HISTORY_2_CODE, 57),
    *_history(PointKey.INFO_HISTORY_3, PointKey.INFO_HISTORY_3_CODE, 58),
    *_history(PointKey.INFO_HISTORY_4, PointKey.INFO_HISTORY_4_CODE, 59),
    *_history(PointKey.INFO_HISTORY_5, PointKey.INFO_HISTORY_5_CODE, 60),
    reading(PointKey.FAN_LEVEL_CURRENT, 63),
    state(PointKey.HUMIDITY_AVERAGE_OK, 64),
    state(PointKey.FAN_LEVEL_OVERRIDDEN, 65),
    # The time of high humidity counts while the function runs and is 0 once it stops.
    state(PointKey.HUMIDITY_HIGH_ACTIVE, 70),
    reading(PointKey.HUMIDITY_HIGH_LEVEL, 66, scale=0.1),
    reading(PointKey.HUMIDITY_HIGH_LEVEL_TIME, 70, unit=Unit.MINUTES, transform=Transforms.SECONDS_AS_MINUTES),
    state(PointKey.WINTER_MODE_ACTIVE, 72),                                        # 0 = summer, 1 = winter
    state(PointKey.REHEAT_ACTIVE, 74),
    reading(PointKey.FILTER_REPLACE_TIME_AGO, 77, unit=Unit.DAYS, transform=Transforms.HOURS_AS_DAYS),
    state(PointKey.DEFROST_ACTIVE, 91),
    reading(PointKey.FILTER_REPLACE_TIME_REMAIN, 110, unit=Unit.DAYS),

    command(PointKey.ALARM_RESET, 30),
    setting(PointKey.HUMIDITY_LOW_THRESHOLD, 31, Limits(15, 45, step=0.5), scale=0.1, unit=Unit.PERCENT),
    setting(PointKey.FAN_LEVEL_LOW_HUMIDITY, 32, Limits(0, 3, step=1)),
    setting(PointKey.FAN_LEVEL_HIGH_HUMIDITY, 33, Limits(2, 4, step=1)),
    setting(PointKey.FAN_LEVEL_HIGH_HUMIDITY_TIME, 34, Limits(0, 180, step=1), unit=Unit.MINUTES),
    setting(PointKey.CO2_THRESHOLD, 35, Limits(500, 2000, step=1), unit=Unit.PPM),
    setting(PointKey.VOC_THRESHOLD, 36, Limits(500, 2000, step=1), unit=Unit.PPM),
    _temperature_setting(PointKey.TEMP_TARGET, 37, 10, 30),
    _temperature_setting(PointKey.TEMP_REGULATION_DEAD_BAND, 38, 0, 4),
    _temperature_setting(PointKey.TEMP_DEFROST_LOW_THRESHOLD, 39, 1, 5),
    _temperature_setting(PointKey.TEMP_DEFROST_HIGH_THRESHOLD, 40, 5, 10),
    setting(PointKey.DEFROST_MAX_TIME, 41, Limits(5, 60, step=1), unit=Unit.MINUTES),
    setting(PointKey.DEFROST_BREAK_TIME, 43, Limits(15, 760, step=1), unit=Unit.MINUTES),
    _temperature_setting(PointKey.TEMP_WINTER_MODE_THRESHOLD, 45, 5, 20),
    setting(PointKey.FILTER_REPLACE_INTERVAL, 50, Limits(0, 360, step=1), unit=Unit.DAYS,
            on_write=FILTER_INTERVAL_REREADS),
    switch(PointKey.FILTER_ALARM_ON_PANEL, 47),
    choice(PointKey.EXTRA_SENSOR, 48),
    command(PointKey.FILTER_REPLACE_RESET, 51, on_write=FILTER_RESET_REREADS),
    _temperature_setting(PointKey.TEMP_SUPPLY_MIN, 57, 10, 20),
    _temperature_setting(PointKey.TEMP_SUPPLY_MAX, 58, 10, 50),
    _fan_speed(PointKey.FAN_LEVEL1_SUPPLY_PRESET, 59),
    _fan_speed(PointKey.FAN_LEVEL2_SUPPLY_PRESET, 60),
    _fan_speed(PointKey.FAN_LEVEL3_SUPPLY_PRESET, 61),
    _fan_speed(PointKey.FAN_LEVEL4_SUPPLY_PRESET, 62),
    _fan_speed(PointKey.FAN_LEVEL1_EXTRACT_PRESET, 63),
    _fan_speed(PointKey.FAN_LEVEL2_EXTRACT_PRESET, 64),
    _fan_speed(PointKey.FAN_LEVEL3_EXTRACT_PRESET, 65),
    _fan_speed(PointKey.FAN_LEVEL4_EXTRACT_PRESET, 66),
    setting(PointKey.FAN_LEVEL, 69, Limits(1, 4, step=1), on_write=FAN_LEVEL_REREADS),
    switch(PointKey.ENABLE, 70),                                                   # 1 = operation
    switch(PointKey.PANEL_LOCK_FAN_LEVEL, 72),
    switch(PointKey.PANEL_LOCK_ON_OFF, 73),
    switch(PointKey.DEFROST_SUPPLY_FAN, 78),                                       # 0 = stopped, 1 = operation
    setting(PointKey.FAN_LEVEL_HIGH_CO2, 80, Limits(2, 4, step=1)),
)

CTS400_REPORTED_POINTS: tuple[Point[Any], ...] = (
    # "Displays codes for the latest 3 alarms" (software instructions S75, page 22). A real CTS400
    # has only been read with 0 here, its filter alarm active or not: that one is for information.
    *_history(PointKey.ALARM_HISTORY_1, PointKey.ALARM_HISTORY_1_CODE, 51),
    *_history(PointKey.ALARM_HISTORY_2, PointKey.ALARM_HISTORY_2_CODE, 52),
    *_history(PointKey.ALARM_HISTORY_3, PointKey.ALARM_HISTORY_3_CODE, 53),
    reading(PointKey.ANALOG_INPUT_VOLTAGE, 32, scale=0.01, unit=Unit.VOLT),
    temperature(PointKey.TEMP_SUPPLY_AFTER_HEATER, 45, scale=0.1),                 # T7
    reading(PointKey.FIRE_DAMPER_TEST_TIME_AGO, 87, unit=Unit.HOURS),
    reading(PointKey.DIGITAL_INPUT_1_ACTIVE_TIME, 96, unit=Unit.SECONDS),
    state(PointKey.FIRE_DAMPER_OPEN, 100),
    state(PointKey.FIRE_DAMPER_CLOSED, 106),
    state(PointKey.FIRE_INPUT_ACTIVE, 108),

    setting(PointKey.USER_SELECTION_1_TIMEOUT, 71, Limits(0, 180, step=1), unit=Unit.MINUTES),
    setting(PointKey.USER_SELECTION_2_TIMEOUT, 84, Limits(0, 180, step=1), unit=Unit.MINUTES),
    choice(PointKey.EXTRA_INPUT, 82),
    setting(PointKey.TEMP_LOW_ROOM_STOP, 81, Limits(0, 20, step=0.1), scale=0.1, unit=Unit.CELSIUS),
    # The installer's settings of what is fitted and wired, and of the fire protection: only read,
    # as a wrong one can stop the unit or weaken its fire protection.
    setpoint_reading(PointKey.SENSOR_T2_DESELECTED, 42, data_type=DataType.BOOL),
    # The manual names 1 twice, "(1=Manual / 1=Automatic)"; the software instructions give 0=Manual.
    setpoint_reading(PointKey.FIRE_THERMOSTAT_RESET, 46, data_type=DataType.INT16),
    setpoint_reading(PointKey.INSTALLED_OPTION, 53),
    setpoint_reading(PointKey.UNIT_STOP, 74, data_type=DataType.BOOL),
    setpoint_reading(PointKey.FIRE_DAMPER_TEST_INTERVAL, 75),
    setpoint_reading(PointKey.OUTPUT_FUNCTION, 83),
    setpoint_reading(PointKey.FIRE_INPUT_NORMALLY_CLOSED, 86, data_type=DataType.BOOL),
)
"""The manual's registers not yet matched on a unit to what it showed."""

CTS400_CANDIDATES: tuple[Point[Any], ...] = (
    # The list of incidents for information holds five, two more than the manual names, so the list
    # of alarms before it, with two registers between them, is taken to do so too: a guess.
    *_history(PointKey.ALARM_HISTORY_4, PointKey.ALARM_HISTORY_4_CODE, 54),
    *_history(PointKey.ALARM_HISTORY_5, PointKey.ALARM_HISTORY_5_CODE, 55),
    # A real CTS400 read 5 at HR 79 and 6 at HR 85, beyond the manual's 0-4, and 6 at IR 97: the
    # software instructions' fan levels 5 and 6 are chosen only by a user selection. Such a value
    # is read as it is, and only the manual's 0-4 is written.
    setting(PointKey.USER_SELECTION_1_FAN_LEVEL, 79, Limits(0, 4, step=1)),
    setting(PointKey.USER_SELECTION_2_FAN_LEVEL, 85, Limits(0, 4, step=1)),
    reading(PointKey.FAN_LEVEL_ROOM_TEMPERATURE, 97),
    # The software instructions give levels 5 and 6 their own fan speeds, 100 % by default, and the
    # manual names no register for them. A real CTS400 read 1000 at HR 67 and 68, right after the
    # speeds of levels 1-4: a guess, only read.
    setpoint_reading(PointKey.FAN_LEVEL5_SUPPLY_PRESET, 67, scale=0.1, unit=Unit.PERCENT),
    setpoint_reading(PointKey.FAN_LEVEL6_SUPPLY_PRESET, 68, scale=0.1, unit=Unit.PERCENT),
)
"""What a CTS400 is tried with at the Test level."""

CO2_POINTS: tuple[Key[Any], ...] = (PointKey.CO2_LEVEL, PointKey.CO2_THRESHOLD, PointKey.FAN_LEVEL_HIGH_CO2)
"""What a CTS400 has only with a CO2 sensor fitted: its manual shows CO2 regulation "only if a
CO2sensor has been installed"."""

VOC_POINTS: tuple[Key[Any], ...] = (PointKey.VOC_LEVEL, PointKey.VOC_THRESHOLD)
"""What a CTS400 has only with a VOC sensor fitted."""


async def extra_sensor_fitted(scan: Scan) -> None:
    """Mark the CO2 or VOC points missing unless HR 48 says that sensor is fitted."""
    current = (await scan.read([PointKey.EXTRA_SENSOR]))[PointKey.EXTRA_SENSOR]
    fitted = current.value if current.quality is Quality.GOOD else None
    if fitted is not ExtraSensor.CO2:
        scan.set_available(list(CO2_POINTS), False, reason="no CO2 sensor fitted")
    if fitted is not ExtraSensor.VOC:
        scan.set_available(list(VOC_POINTS), False, reason="no VOC sensor fitted")


REHEAT_SENSOR_POINTS: tuple[Key[Any], ...] = (PointKey.TEMP_SUPPLY_AFTER_HEATER,)
"""What a CTS400 has only with an after-heating element fitted: its software instructions give
T7 as the supply air temperature "if an after-heating element has been installed"."""


async def after_heating_fitted(scan: Scan) -> None:
    """Mark T7 missing unless HR 53 says a water or electric after-heating element is fitted."""
    current = (await scan.read([PointKey.INSTALLED_OPTION]))[PointKey.INSTALLED_OPTION]
    fitted = current.value if current.quality is Quality.GOOD else None
    if fitted not in (InstalledOption.WATER_REHEAT, InstalledOption.ELECTRIC_REHEAT):
        scan.set_available(list(REHEAT_SENSOR_POINTS), False, reason="no after-heating element fitted")


CTS400 = MicroNabtoModel(
    "CTS 400", "Nilan",
    [section(verified=CTS400_POINTS), section(reported=CTS400_REPORTED_POINTS),
     section(candidates=CTS400_CANDIDATES)],
    poll_intervals={
        PollRate.FAST: FAST_INTERVAL,
        PollRate.SLOW: SLOW_INTERVAL,
        PollRate.RARE: 900.0,  # guess
    },
    read_back_after=READ_BACK_AFTER,
    write_retry=WRITE_RETRY,
    scan_check=PollRate.RARE,
    identity_points=(),
    scan_steps=[extra_sensor_fitted, after_heating_fitted],
    max_registers=MAX_REGISTERS,
    answer_wait=ANSWER_WAIT,
    later_answer_wait=1.0,  # guess: the 1 s a request is given before it is sent again
    zeros=ZEROS,
    write_taken=frozenset({0}),  # measured on a CTS400: writes it took answered 0 (HairingX/modbus_event_connect#10), writes it did not 0x63 (HairingX/nilan_connect#5)
)
"""Nilan's CTS400, as its gateway is talked to over micro_nabto. Whether an extra sensor is fitted
is checked again every 900 s."""
