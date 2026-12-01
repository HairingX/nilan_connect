"""Genvex's Optima 250 as a model: its points, and how its gateway is talked to over micro_nabto.

Sources:
    The gateway's addresses, scales and ranges were found in material published online. Genvex's
    Modbus register workbook, posted at
    https://community.openenergymonitor.org/t/reverse-engineer-heatpump-genvex-combi-185/15992/46,
    has an 'Optima 250' sheet; the gateway's datapoint and setpoint numbers are taken to be its
    register numbers. Genvex's Modbus document for the OPT250 controller gives the same registers
    and names the alarm bits. The user manuals in this repository's docs/models/genvex-optima name
    the sensors and the settings' ranges.
"""
from __future__ import annotations

from typing import Any

from modbus_event_connect import DataType, Limits, Point, PollRate, Refresh, Unit
from modbus_event_connect.micro_nabto import MicroNabtoModel

from ._keys import PointKey
from ._optima import (
    ALARMS_79250,
    CONTROL_SENSORS,
    SENSOR_ALARM_79250,
    SLAVE_79250_POINTS,
    optima_aux_relay,
    optima_control_sensor,
    optima_frost,
    optima_humidity_curve,
    optima_rpm,
    optima_temperature,
    optima_tenths,
    optima_whole,
)
from ._points import reading, section, setting, state, switch
from ._shared import (
    ANSWER_WAIT,
    FAN_LEVEL_REREAD_AFTER,
    FAST_INTERVAL,
    LATER_ANSWER_WAIT,
    MAX_REGISTERS,
    READ_BACK_AFTER,
    SLOW_INTERVAL,
    WRITE_RETRY,
    WRITE_TAKEN,
    ZEROS,
)

OPTIMA_250_POINTS: tuple[Point[Any], ...] = (
    *SLAVE_79250_POINTS,
    # reported: the workbook's 3x0001 T2, which the user manual calls the room; 3x0009 is the panel's
    optima_temperature(PointKey.TEMP_ROOM, 1),
    optima_temperature(PointKey.TEMP_EXTRACT, 6),
    # reported: T8, which the user manual calls the frost protection sensor
    optima_temperature(PointKey.TEMP_FROST_PROTECTION, 7),
    reading(PointKey.HUMIDITY_TARGET, 11, data_type=DataType.INT16, unit=Unit.PERCENT),
    # reported: the workbook's 3x0106 "Humidity FAN control +/-", 0-200 for -100 to 100 %
    reading(PointKey.HUMIDITY_FAN_CORRECTION, 106, offset=-100, unit=Unit.PERCENT),
    # reported: read as open at any opening of 3x0104, as it is read through the gateway
    state(PointKey.BYPASS_ACTIVE, 104),
    optima_rpm(PointKey.FAN_RPM_SUPPLY, 108),
    optima_rpm(PointKey.FAN_RPM_EXTRACT, 109),
    switch(PointKey.PREHEAT_ENABLE, 1),
    switch(PointKey.REHEAT_ENABLE, 2),
    switch(PointKey.HUMIDITY_CONTROL_ENABLE, 5),
    optima_control_sensor(15, CONTROL_SENSORS),
    # reported: the workbook's 4x0016 "20) Preheat Temperature", 0-150 at 0.1 less 15, shown -15 to 0
    optima_tenths(PointKey.TEMP_PREHEAT, 16, -15, 0, offset=-15),
    setting(PointKey.TEMP_BYPASS_OPEN_OFFSET, 17, Limits(1, 10, step=0.1), data_type=DataType.INT16, scale=0.1,
            unit=Unit.CELSIUS),
    *optima_frost(20),
    optima_aux_relay(23),
    # reported: the workbook's 4x0025 "29) End bypass at low fresh air", 0-20 °C; the user manual's
    # item 29: "If 0 °C is selected, the function is turned fully off"
    optima_whole(PointKey.TEMP_BYPASS_CLOSE_OFFSET, 25, 0, 20, Unit.CELSIUS),
    *optima_humidity_curve(28),
    setting(PointKey.FAN_LEVEL, 100, Limits(0, 4, step=1), on_write=Refresh(
        [PointKey.FAN_DUTYCYCLE_SUPPLY, PointKey.FAN_DUTYCYCLE_EXTRACT, PointKey.FAN_RPM_SUPPLY,
         PointKey.FAN_RPM_EXTRACT], after=FAN_LEVEL_REREAD_AFTER)),
)
"""What the Optima 250 and 251 share, but the alarm bits."""

OPTIMA_250_CANDIDATES: tuple[Point[Any], ...] = (
    SENSOR_ALARM_79250,
    # Not read on a 250 or 251 yet. Genvex's register workbook, sheets 'Optima 250' A59 and
    # 'Optima 251' A73, and its Modbus document for the OPT250: 3x0107 "Bypass ON/OFF", 0=OFF, 1=ON.
    # The gateway is known to number the controller's registers alike only up to 3x0106.
    state(PointKey.BYPASS_ACTIVE, 107, replaces=PointKey.BYPASS_ACTIVE),
    # Not read on a 250 or 251 yet. Genvex's register workbook, sheet 'Optima 250' A134, 4x0102
    # "Function K3 Heat ON", 0-1; the user manual's key K3 switches the reheating on and off, as
    # its user menu item 03, setpoint 2, does too.
    switch(PointKey.PANEL_REHEAT_ENABLE, 102),
    # A135, 4x0106 "Function K2 Timer", "0=Off, 1-9 = 1-9Hour"; the user manual's key K2 sets the
    # party mode's timer, which overlaps setpoints 3 and 13.
    optima_whole(PointKey.PARTY_TIMER, 106, 0, 9, Unit.HOURS),
)
"""What the Optima 250 and 251 are tried with at the Test level."""

OPTIMA_250_SECTIONS = (
    section(reported=(*OPTIMA_250_POINTS, *ALARMS_79250)),
    section(candidates=OPTIMA_250_CANDIDATES),
)
"""The Optima 250's."""

OPTIMA_250 = MicroNabtoModel(
    "Optima 250", "Genvex", OPTIMA_250_SECTIONS,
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
"""Genvex's Optima 250, as its gateway is talked to over micro_nabto."""
