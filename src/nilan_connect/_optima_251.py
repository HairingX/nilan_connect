"""Genvex's Optima 251 as a model: its points, and how its gateway is talked to over micro_nabto.

Sources:
    The gateway's addresses, scales and ranges were found in material published online. Genvex's
    Modbus register workbook, posted at
    https://community.openenergymonitor.org/t/reverse-engineer-heatpump-genvex-combi-185/15992/46,
    has an 'Optima 251' sheet; the gateway's datapoint and setpoint numbers are taken to be its
    register numbers. The user manuals in this repository's docs/models/genvex-optima name the
    sensors and the settings' ranges.
"""
from __future__ import annotations

from modbus_event_connect import PollRate, Unit
from modbus_event_connect.micro_nabto import MicroNabtoModel

from ._keys import PointKey
from ._optima import ALARMS_79250, optima_temperature, optima_tenths, optima_whole
from ._optima_250 import OPTIMA_250_CANDIDATES, OPTIMA_250_POINTS
from ._points import alarm_bit, choice, command, section
from ._shared import (
    ANSWER_WAIT,
    FAST_INTERVAL,
    LATER_ANSWER_WAIT,
    MAX_REGISTERS,
    READ_BACK_AFTER,
    SLOW_INTERVAL,
    WRITE_RETRY,
    WRITE_TAKEN,
    ZEROS,
)
from ._states import Weekday

OPTIMA_251 = MicroNabtoModel(
    "Optima 251", "Genvex", (
        section(reported=(
            *OPTIMA_250_POINTS,
            # reported: the workbook's 3x0012 to 3x0015, T10 to T13, which the user manual does not place
            optima_temperature(PointKey.TEMP_SENSOR_T10, 12),
            optima_temperature(PointKey.TEMP_SENSOR_T11, 13),
            optima_temperature(PointKey.TEMP_SENSOR_T12, 14),
            optima_temperature(PointKey.TEMP_SENSOR_T13, 15),
            # reported: the workbook's 4x0040 "44) Behovsstyring", 0-100; the user manual's item 44,
            # "Demand control", 0 turning it off
            optima_whole(PointKey.DEMAND_CONTROL, 40, 0, 100, Unit.PERCENT),
            # reported: the workbook's 4x0041 to 4x0043 and the user manual's items 45 to 47, "Fire
            # damper": the dampers watched, 0 for none; 1 tests them now; the test's weekday, 1 for
            # Monday
            optima_whole(PointKey.FIRE_DAMPER_COUNT, 41, 0, 4, None),
            command(PointKey.FIRE_DAMPER_TEST_START, 42),
            choice(PointKey.DAMPER_TEST_DAY, 43, codes={day: Weekday(day) for day in range(1, 8)}),
        )),
        section(candidates=(
            # Genvex's Modbus document for the OPT250 controller names these bits; for a 251 they
            # are found only in material published online.
            *ALARMS_79250,
            *OPTIMA_250_CANDIDATES,
            # Not read on a 251 yet. Genvex's register workbook, sheet 'Optima 251'
            # (https://community.openenergymonitor.org/t/reverse-engineer-heatpump-genvex-combi-185/15992/46):
            # A56, 3x0016 "brand_alarm_com_status": "Bit0=Err at SPJ 1, Bit1=Err at SPJ 2, Bit3=Err at
            # SPJ 3, Bit4=Err at SPJ 4", which skips bit 2.
            alarm_bit(PointKey.ALARM_FIRE_DAMPER_1_ERROR, 16, 0),
            alarm_bit(PointKey.ALARM_FIRE_DAMPER_2_ERROR, 16, 1),
            alarm_bit(PointKey.ALARM_FIRE_DAMPER_3_ERROR, 16, 3),
            alarm_bit(PointKey.ALARM_FIRE_DAMPER_4_ERROR, 16, 4),
            # A57, 3x0017 "brand_testresultat": "Bit7=Test OK".
            alarm_bit(PointKey.ALARM_FIRE_TEST_ERROR, 17, 7, inverted=True),
            # A121, 4x0036 "40) Eftervarme (°C)", 0-250 at 0.1 above 15, shown 15-40; the user
            # manual's item 40 is instead an offset from the target temperature.
            optima_tenths(PointKey.TEMP_REHEAT, 36, 15, 40, offset=15),
            # A129, 4x0044 "48) Brand test Time (0-23)"; the user manual gives 1-24.
            optima_whole(PointKey.DAMPER_TEST_HOUR, 44, 0, 23, None),
        )),
    ),
    poll_intervals={
        PollRate.FAST: FAST_INTERVAL,
        PollRate.SLOW: SLOW_INTERVAL,
    },
    read_back_after=READ_BACK_AFTER,
    write_retry=WRITE_RETRY,
    scan_check=None,
    identity_points=(),
    scan_steps=(),
    max_registers=MAX_REGISTERS,
    answer_wait=ANSWER_WAIT,
    later_answer_wait=LATER_ANSWER_WAIT,
    zeros=ZEROS,
    write_taken=WRITE_TAKEN,
)
"""Genvex's Optima 251, as its gateway is talked to over micro_nabto."""
