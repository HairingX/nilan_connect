"""Genvex's Optima 260 as a model: its points, and how its gateway is talked to over micro_nabto.

Sources:
    The gateway's addresses, scales and ranges were found in material published online. Genvex's
    Modbus register workbook, posted at
    https://community.openenergymonitor.org/t/reverse-engineer-heatpump-genvex-combi-185/15992/46,
    has an 'Optima 260' sheet that names the gateway's datapoint and setpoint of each register,
    and an 'Alarm-Status' sheet that names the bits of its datapoint 15. The user manual in this
    repository's docs/models/genvex-optima names the settings and their ranges.
"""
from __future__ import annotations

from collections.abc import Mapping
from enum import IntEnum

from modbus_event_connect import DataType, Limits, PollRate, Refresh, Unit
from modbus_event_connect.micro_nabto import MicroNabtoModel

from ._keys import PointKey
from ._optima import (
    optima_aux_relay,
    optima_control_sensor,
    optima_fan_presets,
    optima_frost,
    optima_humidity_curve,
    optima_percent,
    optima_regulation_times,
    optima_stop_from_panel,
    optima_target,
    optima_temperature,
    optima_tenths,
    optima_whole,
)
from ._points import (
    alarm_bit,
    command,
    reading,
    section,
    setting,
    state,
    switch,
)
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
from ._states import ControlSensor

CONTROL_SENSORS_260: Mapping[int, IntEnum] = {1: ControlSensor.INLET, 2: ControlSensor.EXHAUST}
"""The regulation methods of the Optima 260: the user manual's item 19 says 0, the room, cannot be
used."""

OPTIMA_260 = MicroNabtoModel(
    "Optima 260", "Genvex", (
        section(reported=(
            optima_temperature(PointKey.TEMP_SUPPLY, 0),
            optima_temperature(PointKey.TEMP_OUTSIDE, 2),
            optima_temperature(PointKey.TEMP_EXHAUST, 3),
            # reported: the workbook's 3x0004 "Forvarme" and 3x0005 "Eftervarme", 0-100
            optima_percent(PointKey.PREHEAT_OUTPUT, 4),
            optima_percent(PointKey.REHEAT_OUTPUT, 5),
            optima_temperature(PointKey.TEMP_EXTRACT, 6),
            # reported: T8 and T9, which the Optima 250's user manual calls the frost protection and
            # the extra sensor, as the 260's uses T9
            optima_temperature(PointKey.TEMP_FROST_PROTECTION, 7),
            optima_temperature(PointKey.TEMP_AUX, 8),
            optima_percent(PointKey.FAN_DUTYCYCLE_SUPPLY, 9),
            optima_percent(PointKey.FAN_DUTYCYCLE_EXTRACT, 10),
            state(PointKey.BYPASS_ACTIVE, 11),
            # reported: the workbook's 3x0011 "Bypass ventil", 0-100, which it gives as datapoint 11
            reading(PointKey.BYPASS_POSITION, 11, unit=Unit.PERCENT),
            optima_percent(PointKey.WATER_VALVE_POSITION, 12),  # reported: the workbook's "Varmtvand ventil"
            reading(PointKey.HUMIDITY, 13, data_type=DataType.INT16, unit=Unit.PERCENT),
            reading(PointKey.HUMIDITY_TARGET, 14, data_type=DataType.INT16, unit=Unit.PERCENT),
            reading(PointKey.ALARM_BITS, 15),
            # Datapoint 15, "Digital (Look at Alarmbit page)": the 'Alarm-Status' sheet's column
            # OPT 260. Its bit 3, "Filter fejl", is set while the filter must be changed, so it is
            # `filter_ok` inverted, as every controller has that key.
            alarm_bit(PointKey.ALARM_SENSOR_ERROR, 15, 0),
            alarm_bit(PointKey.AUX_RELAY_R9_ACTIVE, 15, 2),
            alarm_bit(PointKey.FILTER_OK, 15, 3, inverted=True),
            alarm_bit(PointKey.ALARM_FROST_FAILURE, 15, 4),
            alarm_bit(PointKey.HYGROSTAT_ACTIVE, 15, 6),
            # "Drift R8": the user manual's relay R8 is on while the unit runs at a fan level.
            alarm_bit(PointKey.RUNNING, 15, 12),
            alarm_bit(PointKey.REHEAT_ACTIVE, 15, 13),
            alarm_bit(PointKey.PREHEAT_ACTIVE, 15, 14),
            setting(PointKey.FAN_LEVEL, 0, Limits(0, 4, step=1), on_write=Refresh(
                [PointKey.FAN_DUTYCYCLE_SUPPLY, PointKey.FAN_DUTYCYCLE_EXTRACT], after=FAN_LEVEL_REREAD_AFTER)),
            optima_target(2),
            switch(PointKey.FAN_LEVEL_TIMER_ENABLE, 4),
            optima_whole(PointKey.FILTER_REPLACE_INTERVAL, 5, 0, 12, Unit.MONTHS),
            switch(PointKey.HUMIDITY_CONTROL_ENABLE, 6),
            *optima_fan_presets(7),
            optima_whole(PointKey.FAN_LEVEL_TIMER, 14, 1, 9, Unit.HOURS),
            switch(PointKey.FILTER_STOP_ENABLE, 15),
            optima_control_sensor(16, CONTROL_SENSORS_260),
            # reported: the workbook's 4x0017 "20) Forvarme temperatur", 0-250 at 0.1 less 15, shown
            # -15 to 10, as the user manual's item 20 gives it
            optima_tenths(PointKey.TEMP_PREHEAT, 17, -15, 10, offset=-15),
            setting(PointKey.TEMP_BYPASS_OPEN_OFFSET, 18, Limits(1, 10, step=0.1), data_type=DataType.INT16, scale=0.1,
                    unit=Unit.CELSIUS),
            *optima_regulation_times(19),
            *optima_frost(21),
            optima_aux_relay(24),
            optima_stop_from_panel(25),
            optima_whole(PointKey.TEMP_BYPASS_CLOSE_OFFSET, 26, 0, 20, Unit.CELSIUS),
            *optima_humidity_curve(29),
            # reported: the workbook's 4x0042 to 4x0044, "Boost tid 1" to 3, 0-250 minutes; the
            # user manual's items 45 to 47: the boost for one, two and three presses of its button
            optima_whole(PointKey.BOOST_TIME, 42, 0, 250, Unit.MINUTES),
            optima_whole(PointKey.BOOST_TIME_2, 43, 0, 250, Unit.MINUTES),
            optima_whole(PointKey.BOOST_TIME_3, 44, 0, 250, Unit.MINUTES),
            switch(PointKey.WEEK_PROGRAM_ENABLE, 45),
            command(PointKey.FILTER_REPLACE_RESET, 47),
        )),
        section(candidates=(
            # Not read on a 260 yet. Genvex's register workbook, sheet 'Optima 260'
            # (https://community.openenergymonitor.org/t/reverse-engineer-heatpump-genvex-combi-185/15992/46):
            # A19, 3x0001 T2, datapoint 1; the user manual's item 19 lets the room not be used.
            optima_temperature(PointKey.TEMP_ROOM, 1),
            # A39, 4x0001 "Heat valg (on/off)", setpoint 1: by its place, the user manual's item 03,
            # "Eftervarme", which the sheet's numbered items lack.
            switch(PointKey.REHEAT_ENABLE, 1),
            # A41, 4x0003 "02) Forvarme (on/off)", setpoint 3, 0-1; the user manual's item 02 gives
            # 0 off, 1 by the fresh air, 2 by the exhaust air.
            switch(PointKey.PREHEAT_ENABLE, 3),
            # A75, 4x0037 "40) Eftervarme (°C)", setpoint 37, 0-250 at 0.1 above 15, shown 15-40; the
            # user manual's item 40 is instead an offset from the target temperature.
            optima_tenths(PointKey.TEMP_REHEAT, 37, 15, 40, offset=15),
            # A84, 4x0046 "49) CO2 control", setpoint 46, 0-100, though shown 0-1; the user manual's
            # item 49, "Behovsstyring", 0-100 %.
            optima_whole(PointKey.DEMAND_CONTROL, 46, 0, 100, Unit.PERCENT),
            # Sheet 'Alarm-Status', column OPT 260: bits 1 and 10 of datapoint 15 are both "Bypass
            # ON/OFF"; bit 10 is the one the Optima 251's column names "Bypass / køl" too. Datapoint
            # 11, where it is read below the Test level, is the bypass's opening, 0-100, which reads as
            # open at any opening.
            alarm_bit(PointKey.BYPASS_ACTIVE, 15, 10, replaces=PointKey.BYPASS_ACTIVE),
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
"""Genvex's Optima 260, as its gateway is talked to over micro_nabto."""
