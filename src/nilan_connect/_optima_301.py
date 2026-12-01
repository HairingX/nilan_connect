"""Genvex's Optima 301 as a model: its points, and how its gateway is talked to over micro_nabto.

Sources:
    The gateway's addresses, scales and ranges were found in material published online. Genvex's
    Modbus register workbook, posted at
    https://community.openenergymonitor.org/t/reverse-engineer-heatpump-genvex-combi-185/15992/46,
    has an 'Optima 301' sheet; the gateway's datapoint and setpoint numbers are taken to be its
    register numbers.
"""
from __future__ import annotations

from modbus_event_connect import Limits, PollRate, Unit
from modbus_event_connect.micro_nabto import MicroNabtoModel

from ._keys import PointKey
from ._optima import (
    ALARMS_79250,
    CONTROL_SENSORS,
    SENSOR_ALARM_79250,
    SLAVE_79250_FAN_LEVEL,
    SLAVE_79250_POINTS,
    optima_aux_relay,
    optima_control_sensor,
    optima_frost_protection,
    optima_heat_pump_settings,
    optima_temperature,
    optima_tenths,
    optima_whole,
)
from ._points import section, setting, state, switch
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

OPTIMA_301 = MicroNabtoModel(
    "Optima 301", "Genvex", (
        section(reported=(
            *SLAVE_79250_POINTS,
            # reported: the workbook's 3x0004 T5; its defrost programs name "Before cooling surface"
            # and "Cooling surface", which T6 is
            optima_temperature(PointKey.TEMP_BEFORE_EVAPORATOR, 4),
            optima_temperature(PointKey.TEMP_EVAPORATOR, 5),
            optima_temperature(PointKey.TEMP_HOTWATER_TOP, 6),
            optima_temperature(PointKey.TEMP_HOTWATER_BOTTOM, 7),
            state(PointKey.BYPASS_ACTIVE, 104),
            # reported: the workbook's 4x0001 "02) Cooling (°C)", 30-100 at a resolution of 0.1, shown 3-10
            setting(PointKey.COOLING_TEMPERATURE, 1, Limits(3, 10, step=0.1), scale=0.1, unit=Unit.CELSIUS),
            switch(PointKey.COOLING_ENABLE, 2),
            # reported: the workbook's 4x0005 "06) Ovndrift timer (timer)", 0-20
            optima_whole(PointKey.STOVE_MODE_TIME, 5, 0, 20, Unit.HOURS),
            optima_control_sensor(15, CONTROL_SENSORS),
            # reported: the workbook's 4x0016 "20) Preheat (on/off)", 0-1
            switch(PointKey.PREHEAT_ENABLE, 16),
            optima_tenths(PointKey.TEMP_PREHEAT, 17, -15, 0, offset=-15),
            # reported: the workbook's 4x0020 "24) Min air volume (%)", 0-100; the Optima 312's user
            # manual, item 24 "Minimum extract air": "The heat pump will not start with extract air
            # flow below this setting."
            optima_whole(PointKey.MIN_AIR_VOLUME, 20, 0, 100, Unit.PERCENT),
            *optima_frost_protection(21),
            *optima_heat_pump_settings(),
            switch(PointKey.REHEAT_ENABLE, 33),  # reported: the workbook's 4x0033 "37) Reheat (on/off)"
            optima_whole(PointKey.TEMP_BEDROOM, 36, 10, 25, Unit.CELSIUS),
            # reported: the workbook's 4x0043 "47) Afrim ventilator hastighed (%)", 0-40
            optima_whole(PointKey.DEFROST_FAN_SPEED, 43, 0, 40, Unit.PERCENT),
            SLAVE_79250_FAN_LEVEL,
        )),
        section(candidates=(
            # Genvex's Modbus document for the OPT250 controller names these bits; for a 301 they
            # are found only in material published online.
            *ALARMS_79250,
            SENSOR_ALARM_79250,
            # Not read on a 301 yet. Genvex's register workbook, sheet 'Optima 301'
            # (https://community.openenergymonitor.org/t/reverse-engineer-heatpump-genvex-combi-185/15992/46):
            # A92, 4x0023 "27) Aux. relay R9", 0-6, where the other Optimas' user manuals name 0-5.
            optima_aux_relay(23),
            # A101, 4x0032 "36) Min external cool (°C)", 0-20, which no user manual describes.
            optima_whole(PointKey.TEMP_COOLING_OUTDOOR_MIN, 32, 0, 20, Unit.CELSIUS),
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
"""Genvex's Optima 301, as its gateway is talked to over micro_nabto."""
