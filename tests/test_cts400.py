"""What a real CTS400's registers decode to, and what a write sends, through the client and a
simulated gateway."""
import asyncio
import json
from collections.abc import AsyncGenerator, Mapping
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from modbus_event_connect.micro_nabto import DatapointRegister, SetpointRegister

from nilan_connect import (
    CTS400,
    Alarm,
    Candidate,
    Certainty,
    Client,
    DataValue,
    ExtraInput,
    ExtraSensor,
    FireDamperTestInterval,
    FireThermostatReset,
    InstalledOption,
    InvalidValueError,
    Key,
    Level,
    OutputFunction,
    Point,
    PointKey,
    Quality,
    ReadOnlyError,
    Status,
    Unit,
    create_client,
)
from nilan_connect._cts400 import (
    CO2_POINTS,
    CTS400_CANDIDATES,
    CTS400_POINTS,
    CTS400_REPORTED_POINTS,
    REHEAT_SENSOR_POINTS,
    VOC_POINTS,
)
from nilan_connect.testing import FakeClock, SimulatedMicroNabtoDevice, client_for

EMAIL = "user@example.invalid"
SETPOINT_WRITE = 0x2B
CTS400_IDENTITY = {"device_number": 72280, "device_model": 1140, "slave_device_number": 72270, "slave_device_model": 1}

READ: dict[str, dict[str, int]] = json.loads(
    (Path(__file__).parent / "cts400_read_2026_09_27.json").read_text(encoding="utf-8"))
"""Every register the manual lists, as a CTS400 answered them on 2026-09-27, bypass open and
its filter alarm active."""

HISTORY = {"54": 0, "55": 0, "59": 1, "60": 15}
"""The places of the two histories no list names, as the same CTS400 answered them on 2026-12-28, its
filter alarm active; the places the manual names answered as in `READ`."""
READ["datapoints"] |= HISTORY


def _point(key: str) -> Point[Any]:
    return next(p for p in (*CTS400_POINTS, *CTS400_REPORTED_POINTS, *CTS400_CANDIDATES) if p.key == key)


# ================================================================== through a simulated gateway


@pytest_asyncio.fixture  # pyright: ignore[reportUntypedFunctionDecorator, reportUnknownMemberType]
async def gateway() -> AsyncGenerator[SimulatedMicroNabtoDevice, None]:
    simulated = SimulatedMicroNabtoDevice(
        emails=frozenset({EMAIL}), identity=CTS400_IDENTITY,
        datapoint_registers={(0, int(a)): v for a, v in READ["datapoints"].items()},
        setpoint_registers={(0, int(a)): v for a, v in READ["setpoints"].items()})
    async with simulated:
        yield simulated


def _with_datapoints(changes: Mapping[int, int]) -> SimulatedMicroNabtoDevice:
    """The unit as it was read, but for `changes` by datapoint."""
    datapoints = {(0, int(a)): v for a, v in READ["datapoints"].items()} | {(0, a): v for a, v in changes.items()}
    return SimulatedMicroNabtoDevice(
        emails=frozenset({EMAIL}), identity=CTS400_IDENTITY, datapoint_registers=datapoints,
        setpoint_registers={(0, int(a)): v for a, v in READ["setpoints"].items()})


def _client(gateway: SimulatedMicroNabtoDevice, *, read_only: bool = False, clock: FakeClock | None = None,
            level: Level = Level.DOCUMENTED) -> Client:
    return client_for(gateway, email=EMAIL, timeout=0.2, retries=1, clock=clock, read_only=read_only, level=level)


async def _connected(gateway: SimulatedMicroNabtoDevice, *, read_only: bool = False,
                     level: Level = Level.DOCUMENTED) -> Client:
    client = _client(gateway, read_only=read_only, level=level)
    await client.connect()
    return client


async def _written(gateway: SimulatedMicroNabtoDevice) -> list[tuple[int, ...]]:
    """A write gets no answer to wait for, so wait for the gateway to have received it."""
    for _ in range(100):
        if gateway.received(SETPOINT_WRITE):
            break
        await asyncio.sleep(0.01)
    return [item for command in gateway.received(SETPOINT_WRITE) for item in command.items]


async def test_a_client_tells_what_the_gateway_reported(gateway: SimulatedMicroNabtoDevice) -> None:
    client = await _connected(gateway)
    try:
        assert client.identity == CTS400_IDENTITY
    finally:
        await client.disconnect()


async def test_a_real_units_registers_read_as_what_they_mean(gateway: SimulatedMicroNabtoDevice) -> None:
    client = await _connected(gateway)
    try:
        expected: dict[Key[Any], object] = {
            PointKey.TEMP_OUTSIDE: 15.2, PointKey.TEMP_SUPPLY: 16.4, PointKey.TEMP_EXTRACT: 23.1,
            PointKey.TEMP_EXHAUST: 23.9, PointKey.HUMIDITY: 56.0,
            PointKey.FAN_DUTYCYCLE_EXTRACT: 26.0, PointKey.FAN_DUTYCYCLE_SUPPLY: 24.0,
            PointKey.FAN_LEVEL_CURRENT: 1, PointKey.FAN_LEVEL: 1, PointKey.FAN_LEVEL_OVERRIDDEN: False,
            PointKey.FAN_LEVEL1_EXTRACT_PRESET: 26.0, PointKey.FAN_LEVEL1_SUPPLY_PRESET: 24.0,
            PointKey.BYPASS_ACTIVE: True, PointKey.ALARM_STATUS: True, PointKey.FILTER_OK: False,
            PointKey.FILTER_REPLACE_TIME_AGO: 139.0, PointKey.FILTER_REPLACE_TIME_REMAIN: 0,
            PointKey.FILTER_REPLACE_INTERVAL: 90, PointKey.WINTER_MODE_ACTIVE: False,
            PointKey.TEMP_WINTER_MODE_THRESHOLD: 12.0, PointKey.HUMIDITY_HIGH_ACTIVE: False,
            PointKey.HUMIDITY_AVERAGE_OK: True,
            PointKey.HUMIDITY_HIGH_LEVEL: 64.6, PointKey.HUMIDITY_HIGH_LEVEL_TIME: 0.0,
            PointKey.ENABLE: True, PointKey.TEMP_TARGET: 23.0, PointKey.HUMIDITY_LOW_THRESHOLD: 30.0,
            # The filter alarm is for information, so it is in that history and not in the alarms'.
            PointKey.ALARM_HISTORY_1: Alarm.NONE, PointKey.INFO_HISTORY_1: Alarm.CHANGE_FILTER,
        }
        found = {key: current.value for key in expected if (current := client.value(key)) is not None}
        assert found == pytest.approx(expected)
    finally:
        await client.disconnect()


async def test_every_readable_point_of_a_real_unit_is_read(gateway: SimulatedMicroNabtoDevice) -> None:
    """The unit has no extra sensor (HR 48 = 0) and no after-heating element (HR 53 = 1), so it has
    no CO2, VOC or T7 points."""
    client = await _connected(gateway)
    try:
        lacks = set(CO2_POINTS) | set(VOC_POINTS) | set(REHEAT_SENSOR_POINTS)
        readable = {p.key for p in (*CTS400_POINTS, *CTS400_REPORTED_POINTS) if p.readable} - lacks
        assert {key for key in readable if (v := client.value(key)) is not None and v.quality is Quality.GOOD} == readable
        assert set(client.unavailable_reasons) == lacks
    finally:
        await client.disconnect()


async def test_a_new_filter_alarm_moves_the_information_history_one_place() -> None:
    """What a CTS400 answered on 2026-12-08, with no alarm active, and on 2026-12-28, after its filter
    alarm had come."""
    before = {49: 0, 50: 0, 56: 1, 57: 1, 58: 1, 59: 15, 60: 15}
    after = {49: 1, 50: 1, 56: 1, 57: 1, 58: 1, 59: 1, 60: 15}
    places = [PointKey.INFO_HISTORY_1, PointKey.INFO_HISTORY_2, PointKey.INFO_HISTORY_3, PointKey.INFO_HISTORY_4,
              PointKey.INFO_HISTORY_5]
    filter_, defrost = Alarm.CHANGE_FILTER, Alarm.DEFROST_TIMEOUT_EXCHANGER
    for answered, active, expected in ((before, False, [filter_] * 3 + [defrost] * 2),
                                       (after, True, [filter_] * 4 + [defrost])):
        async with _with_datapoints(answered) as running:
            client = await _connected(running)
            try:
                assert _value(client, PointKey.ALARM_STATUS) is active
                assert [_value(client, key) for key in places] == expected
            finally:
                await client.disconnect()


async def test_an_alarm_the_manual_does_not_list_has_no_name_and_keeps_its_code() -> None:
    async with _with_datapoints({51: 30, 52: 16}) as running:
        client = await _connected(running)
        try:
            unnamed = client.value(PointKey.ALARM_HISTORY_1)
            assert unnamed is not None and (unnamed.value, unnamed.quality) == (None, Quality.NO_DATA)
            assert _value(client, PointKey.ALARM_HISTORY_1_CODE) == 30
            assert _value(client, PointKey.ALARM_HISTORY_2) is Alarm.SENSOR_T1_OPEN
            assert _value(client, PointKey.ALARM_HISTORY_2_CODE) == 16
        finally:
            await client.disconnect()


@pytest.mark.parametrize(("level", "places"), [(Level.DOCUMENTED, 3), (Level.TEST, 5)])
async def test_the_alarm_history_has_the_manuals_three_places_and_two_more_at_the_test_level(
        gateway: SimulatedMicroNabtoDevice, level: Level, places: int) -> None:
    client = await _connected(gateway, level=level)
    try:
        assert {key for key in client.points if key.startswith("alarm_history_")} == {
            f"alarm_history_{n}{kind}" for n in range(1, places + 1) for kind in ("", "_code")}
    finally:
        await client.disconnect()


async def test_high_humidity_is_active_while_its_time_counts_whatever_the_24_hour_average_says() -> None:
    """The unit was seen counting the time of high humidity while IR 64 stayed 1."""
    datapoints = {(0, int(a)): v for a, v in READ["datapoints"].items()} | {(0, 64): 1, (0, 65): 1, (0, 70): 95}
    async with SimulatedMicroNabtoDevice(
            emails=frozenset({EMAIL}), identity=CTS400_IDENTITY, datapoint_registers=datapoints,
            setpoint_registers={(0, int(a)): v for a, v in READ["setpoints"].items()}) as running:
        client = await _connected(running)
        try:
            assert _value(client, PointKey.HUMIDITY_HIGH_ACTIVE) is True
            assert _value(client, PointKey.HUMIDITY_AVERAGE_OK) is True
            assert _value(client, PointKey.HUMIDITY_HIGH_LEVEL_TIME) == pytest.approx(95 / 60)
            assert _value(client, PointKey.FAN_LEVEL_OVERRIDDEN) is True
        finally:
            await client.disconnect()


@pytest.mark.parametrize(("sensor", "has", "lacks"), [
    (ExtraSensor.CO2, CO2_POINTS, VOC_POINTS),
    (ExtraSensor.VOC, VOC_POINTS, CO2_POINTS),
], ids=["co2", "voc"])
async def test_a_unit_has_the_points_of_the_extra_sensor_fitted(
        gateway: SimulatedMicroNabtoDevice, sensor: ExtraSensor, has: tuple[Key[Any], ...],
        lacks: tuple[Key[Any], ...]) -> None:
    gateway.setpoint_registers[(0, 48)] = sensor
    client = await _connected(gateway)
    try:
        assert set(has) <= set(client.points)
        assert not set(lacks) & set(client.points)
    finally:
        await client.disconnect()


@pytest.mark.parametrize(("option", "has_t7"), [
    (InstalledOption.NORMAL, False),
    (InstalledOption.WATER_REHEAT, True),
    (InstalledOption.ELECTRIC_REHEAT, True),
    (InstalledOption.FIRE_AUTOMATION, False),
], ids=["normal", "water", "electric", "fire"])
async def test_a_unit_has_t7_only_with_an_after_heating_element_fitted(
        gateway: SimulatedMicroNabtoDevice, option: InstalledOption, has_t7: bool) -> None:
    gateway.setpoint_registers[(0, 53)] = option
    client = await _connected(gateway)
    try:
        assert (PointKey.TEMP_SUPPLY_AFTER_HEATER in client.points) is has_t7
        if not has_t7:
            assert client.unavailable_reasons[PointKey.TEMP_SUPPLY_AFTER_HEATER] == "no after-heating element fitted"
    finally:
        await client.disconnect()


@pytest.mark.parametrize("key,value,register", [
    (PointKey.ENABLE, False, 0),
    (PointKey.TEMP_TARGET, 21.5, 215),
    (PointKey.FAN_LEVEL, 3, 3),
    (PointKey.ALARM_RESET, True, 1),
    (PointKey.FILTER_REPLACE_RESET, True, 1),
], ids=["enable", "temp_target", "fan_level", "alarm_reset", "filter_replace_reset"])
async def test_a_write_reaches_its_setpoint(gateway: SimulatedMicroNabtoDevice, key: str, value: object,
                                            register: int) -> None:
    client = await _connected(gateway)
    try:
        await client.write(_point(key).key, value)
        write = _point(key).write
        assert isinstance(write, SetpointRegister)
        assert (0, write.address, register) in await _written(gateway)
    finally:
        await client.disconnect()


def _value[T](client: Client, key: Key[T]) -> T | None:
    current = client.value(key)
    return current.value if current is not None else None


def _polled(key: Key[Any], old: DataValue[Any] | None, new: DataValue[Any]) -> None:
    """A subscriber that only makes its key read."""


async def _clocked(gateway: SimulatedMicroNabtoDevice) -> tuple[Client, FakeClock]:
    """A client on the gateway whose time moves only when the test advances it."""
    clock = FakeClock()
    client = _client(gateway, clock=clock)
    await client.connect()
    return client, clock


async def test_a_filter_reset_reads_the_filters_status_and_timers_again_two_seconds_later(
        gateway: SimulatedMicroNabtoDevice) -> None:
    """A CTS400 was seen changing them all within 1.0 s of the reset."""
    client, clock = await _clocked(gateway)
    try:
        client.subscribe(PointKey.FILTER_OK, _polled)
        client.subscribe(PointKey.ALARM_STATUS, _polled)
        client.subscribe(PointKey.FILTER_REPLACE_TIME_AGO, _polled)
        client.subscribe(PointKey.FILTER_REPLACE_TIME_REMAIN, _polled)
        await client.write(PointKey.FILTER_REPLACE_RESET, True)
        # What the controller does once it has taken the reset.
        gateway.datapoint_registers.update({(0, 49): 0, (0, 50): 0, (0, 77): 0, (0, 110): 90})
        clock.advance(1.9)
        await client.poll()
        assert _value(client, PointKey.FILTER_OK) is False
        clock.advance(0.1)
        await client.poll()
        assert [_value(client, PointKey.FILTER_OK), _value(client, PointKey.ALARM_STATUS),
                _value(client, PointKey.FILTER_REPLACE_TIME_AGO),
                _value(client, PointKey.FILTER_REPLACE_TIME_REMAIN)] == [True, False, 0.0, 90]
    finally:
        await client.disconnect()


async def test_a_fan_level_reads_the_fans_level_and_speeds_again_three_seconds_later(
        gateway: SimulatedMicroNabtoDevice) -> None:
    """A CTS400 was seen changing them 1.3 to 1.8 s after the level was written."""
    client, clock = await _clocked(gateway)
    try:
        client.subscribe(PointKey.FAN_LEVEL_CURRENT, _polled)
        client.subscribe(PointKey.FAN_DUTYCYCLE_EXTRACT, _polled)
        client.subscribe(PointKey.FAN_DUTYCYCLE_SUPPLY, _polled)
        await client.write(PointKey.FAN_LEVEL, 2)
        # What the controller does once it has taken the level.
        gateway.datapoint_registers.update({(0, 63): 2, (0, 24): 410, (0, 25): 400})
        clock.advance(2.9)
        await client.poll()
        assert _value(client, PointKey.FAN_LEVEL_CURRENT) == 1
        clock.advance(0.1)
        await client.poll()
        assert [_value(client, PointKey.FAN_LEVEL_CURRENT), _value(client, PointKey.FAN_DUTYCYCLE_EXTRACT),
                _value(client, PointKey.FAN_DUTYCYCLE_SUPPLY)] == [2, 41.0, 40.0]
    finally:
        await client.disconnect()


@pytest.mark.parametrize("key,value,address", [
    (PointKey.FAN_LEVEL, 2, 69),
    (PointKey.FILTER_REPLACE_INTERVAL, 91, 50),
    (PointKey.TEMP_TARGET, 21.5, 37),
], ids=["fan_level", "filter_replace_interval", "temp_target"])
async def test_a_written_setting_is_read_back_one_second_later_whatever_it_makes_read_again(
        gateway: SimulatedMicroNabtoDevice, key: Key[Any], value: object, address: int) -> None:
    client, clock = await _clocked(gateway)
    try:
        client.subscribe(key, _polled)
        await client.write(key, value)
        # What the controller holds once it has taken the write, put another way by its panel.
        gateway.setpoint_registers[(0, address)] = 4 if key is PointKey.FAN_LEVEL else 100
        clock.advance(0.9)
        await client.poll()
        assert _value(client, key) == value
        clock.advance(0.1)
        await client.poll()
        assert _value(client, key) != value
    finally:
        await client.disconnect()


async def test_a_filter_interval_reads_the_days_left_again_two_seconds_later(
        gateway: SimulatedMicroNabtoDevice) -> None:
    """A CTS400 was seen changing them 1.0 s after the interval was written."""
    client, clock = await _clocked(gateway)
    try:
        client.subscribe(PointKey.FILTER_REPLACE_TIME_REMAIN, _polled)
        await client.write(PointKey.FILTER_REPLACE_INTERVAL, 91)
        # What the controller does once it has taken the interval.
        gateway.datapoint_registers[(0, 110)] = 91
        clock.advance(1.9)
        await client.poll()
        assert _value(client, PointKey.FILTER_REPLACE_TIME_REMAIN) == 0
        clock.advance(0.1)
        await client.poll()
        assert _value(client, PointKey.FILTER_REPLACE_TIME_REMAIN) == 91
    finally:
        await client.disconnect()


async def test_a_created_client_sends_a_write_again_until_the_gateway_takes_it(
        gateway: SimulatedMicroNabtoDevice) -> None:
    """A CTS400's gateway answered 0x63 and 0x85 to writes it took on a later try."""
    host, port = gateway.address
    client = create_client(email=EMAIL, host=host, port=port)
    await client.connect()
    try:
        gateway.write_statuses = [0x63, 0x85]
        assert await client.write(PointKey.FAN_LEVEL, 2) is True
        assert len(gateway.received(SETPOINT_WRITE)) == 3
        assert gateway.setpoint_registers[(0, 69)] == 2
    finally:
        await client.disconnect()


async def test_a_cts400_keeps_a_read_sent_again_open_1_s_for_a_later_answer(
        gateway: SimulatedMicroNabtoDevice) -> None:
    host, port = gateway.address
    client = create_client(email=EMAIL, host=host, port=port)
    await client.connect()
    try:
        assert client.diagnostics()["later_answer_wait"] == 1.0
    finally:
        await client.disconnect()


async def test_a_value_outside_the_manuals_limits_is_refused(gateway: SimulatedMicroNabtoDevice) -> None:
    client = await _connected(gateway)
    try:
        with pytest.raises(InvalidValueError):
            await client.write(PointKey.TEMP_TARGET, 30.5)
        assert not gateway.received(SETPOINT_WRITE)
    finally:
        await client.disconnect()


async def test_a_client_reaches_a_gateway_on_the_port_it_is_given(gateway: SimulatedMicroNabtoDevice) -> None:
    host, port = gateway.address
    client = create_client(email=EMAIL, host=host, port=port, read_only=True)
    await client.connect()
    try:
        assert client.model is CTS400
    finally:
        await client.disconnect()


async def test_a_read_only_client_writes_nothing(gateway: SimulatedMicroNabtoDevice) -> None:
    client = await _connected(gateway, read_only=True)
    try:
        with pytest.raises(ReadOnlyError):
            await client.write(PointKey.ENABLE, False)
        assert not gateway.received(SETPOINT_WRITE)
    finally:
        await client.disconnect()


async def test_a_gateway_that_leaves_one_read_unanswered_still_counts_as_answering_but_not_two(
        gateway: SimulatedMicroNabtoDevice) -> None:
    """A CTS602's gateway was seen leaving one read unanswered every 33 minutes and answering the next."""
    client, clock = await _clocked(gateway)
    try:
        client.subscribe(PointKey.TEMP_OUTSIDE, _polled)
        gateway.silent = True
        clock.advance(10.0)
        await client.poll()
        assert client.status(Status.CONNECTED).value is True
        clock.advance(10.0)
        await client.poll()
        assert client.status(Status.CONNECTED).value is False
    finally:
        await client.disconnect()


async def test_whether_an_extra_sensor_is_fitted_is_checked_again_every_900_s(
        gateway: SimulatedMicroNabtoDevice) -> None:
    client, clock = await _clocked(gateway)
    try:
        gained: list[frozenset[Key[Any]]] = []
        client.subscribe_points(lambda new, lost: gained.append(new))
        gateway.setpoint_registers[(0, 48)] = ExtraSensor.CO2
        clock.advance(899.0)
        await client.poll()
        assert gained == []
        clock.advance(1.0)
        await client.poll()
        assert gained == [frozenset(CO2_POINTS)]
    finally:
        await client.disconnect()


# ================================================================ the rest of the manual's registers

MANUAL_REGISTERS: list[tuple[Key[Any], DatapointRegister | SetpointRegister, float, object]] = [
    (PointKey.ANALOG_INPUT_VOLTAGE, DatapointRegister(32), 0.01, 3.08),
    (PointKey.TEMP_SUPPLY_AFTER_HEATER, DatapointRegister(45), 0.1, 0.0),
    (PointKey.FIRE_DAMPER_TEST_TIME_AGO, DatapointRegister(87), 1, 0),
    (PointKey.DIGITAL_INPUT_1_ACTIVE_TIME, DatapointRegister(96), 1, 0),
    (PointKey.FIRE_DAMPER_OPEN, DatapointRegister(100), 1, False),
    (PointKey.FIRE_DAMPER_CLOSED, DatapointRegister(106), 1, False),
    (PointKey.FIRE_INPUT_ACTIVE, DatapointRegister(108), 1, False),
    (PointKey.SENSOR_T2_DESELECTED, SetpointRegister(42), 1, False),
    (PointKey.FIRE_THERMOSTAT_RESET, SetpointRegister(46), 1, FireThermostatReset.MANUAL),
    (PointKey.INSTALLED_OPTION, SetpointRegister(53), 1, InstalledOption.NORMAL),
    (PointKey.USER_SELECTION_1_TIMEOUT, SetpointRegister(71), 1, 0),
    (PointKey.UNIT_STOP, SetpointRegister(74), 1, False),
    (PointKey.FIRE_DAMPER_TEST_INTERVAL, SetpointRegister(75), 1, FireDamperTestInterval.DAYS_28),
    (PointKey.TEMP_LOW_ROOM_STOP, SetpointRegister(81), 0.1, 0.0),
    (PointKey.EXTRA_INPUT, SetpointRegister(82), 1, ExtraInput.USER_SELECTION_2),
    (PointKey.OUTPUT_FUNCTION, SetpointRegister(83), 1, OutputFunction.OFF),
    (PointKey.USER_SELECTION_2_TIMEOUT, SetpointRegister(84), 1, 0),
    (PointKey.FIRE_INPUT_NORMALLY_CLOSED, SetpointRegister(86), 1, False),
]
"""The registers of the manual that are reported: where each is read, its scale, and what the real
unit's register decodes to."""

TRIED: list[tuple[Key[Any], DatapointRegister | SetpointRegister, float, object]] = [
    (PointKey.USER_SELECTION_1_FAN_LEVEL, SetpointRegister(79), 1, 5),
    (PointKey.USER_SELECTION_2_FAN_LEVEL, SetpointRegister(85), 1, 6),
    (PointKey.FAN_LEVEL_ROOM_TEMPERATURE, DatapointRegister(97), 1, 6),
]
"""The registers of the manual the real unit read beyond its range, tried at the Test level."""


@pytest.mark.parametrize(("key", "register", "scale", "expected"),
                         [pytest.param(*row, id=str(row[0])) for row in (*MANUAL_REGISTERS, *TRIED)])
async def test_a_manual_register_not_yet_matched_on_a_unit_is_reported_and_reads_as_the_real_unit_answered(
        gateway: SimulatedMicroNabtoDevice, key: Key[Any], register: DatapointRegister | SetpointRegister,
        scale: float, expected: object) -> None:
    if key in REHEAT_SENSOR_POINTS:
        gateway.setpoint_registers[(0, 53)] = InstalledOption.ELECTRIC_REHEAT
    client = await _connected(gateway, level=Level.TEST)
    try:
        point = client.points[key]
        assert (point.read, point.scale, point.certainty) == (register, pytest.approx(scale), Certainty.REPORTED)
        assert point.candidate == (Candidate() if key in dict.fromkeys(k for k, *_ in TRIED) else None)
        current = client.value(key)
        assert current is not None and current.quality is Quality.GOOD
        assert current.value == pytest.approx(expected)
        assert type(current.value) is type(expected)
    finally:
        await client.disconnect()


GUESSED: list[tuple[Key[Any], SetpointRegister]] = [
    (PointKey.FAN_LEVEL5_SUPPLY_PRESET, SetpointRegister(67)),
    (PointKey.FAN_LEVEL6_SUPPLY_PRESET, SetpointRegister(68)),
]
"""Registers the manual does not name, tried at the Test level; the real unit read 1000 at each."""


@pytest.mark.parametrize(("key", "register"), [pytest.param(*row, id=str(row[0])) for row in GUESSED])
async def test_a_register_the_manual_does_not_name_is_tried_only_read_and_reads_as_the_real_unit_answered(
        gateway: SimulatedMicroNabtoDevice, key: Key[Any], register: SetpointRegister) -> None:
    gateway.setpoint_registers[(0, register.address)] = 1000
    client = await _connected(gateway, level=Level.TEST)
    try:
        point = client.points[key]
        assert (point.read, point.write, point.unit, point.candidate) == (register, None, Unit.PERCENT, Candidate())
        current = client.value(key)
        assert current is not None and current.quality is Quality.GOOD
        assert current.value == pytest.approx(100.0)
    finally:
        await client.disconnect()


async def test_below_the_test_level_a_cts400_has_no_value_read_beyond_the_manuals_range(
        gateway: SimulatedMicroNabtoDevice) -> None:
    client = await _connected(gateway)
    try:
        assert [key for key, *_ in (*TRIED, *GUESSED) if client.has(key)] == []
    finally:
        await client.disconnect()


@pytest.mark.parametrize(("key", "value", "address", "register"), [
    (PointKey.USER_SELECTION_1_TIMEOUT, 180, 71, 180),
    (PointKey.USER_SELECTION_2_TIMEOUT, 15, 84, 15),
    (PointKey.TEMP_LOW_ROOM_STOP, 12.5, 81, 125),
    (PointKey.EXTRA_INPUT, ExtraInput.FILTER_GUARD, 82, 2),
    (PointKey.USER_SELECTION_1_FAN_LEVEL, 4, 79, 4),
    (PointKey.USER_SELECTION_2_FAN_LEVEL, 0, 85, 0),
], ids=["user_selection_1_timeout", "user_selection_2_timeout", "temp_low_room_stop", "extra_input",
        "user_selection_1_fan_level", "user_selection_2_fan_level"])
async def test_an_owners_setting_from_the_manual_is_written_to_its_setpoint(
        gateway: SimulatedMicroNabtoDevice, key: Key[Any], value: object, address: int, register: int) -> None:
    client = await _connected(gateway, level=Level.TEST)
    try:
        assert client.points[key].write == SetpointRegister(address)
        await client.write(key, value)
        assert await _written(gateway) == [(0, address, register)]
    finally:
        await client.disconnect()


@pytest.mark.parametrize(("key", "value"), [
    (PointKey.USER_SELECTION_1_TIMEOUT, 181),
    (PointKey.USER_SELECTION_2_TIMEOUT, 181),
    (PointKey.TEMP_LOW_ROOM_STOP, 20.1),
    (PointKey.TEMP_LOW_ROOM_STOP, -0.1),
    (PointKey.USER_SELECTION_1_FAN_LEVEL, 5),
    (PointKey.USER_SELECTION_2_FAN_LEVEL, 6),
    (PointKey.EXTRA_INPUT, 3),
], ids=["user_selection_1_timeout", "user_selection_2_timeout", "temp_low_room_stop_high", "temp_low_room_stop_low",
        "user_selection_1_fan_level", "user_selection_2_fan_level", "extra_input_unnamed"])
async def test_an_owners_setting_from_the_manual_refuses_a_value_outside_its_range(
        gateway: SimulatedMicroNabtoDevice, key: Key[Any], value: object) -> None:
    """The real unit read 5 and 6 as the user selections' fan levels; only the manual's 0-4 is written."""
    client = await _connected(gateway, level=Level.TEST)
    try:
        with pytest.raises(InvalidValueError):
            await client.write(key, value)
        assert not gateway.received(SETPOINT_WRITE)
    finally:
        await client.disconnect()


ONLY_READ: list[Key[Any]] = [
    key for key, *_ in [*MANUAL_REGISTERS, *TRIED] if key not in (
        PointKey.USER_SELECTION_1_TIMEOUT, PointKey.USER_SELECTION_2_TIMEOUT, PointKey.TEMP_LOW_ROOM_STOP,
        PointKey.EXTRA_INPUT, PointKey.USER_SELECTION_1_FAN_LEVEL, PointKey.USER_SELECTION_2_FAN_LEVEL)]
"""The manual's registers but the owner's settings: what the unit measures, and the installer's and
the fire protection's settings."""


@pytest.mark.parametrize("key", ONLY_READ, ids=str)
async def test_a_value_or_installers_setting_from_the_manual_cannot_be_written(
        gateway: SimulatedMicroNabtoDevice, key: Key[Any]) -> None:
    if key in REHEAT_SENSOR_POINTS:
        gateway.setpoint_registers[(0, 53)] = InstalledOption.ELECTRIC_REHEAT
    client = await _connected(gateway, level=Level.TEST)
    try:
        assert client.points[key].write is None
        current = client.value(key)
        assert current is not None
        with pytest.raises(ValueError, match="cannot be written"):
            await client.write(key, current.value)
        assert not gateway.received(SETPOINT_WRITE)
    finally:
        await client.disconnect()


@pytest.mark.parametrize(("key", "address", "raw"), [
    (PointKey.EXTRA_INPUT, 82, 3),
    (PointKey.INSTALLED_OPTION, 53, 0),
], ids=["extra_input", "installed_option"])
async def test_a_state_the_manuals_do_not_name_reads_as_no_data_with_its_raw_number(
        gateway: SimulatedMicroNabtoDevice, key: Key[Any], address: int, raw: int) -> None:
    """The Modbus manual lets HR 82 reach 3, which neither it nor the software instructions name."""
    gateway.setpoint_registers[(0, address)] = raw
    client = await _connected(gateway)
    try:
        current = client.value(key)
        assert current is not None
        assert (current.value, current.quality, current.raw) == (None, Quality.NO_DATA, (raw,))
    finally:
        await client.disconnect()


@pytest.mark.parametrize(("raw", "expected"), [(0, FireThermostatReset.MANUAL), (1, FireThermostatReset.AUTOMATIC)])
async def test_a_fire_thermostat_is_reset_by_hand_at_0_and_by_itself_at_1(
        gateway: SimulatedMicroNabtoDevice, raw: int, expected: FireThermostatReset) -> None:
    """The Modbus manual's "(1=Manual / 1=Automatic)" names 1 twice; the software instructions give
    "0=Manual / 1=Automatic", 0 the default in both."""
    gateway.setpoint_registers[(0, 46)] = raw
    client = await _connected(gateway)
    try:
        assert _value(client, PointKey.FIRE_THERMOSTAT_RESET) is expected
    finally:
        await client.disconnect()
