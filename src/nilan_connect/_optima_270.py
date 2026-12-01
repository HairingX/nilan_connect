"""Genvex's Optima 270 as a model: its points, and how its gateway is talked to over micro_nabto.

Sources:
    No Modbus description of an Optima is published. The gateway's addresses, scales and
    ranges were found in material published online. The user manuals in this repository's
    docs/models/genvex-optima name the sensors and the settings' ranges.
"""
from __future__ import annotations

from modbus_event_connect import DataType, Limits, Point, PollRate, Unit
from modbus_event_connect.micro_nabto import MicroNabtoModel

from ._keys import PointKey
from ._optima import (
    optima_270_fan_level,
    optima_270_setting,
    optima_270_switch,
    optima_fan_preset_readings,
    optima_percent,
    optima_rpm,
    optima_target,
    optima_temperature,
    optima_write_address,
)
from ._points import alarm_bit, choice, command, reading, section, setpoint_reading, state
from ._shared import (
    ANSWER_WAIT,
    FAST_INTERVAL,
    LATER_ANSWER_WAIT,
    MAX_REGISTERS,
    READ_BACK_AFTER,
    SLOW_INTERVAL,
    WRITE_RETRY,
    ZEROS,
)
from ._states import ControlSensor

# Datapoint 114's bit 1 is set while the filter must be changed, so it is `filter_ok` inverted, as
# every controller has that key. Measured on an Optima 270 by an owner
# (https://github.com/HairingX/nilan_connect/issues/31): resetting the filter on the panel took 114
# from 2 to 0, while bit 0 and datapoint 115 never moved.
FILTER_ALARM_270 = alarm_bit(PointKey.FILTER_OK, 114, 1, inverted=True)

# The other alarm bits, as found in material published online; none has been read set on a unit.
# Datapoint 114's bit 0 is in none of it.
ALARMS_270: tuple[Point[bool], ...] = (
    alarm_bit(PointKey.ALARM_EXTERNAL_STOP, 114, 2),
    alarm_bit(PointKey.ALARM_SENSOR_T1_ERROR, 114, 3),
    alarm_bit(PointKey.ALARM_SENSOR_T2_ERROR, 114, 4),
    alarm_bit(PointKey.ALARM_SENSOR_T3_ERROR, 114, 5),
    alarm_bit(PointKey.ALARM_SENSOR_T4_ERROR, 114, 6),
    alarm_bit(PointKey.ALARM_SENSOR_T5_ERROR, 114, 7),
    alarm_bit(PointKey.ALARM_SENSOR_T6_ERROR, 114, 8),
    alarm_bit(PointKey.ALARM_SENSOR_T7_ERROR, 114, 9),
    alarm_bit(PointKey.ALARM_SENSOR_T8_ERROR, 114, 10),
    alarm_bit(PointKey.ALARM_SENSOR_T9_ERROR, 114, 11),
    alarm_bit(PointKey.ALARM_HUMIDITY_SENSOR_ERROR, 114, 12),
    alarm_bit(PointKey.ALARM_FIRE_TEST_ERROR, 114, 13),
    alarm_bit(PointKey.ALARM_SUPPLY_FAN_ERROR, 114, 14),
    alarm_bit(PointKey.ALARM_EXTRACT_FAN_ERROR, 114, 15),
    alarm_bit(PointKey.ALARM_FROST_FAILURE, 115, 0),
    alarm_bit(PointKey.ALARM_FIRE_DAMPER_1_ERROR, 115, 1),
    alarm_bit(PointKey.ALARM_FIRE_DAMPER_2_ERROR, 115, 2),
    alarm_bit(PointKey.ALARM_FIRE_DAMPER_3_ERROR, 115, 3),
    alarm_bit(PointKey.ALARM_FIRE_DAMPER_4_ERROR, 115, 4),
    alarm_bit(PointKey.ALARM_FIRE_BOX_1_ERROR, 115, 5),
    alarm_bit(PointKey.ALARM_FIRE_BOX_2_ERROR, 115, 6),
    alarm_bit(PointKey.ALARM_ROTOR, 115, 7),
)
"""The Optima 270's alarm bits but the filter's."""


OPTIMA_270 = MicroNabtoModel(
    "Optima 270", "Genvex", (
        section(verified=(
            optima_percent(PointKey.FAN_DUTYCYCLE_SUPPLY, 18, scale=0.01),
            optima_percent(PointKey.FAN_DUTYCYCLE_EXTRACT, 19, scale=0.01),
            optima_temperature(PointKey.TEMP_SUPPLY, 20),
            optima_temperature(PointKey.TEMP_OUTSIDE, 21),
            optima_temperature(PointKey.TEMP_EXHAUST, 22),
            optima_temperature(PointKey.TEMP_EXTRACT, 23),
            optima_temperature(PointKey.TEMP_FROST_PROTECTION, 24),
            reading(PointKey.HUMIDITY, 26, data_type=DataType.INT16, unit=Unit.PERCENT),
            optima_rpm(PointKey.FAN_RPM_SUPPLY, 35),
            optima_rpm(PointKey.FAN_RPM_EXTRACT, 36),
            reading(PointKey.BYPASS_POSITION, 40, data_type=DataType.INT16),
            optima_percent(PointKey.PREHEAT_OUTPUT, 41, scale=0.01),
            optima_percent(PointKey.REHEAT_OUTPUT, 42, scale=0.01),
            optima_rpm(PointKey.ROTOR_SPEED, 50),
            state(PointKey.BYPASS_ACTIVE, 53),
            reading(PointKey.ALARM_BITS, 114),
            reading(PointKey.ALARM_BITS_HIGH, 115),
            optima_target(1, write_address=optima_write_address(1)),
            optima_270_switch(PointKey.REHEAT_ENABLE, 3),
            optima_270_switch(PointKey.HUMIDITY_CONTROL_ENABLE, 6),
            optima_270_fan_level(),
            optima_270_setting(PointKey.TEMP_BYPASS_OPEN_OFFSET, 21, Limits(1, 10, step=0.1), data_type=DataType.INT16,
                               scale=0.1, unit=Unit.CELSIUS),
            optima_270_setting(PointKey.TEMP_BYPASS_CLOSE_OFFSET, 29, Limits(0, 20, step=1), unit=Unit.CELSIUS),
            optima_270_switch(PointKey.BOOST_ENABLE, 30),
            command(PointKey.FILTER_REPLACE_RESET, 110),
            optima_270_setting(PointKey.BYPASS_FAN_INCREASE, 57, Limits(0, 100, step=1), unit=Unit.PERCENT),
            optima_270_setting(PointKey.TEMP_BYPASS_FAN_INCREASE_OFFSET, 58, Limits(0, 5, step=0.1),
                               data_type=DataType.INT16, scale=0.1, unit=Unit.CELSIUS),
            optima_270_setting(PointKey.BOOST_TIME, 70, Limits(1, 120, step=1), unit=Unit.MINUTES),
            FILTER_ALARM_270,
            # The user manual's EF1 counter, "days since the last filter reset", which the reset sets
            # to 0. Measured on an Optima 270 by an owner
            # (https://github.com/HairingX/nilan_connect/issues/31): the panel's filter reset took it
            # from 250 to 0. Owners report that it stays at 250 once a change is due.
            setpoint_reading(PointKey.FILTER_REPLACE_TIME_AGO, 100, unit=Unit.DAYS),
        )),
        section(reported=(
            # The user manual's EB1 to EB8, the fans' speeds at each level, 0-100 %. Material published
            # online read them at setpoints 8 to 15, and for a time offered to write them, until it
            # found that the gateway does not take the writes; the user manual's EL4 "Modbus modify"
            # is set at the factory to "writing to modbus setpoints limited". So they are only read.
            *optima_fan_preset_readings(),
        )),
        section(candidates=(
            *ALARMS_270,
            # The user manual's EF2 "Filter timer": the months until the filter alert, 0-12, 0 turning
            # it off. An owner's unit read 3 while its panel showed 3 months, the default
            # (https://github.com/HairingX/nilan_connect/issues/31): one value, not yet seen to change.
            optima_270_setting(PointKey.FILTER_REPLACE_INTERVAL, 5, Limits(0, 12, step=1), unit=Unit.MONTHS),
            # The user manual's EF3 "Filter/stop": on, the unit stops 14 days after the filter alert if
            # the filter has not been changed. Reported online as holding register 18 of the same
            # controller; an owner's unit read 0 while its panel showed Off
            # (https://github.com/HairingX/nilan_connect/issues/31), which tells nothing of 1.
            optima_270_switch(PointKey.FILTER_STOP_ENABLE, 18),
            # The holding registers material published online reads over Modbus RTU, wired to the
            # controller, numbered as the gateway's setpoints; not seen through a gateway. The user
            # manual's A4 "Timer levels 3 and 4" on/off and A5, its hours, 1-9.
            optima_270_switch(PointKey.FAN_LEVEL_TIMER_ENABLE, 4),
            optima_270_setting(PointKey.FAN_LEVEL_TIMER, 17, Limits(1, 9, step=1), unit=Unit.HOURS),
            # EC3 "Regulation method": T1 supply air or T7 extract air, 1 or 2.
            choice(PointKey.CONTROL_SENSOR, 19, write_address=optima_write_address(19),
                   codes={1: ControlSensor.INLET, 2: ControlSensor.EXHAUST}),
            # ED2 "Preheating temperature", -15 to +10 °C, in tenths of a °C above -15.
            optima_270_setting(PointKey.TEMP_PREHEAT, 20, Limits(-15, 10, step=0.1), scale=0.1, offset=-15,
                               unit=Unit.CELSIUS),
            # EE5 "Bypass Time min on", 0-60 minutes; material published online found it locked.
            optima_270_setting(PointKey.BYPASS_MIN_TIME, 59, Limits(0, 60, step=1), unit=Unit.MINUTES),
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
    write_taken=frozenset({0, 1}),  # measured on an Optima 270: 8 of 8 writes answered 0x01 and taken (HairingX/modbus_event_connect#37); 0 a guess
)
"""Genvex's Optima 270, as its gateway is talked to over micro_nabto."""
