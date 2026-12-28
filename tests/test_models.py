"""Every controller: the model a handshake selects, the rules every model keeps, the points checked
against the manuals, and values through a simulated gateway."""
import csv
import dataclasses
import json
from collections import Counter
from collections.abc import AsyncGenerator, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from modbus_event_connect import Fixed, Retry, Section, Steps, Within
from modbus_event_connect.micro_nabto import DatapointRegister, RereadZeros, SetpointRegister
from modbus_event_connect.testing import ResolvedModel, assert_models_valid, resolve

from nilan_connect import (
    CTS400,
    CTS602,
    CTS602_LIGHT,
    OPTIMA_250,
    OPTIMA_251,
    OPTIMA_260,
    OPTIMA_270,
    OPTIMA_301,
    OPTIMA_312,
    OPTIMA_314,
    Alarm,
    AuxRelayFunction,
    Candidate,
    Certainty,
    Client,
    CompressorPriority,
    ControlSensor,
    ElectricCoil,
    FilterReplaceInterval,
    MODELS,
    Identity,
    Level,
    Limits,
    MicroNabtoModel,
    MinAirVolumeMode,
    ModelError,
    OperationState,
    Point,
    PointKey,
    PollRate,
    Unit,
    Weekday,
    model_points,
    select_model,
)
from nilan_connect._points import (
    alarm_bit,
    choice,
    command,
    reading,
    section,
    setpoint_bit,
    setpoint_reading,
    setting,
    state,
    switch,
    temperature,
)
from nilan_connect.testing import SimulatedMicroNabtoDevice, client_for

DOCS = Path(__file__).parent.parent / "docs" / "models"
EMAIL = "user@example.invalid"
SETPOINT_WRITE = 0x2B


def _cts602(slave_model: int) -> Identity:
    return {"device_model": 1140, "slave_device_number": 2763306, "slave_device_model": slave_model}


VARIANTS: dict[str, tuple[MicroNabtoModel, Identity]] = {
    "CTS400": (CTS400, {"device_model": 1140, "slave_device_number": 72270, "slave_device_model": 1}),
    **{f"CTS602/{n}": (CTS602, _cts602(n)) for n in (0, 3, 9, 13, 20, 23, 44, 144, 244)},
    "CTS602_LIGHT": (CTS602_LIGHT, _cts602(2)),
    "OPTIMA_250": (OPTIMA_250, {"device_model": 1040, "slave_device_number": 79250, "slave_device_model": 1}),
    "OPTIMA_251": (OPTIMA_251, {"device_model": 1040, "slave_device_number": 79250, "slave_device_model": 8}),
    "OPTIMA_260": (OPTIMA_260, {"device_model": 1040, "slave_device_number": 70810, "slave_device_model": 26}),
    "OPTIMA_270": (OPTIMA_270, {"device_model": 2010, "device_number": 79265}),
    "OPTIMA_301": (OPTIMA_301, {"device_model": 1040, "slave_device_number": 79250, "slave_device_model": 5}),
    "OPTIMA_312": (OPTIMA_312, {"device_model": 1040, "slave_device_number": 79250, "slave_device_model": 9}),
    "OPTIMA_314": (OPTIMA_314, {"device_model": 2020, "device_number": 79280}),
}
"""A handshake of each controller, and of each CTS602 variant its sections tell apart."""

GROUP_STARTS: dict[str, dict[tuple[str, int], int]] = {
    "CTS602": {("IR", 200): 31, ("IR", 400): 64, ("IR", 1000): 84, ("IR", 1100): 98, ("HR", 1000): 136,
             ("HR", 1100): 154, ("HR", 1200): 170, ("HR", 1700): 189, ("HR", 1800): 201},
    "CTS602_LIGHT": {("IR", 200): 30, ("IR", 400): 63, ("IR", 1000): 83, ("IR", 1100): 97, ("HR", 1000): 132,
                   ("HR", 1100): 148},
}
"""The gateway address of the first register of each of a manual's groups, by controller."""

MANUALS: dict[str, tuple[str, ...]] = {
    "CTS602": ("nilan-cts602", "nilan-cts602-hmi350t"), "CTS602_LIGHT": ("nilan-cts602-light",)}

HANDSHAKE_ZEROS = {"device_number": 0, "device_model": 0, "slave_device_number": 0, "slave_device_model": 0}
"""What a simulated gateway's handshake says for a number the test does not care about."""


def _resolved(variant: str, level: Level = Level.DOCUMENTED) -> ResolvedModel:
    model, identity = VARIANTS[variant]
    return resolve(model, identity, level)


def _points(variant: str, level: Level = Level.DOCUMENTED) -> list[Point[Any]]:
    """Every point of `variant` but the candidates below `level` Test, those left out for their
    certainty included."""
    return list(_resolved(variant, level).points.values())


def _point(variant: str, key: str, level: Level = Level.DOCUMENTED) -> Point[Any]:
    return _resolved(variant, level).point(key)


def _manual(folder: str) -> dict[tuple[str, int], dict[str, str]]:
    with (DOCS / folder / "registers.csv").open(encoding="utf-8") as rows:
        return {(row["table"], int(row["address"])): row for row in csv.DictReader(rows)}


# ============================================================================== selection


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_a_handshake_selects_its_model(variant: str) -> None:
    model, identity = VARIANTS[variant]
    assert select_model(identity) is model


@pytest.mark.parametrize("device_model", [1140, 1141])
def test_both_nilan_device_models_select_the_cts400(device_model: int) -> None:
    identity = {"device_model": device_model, "slave_device_number": 72270, "slave_device_model": 1}
    assert select_model(identity) is CTS400


@pytest.mark.parametrize("identity", [
    {"device_model": 1140, "slave_device_number": 72270, "slave_device_model": 2},
    {"device_model": 1040, "slave_device_number": 79250, "slave_device_model": 3},
    {"device_model": 1040, "slave_device_number": 70810, "slave_device_model": 1},
    {"device_model": 2010, "device_number": 1},
    {"device_model": 9999},
], ids=["cts400-other-slave-model", "optima-other-slave-model", "optima-260-other-slave-model",
        "optima-270-other-device", "unknown"])
def test_no_model_is_selected_for_a_controller_not_supported(identity: dict[str, int]) -> None:
    assert select_model(identity) is None


# ================================================================================== rules


def test_the_models_are_every_model_a_handshake_selects() -> None:
    assert set(MODELS) == {model for model, _ in VARIANTS.values()}
    assert_models_valid(MODELS, identities=[identity for _, identity in VARIANTS.values()])


@pytest.mark.parametrize("model", sorted({name.split("/")[0] for name in VARIANTS}))
def test_each_model_is_valid_for_its_variants(model: str) -> None:
    """Every section of a model must be one some variant has."""
    variants = [VARIANTS[name] for name in VARIANTS if name.split("/")[0] == model]
    assert_models_valid([variants[0][0]], identities=[identity for _, identity in variants])


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.name)
def test_a_models_points_are_every_point_it_declares_at_any_level(model: MicroNabtoModel) -> None:
    """A model's sections are fixed: none repeats its points per instance."""
    assert all(isinstance(section, Section) for section in model.sections)
    assert {point.key for point in model_points(model)} == model.keys


def test_the_points_of_a_model_with_candidates_hold_them_beside_the_points_they_replace() -> None:
    bypass = [point for point in model_points(OPTIMA_250) if point.key == PointKey.BYPASS_ACTIVE]
    assert [point.candidate for point in bypass] == [None, Candidate(replaces=PointKey.BYPASS_ACTIVE)]
    assert {point.certainty for point in model_points(CTS602)} == set(Certainty)


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.name)
def test_every_models_readings_are_read_every_10_s_its_settings_every_180_s_and_a_write_read_back_after_1_s(
        model: MicroNabtoModel) -> None:
    assert (model.poll_intervals[PollRate.FAST], model.poll_intervals[PollRate.SLOW]) == (10.0, 180.0)
    assert model.read_back_after == 1.0


def test_only_a_cts400_checks_what_it_scanned_and_does_so_every_900_s() -> None:
    """Whether a CO2 or VOC sensor is fitted can change, so the CTS400 scans for it again."""
    assert {model.name: model.scan_check for model in MODELS} == {
        model.name: PollRate.RARE if model is CTS400 else None for model in MODELS}
    assert {model.name: set(model.poll_intervals) for model in MODELS} == {
        model.name: {PollRate.FAST, PollRate.SLOW, *([PollRate.RARE] if model is CTS400 else [])} for model in MODELS}
    assert CTS400.poll_intervals[PollRate.RARE] == 900.0


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.name)
def test_only_a_cts400_keeps_a_read_sent_again_open_shorter_than_5_s(model: MicroNabtoModel) -> None:
    assert model.later_answer_wait == (1.0 if model is CTS400 else 5.0)


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.name)
def test_every_gateway_is_asked_for_64_registers_and_takes_its_zeros_after_7_5_s(model: MicroNabtoModel) -> None:
    assert model.max_registers == 64
    assert model.zeros == RereadZeros(within=7.5, wait=Steps(0.5, then=Fixed(1.0)), at_once=True, halves=True)


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.name)
def test_every_gateway_is_given_two_seconds_to_answer_a_request_it_has_acknowledged(model: MicroNabtoModel) -> None:
    assert model.answer_wait == 2.0


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.name)
def test_every_model_sends_a_write_not_taken_again_every_half_second_for_15_s(model: MicroNabtoModel) -> None:
    assert model.write_retry == Retry(Fixed(0.5), Within(15.0))


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.name)
def test_an_optima_270_and_314_name_0x01_as_a_write_taken_and_every_model_names_0(
        model: MicroNabtoModel) -> None:
    assert model.write_taken == (frozenset({0, 1}) if model in (OPTIMA_270, OPTIMA_314) else frozenset({0}))


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.name)
def test_every_model_reads_what_follows_a_fan_level_again_3_s_after_it_is_written(model: MicroNabtoModel) -> None:
    variant = next(name for name, (found, _) in VARIANTS.items() if found is model)
    on_write = _point(variant, PointKey.FAN_LEVEL).on_write
    assert on_write is not None and on_write.after == 3.0


def test_every_key_is_declared() -> None:
    declared = {str(key) for key in PointKey.all()}
    assert {point.key for variant in VARIANTS for point in _points(variant)} <= declared


def test_only_the_cts400_the_optima_270_and_four_cts602_temperatures_are_verified() -> None:
    verified = {(variant.split("/")[0], point.key) for variant in VARIANTS for point in _points(variant)
                if point.certainty is Certainty.VERIFIED}
    assert {model for model, _ in verified} == {"CTS400", "OPTIMA_270", "CTS602"}
    assert {key for model, key in verified if model == "CTS602"} == {
        "temp_supply", "temp_extract", "temp_exhaust", "temp_outside"}
    assert {point.key for point in _points("CTS400") if point.certainty is not Certainty.VERIFIED} == set(
        CTS400_REPORTED)


CTS400_REPORTED = (
    *(f"alarm_history_{n}{kind}" for n in (1, 2, 3) for kind in ("", "_code")),
    "analog_input_voltage", "temp_supply_after_heater", "fire_damper_test_time_ago", "digital_input_1_active_time",
    "fire_damper_open", "fire_damper_closed", "fire_input_active", "user_selection_1_timeout",
    "user_selection_2_timeout", "extra_input", "temp_low_room_stop", "sensor_t2_deselected", "fire_thermostat_reset",
    "installed_option", "unit_stop", "fire_damper_test_interval", "output_function", "fire_input_normally_closed")
"""The CTS400 manual's registers that have been read on a unit but not matched to what it showed."""


def test_below_the_test_level_an_optima_270s_only_alarm_bit_is_the_filters_and_its_alarm_words_are_verified() -> None:
    bits = {point.key: point.certainty for point in _points("OPTIMA_270") if point.data_type.bit_index is not None}
    assert bits == {PointKey.FILTER_OK: Certainty.VERIFIED}
    assert _point("OPTIMA_270", PointKey.ALARM_BITS).certainty is Certainty.VERIFIED
    assert _point("OPTIMA_270", PointKey.ALARM_BITS_HIGH).certainty is Certainty.VERIFIED


@pytest.mark.parametrize(("alarm_bits", "filter_ok"), [(0b10, False), (0b01, True), (0, True)])
async def test_an_optima_270s_filter_alarm_is_bit_1_of_datapoint_114(alarm_bits: int, filter_ok: bool) -> None:
    """Resetting the filter on an Optima 270's panel took datapoint 114 from 2 to 0
    (HairingX/nilan_connect#31)."""
    async for client, _ in _client(VARIANTS["OPTIMA_270"][1], {114: alarm_bits}, {}):
        assert _value(client, PointKey.FILTER_OK) is filter_ok
    assert _point("OPTIMA_270", PointKey.FILTER_OK).data_type.bit_index == 1


def test_below_the_test_level_an_optima_314_has_its_alarm_words_but_no_alarm_bit() -> None:
    """No alarm bit has been read on a 314."""
    assert [point.key for point in _points("OPTIMA_314") if point.data_type.bit_index is not None] == []
    assert _point("OPTIMA_314", PointKey.ALARM_BITS).certainty is Certainty.REPORTED


@pytest.mark.parametrize(("variant", "key", "expected"), [
    ("CTS602/0", PointKey.TEMP_SUPPLY, Certainty.VERIFIED),
    ("CTS602/0", PointKey.TEMP_ROOM, Certainty.REPORTED),
    ("CTS602/0", PointKey.TEMP_CONTROLLER, Certainty.INFERRED),
    ("CTS602/3", PointKey.TEMP_EXTRACT, Certainty.REPORTED),
    ("CTS602/13", PointKey.TEMP_EXTRACT, Certainty.VERIFIED),
    ("OPTIMA_314", PointKey.TEMP_SUPPLY, Certainty.REPORTED),
])
def test_a_point_is_as_certain_as_its_section_gives_it(variant: str, key: str, expected: Certainty) -> None:
    assert _point(variant, key).certainty is expected


def test_one_point_given_under_two_certainties_in_two_sections_has_each_in_its_own() -> None:
    point = Point(PointKey.TEMP_SUPPLY, read=SetpointRegister(1), poll_rate=PollRate.SLOW)
    verified, inferred = section(verified=[point]), section(inferred=[point])
    assert [p.certainty for p in (*verified.points, *inferred.points)] == [Certainty.VERIFIED, Certainty.INFERRED]


def test_a_point_built_to_replace_another_is_refused_outside_the_candidates() -> None:
    with pytest.raises(ModelError, match="preheat_enable"):
        section(reported=[switch(PointKey.PREHEAT_ENABLE, 16, replaces=PointKey.PREHEAT_ENABLE)])


def test_a_candidate_keeps_the_certainty_it_was_built_with_and_replaces_what_it_was_built_to() -> None:
    new, replacing = section(candidates=[
        switch(PointKey.PREHEAT_ENABLE, 16), state(PointKey.BYPASS_ACTIVE, 107, replaces=PointKey.BYPASS_ACTIVE)]).points
    assert (new.candidate, new.certainty) == (Candidate(), Certainty.REPORTED)
    assert (replacing.candidate, replacing.certainty) == (Candidate(replaces=PointKey.BYPASS_ACTIVE), Certainty.REPORTED)


@pytest.mark.parametrize("built", [
    reading(PointKey.TEMP_SUPPLY, 1, replaces=PointKey.TEMP_SUPPLY),
    temperature(PointKey.TEMP_SUPPLY, 1, scale=0.1, replaces=PointKey.TEMP_SUPPLY),
    state(PointKey.BYPASS_ACTIVE, 1, replaces=PointKey.TEMP_SUPPLY),
    alarm_bit(PointKey.BYPASS_ACTIVE, 1, 0, replaces=PointKey.TEMP_SUPPLY),
    setpoint_reading(PointKey.TEMP_SUPPLY, 1, replaces=PointKey.TEMP_SUPPLY),
    setting(PointKey.TEMP_SUPPLY, 1, None, replaces=PointKey.TEMP_SUPPLY),
    setpoint_bit(PointKey.BYPASS_ACTIVE, 1, 0, replaces=PointKey.TEMP_SUPPLY),
    choice(PointKey.ELECTRIC_COIL, 1, replaces=PointKey.TEMP_SUPPLY),
    switch(PointKey.BYPASS_ACTIVE, 1, replaces=PointKey.TEMP_SUPPLY),
    command(PointKey.BYPASS_ACTIVE, 1, replaces=PointKey.TEMP_SUPPLY),
], ids=["reading", "temperature", "state", "alarm_bit", "setpoint_reading", "setting", "setpoint_bit", "choice",
        "switch", "command"])
def test_every_kind_of_point_can_be_built_to_replace_another(built: Point[Any]) -> None:
    assert built.candidate == Candidate(replaces=PointKey.TEMP_SUPPLY)


def test_a_model_refuses_a_candidate_replacing_a_point_it_does_not_have() -> None:
    """An Optima 301 has no humidity control switch."""
    candidate = section(candidates=[
        switch(PointKey.HUMIDITY_CONTROL_ENABLE, 16, replaces=PointKey.HUMIDITY_CONTROL_ENABLE)])
    with pytest.raises(ModelError, match="humidity_control_enable"):
        dataclasses.replace(OPTIMA_301, sections=(*OPTIMA_301.sections, candidate))


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_no_two_keys_are_written_to_one_register(variant: str) -> None:
    written = Counter((type(point.write).__name__, point.write.address)
                      for point in _points(variant) if point.write is not None)
    assert [register for register, count in written.items() if count > 1] == []


# =========================================================================== against the manuals


CTS400_GUESSED = {"fan_level5_supply_preset", "fan_level6_supply_preset", "alarm_history_4", "alarm_history_4_code",
                  "alarm_history_5", "alarm_history_5_code"}
"""What a CTS400 is tried with at registers its manual does not name."""

CTS400_SEEN = {"info_history_4", "info_history_4_code", "info_history_5", "info_history_5_code"}
"""What a CTS400 was seen to hold at registers its manual does not name."""

CTS400_NOT_IN_THE_MANUAL = CTS400_GUESSED | CTS400_SEEN


def _in_the_cts400_manual(point: Point[Any]) -> bool:
    access = point.read or point.write
    assert access is not None
    return ("HR" if isinstance(access, SetpointRegister) else "IR", access.address) in _manual("nilan-cts400")


def test_a_cts400_point_at_a_register_its_manual_does_not_name_is_only_read_and_a_guess_unless_seen() -> None:
    unnamed = [point for point in _points("CTS400", Level.TEST) if not _in_the_cts400_manual(point)]
    assert {point.key for point in unnamed} == CTS400_NOT_IN_THE_MANUAL
    assert not any(point.writable for point in unnamed)
    assert {point.key for point in unnamed if point.candidate is not None} == CTS400_GUESSED
    assert {point.key for point in unnamed if point.certainty is Certainty.VERIFIED and point.candidate is None} == CTS400_SEEN


@pytest.mark.parametrize("point", [point for point in _points("CTS400", Level.TEST) if point.key not in CTS400_NOT_IN_THE_MANUAL],
                         ids=lambda point: point.key)
def test_a_cts400_point_is_its_register_as_the_manual_gives_it(point: Point[Any]) -> None:
    """A CTS400 is read at its manual's own addresses."""
    access = point.read or point.write
    assert access is not None
    row = _manual("nilan-cts400")[("HR" if isinstance(access, SetpointRegister) else "IR", access.address)]
    decimals = int(row["decimals"] or 0)
    assert point.scale == pytest.approx(10 ** -decimals)
    assert (point.data_type.kind.name == "INT16") == row["data_type"].startswith("Signed")
    manual_range = None if not row["min"] else (int(row["min"]) * 10 ** -decimals, int(row["max"]) * 10 ** -decimals)
    if point.writable and point.key.type is bool:
        assert manual_range in (None, (0, 1))
    elif point.writable and point.states:
        assert manual_range is not None
        assert all(manual_range[0] <= state <= manual_range[1] for state in point.states)
    elif point.writable:
        assert point.limits is not None and manual_range is not None
        assert (point.limits.min, point.limits.max) == pytest.approx(manual_range)


@pytest.mark.parametrize("model", sorted(GROUP_STARTS))
def test_an_inferred_address_is_a_manual_register_placed_by_its_group(model: str) -> None:
    """Within one of a manual's groups the gateway keeps the manual's order and spacing."""
    documented = {register for folder in MANUALS[model] for register in _manual(folder)}
    placed = {(table, start + address - base): address
              for (table, base), start in GROUP_STARTS[model].items()
              for table_, address in documented if table_ == table and address // 100 * 100 == base}
    for variant in (name for name in VARIANTS if name.split("/")[0] == model):
        for point in _points(variant):
            if point.certainty is not Certainty.INFERRED:
                continue
            assert point.read is not None
            table = "HR" if isinstance(point.read, SetpointRegister) else "IR"
            assert (table, point.read.address) in placed, point.key


# =============================================================================== decisions


@pytest.mark.parametrize("variant", ["CTS602/0", "CTS602/244", "CTS602_LIGHT"])
def test_a_cts602_has_no_filter_reset(variant: str) -> None:
    """None of the three CTS602 manuals documents one, and the address found elsewhere is untested."""
    assert PointKey.FILTER_REPLACE_RESET not in {point.key for point in _points(variant)}


@pytest.mark.parametrize("variant", ["CTS602/0", "CTS602/244"])
def test_a_cts602_has_no_damper_test_day(variant: str) -> None:
    """Its two manuals number HR 1102 differently: 1 is "Wednesday 0400" in one, Monday in the other."""
    assert PointKey.DAMPER_TEST_DAY not in {point.key for point in _points(variant)}


def test_the_damper_test_day_is_only_read_as_choosing_one_cannot_be_undone() -> None:
    assert _point("CTS602_LIGHT", PointKey.DAMPER_TEST_DAY).write is None


@pytest.mark.parametrize(("variant", "address"), [("CTS602/0", 159), ("CTS602_LIGHT", 153)])
async def test_a_cts602s_filter_interval_is_one_of_the_manuals_periods(variant: str, address: int) -> None:
    """By its group the setpoint is HR 1105 AirFlow.FiltAlmType: "0: Pressure guard 1: 30 days 2: 90 days ..."."""
    async for client, _ in _client(VARIANTS[variant][1], {}, {address: 2}):
        assert _value(client, PointKey.FILTER_REPLACE_INTERVAL_CHOICE) is FilterReplaceInterval.DAYS_90
        assert not client.has(PointKey.FILTER_REPLACE_INTERVAL)


def test_an_optima_301_neither_reads_nor_writes_its_minimum_air_volume_as_preheat() -> None:
    """Genvex's workbook gives setpoint 20 as "24) Min air volume (%)"; preheat is setpoint 16."""
    at_20 = [point.key for point in _points("OPTIMA_301") if SetpointRegister(20) in (point.read, point.write)]
    assert at_20 == [PointKey.MIN_AIR_VOLUME]
    assert _point("OPTIMA_301", PointKey.PREHEAT_ENABLE).read == SetpointRegister(16)


def test_an_optima_301s_cooling_setting_is_3_to_10_c_in_tenths() -> None:
    """Genvex's workbook: 4x0001 "02) Cooling (°C)", 30-100 at a resolution of 0.1."""
    point = _point("OPTIMA_301", PointKey.COOLING_TEMPERATURE)
    assert (point.limits, point.unit, point.scale) == (Limits(3, 10, step=0.1), Unit.CELSIUS, 0.1)


async def test_an_optima_301s_cooling_setting_reads_and_writes_tenths_of_a_degree() -> None:
    async for client, simulated in _client(VARIANTS["OPTIMA_301"][1], {}, {1: 55}):
        assert _value(client, PointKey.COOLING_TEMPERATURE) == pytest.approx(5.5)
        assert await client.write(PointKey.COOLING_TEMPERATURE, 7.0) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 1, 70),)]


@pytest.mark.parametrize("variant", ["OPTIMA_270", "OPTIMA_314"])
async def test_an_optima_270s_and_314s_setpoint_100_is_the_days_since_the_filter_was_changed(variant: str) -> None:
    """The user manual's EF1 counter, which owners report stays at 250 once a change is due; it is
    never written."""
    async for client, _ in _client(VARIANTS[variant][1], {}, {100: 250}):
        assert _value(client, PointKey.FILTER_REPLACE_TIME_AGO) == 250
        assert not client.has(PointKey.FILTER_REPLACE_INTERVAL)
    point = _point(variant, PointKey.FILTER_REPLACE_TIME_AGO)
    assert (point.read, point.write, point.unit) == (SetpointRegister(100), None, Unit.DAYS)


@pytest.mark.parametrize(("variant", "certainty"), [
    ("OPTIMA_270", Certainty.VERIFIED), ("OPTIMA_314", Certainty.REPORTED)])
def test_an_optimas_setpoint_100_is_verified_on_the_270_alone(variant: str, certainty: Certainty) -> None:
    """An Optima 270's went from 250 to 0 when its filter was reset on the panel
    (HairingX/nilan_connect#31); no 314 has been read."""
    assert _point(variant, PointKey.FILTER_REPLACE_TIME_AGO).certainty is certainty


@pytest.mark.parametrize(("raw", "coil", "reheater", "preheater"), [
    (0, ElectricCoil.NONE, False, False), (1, ElectricCoil.REHEAT, True, False), (2, ElectricCoil.PREHEAT, False, True)])
async def test_an_optima_312s_setpoint_21_is_the_electric_coil_fitted(
        raw: int, coil: ElectricCoil, reheater: bool, preheater: bool) -> None:
    """The user manual's item 25: "0 = No electric heating coil installed, 1 = Electric reheater
    installed, 2 = Electric preheater installed"."""
    async for client, _ in _client(VARIANTS["OPTIMA_312"][1], {}, {21: raw}):
        assert _value(client, PointKey.ELECTRIC_COIL) is coil
        assert _value(client, PointKey.REHEAT_COIL_FITTED) is reheater
        assert _value(client, PointKey.PREHEAT_COIL_FITTED) is preheater


def test_an_optima_312s_electric_coil_is_only_read() -> None:
    """Writing it would tell the controller another coil is installed."""
    at_21 = {point.key: point.write for point in _points("OPTIMA_312") if point.read == SetpointRegister(21)}
    assert at_21 == {PointKey.ELECTRIC_COIL: None, PointKey.REHEAT_COIL_FITTED: None,
                     PointKey.PREHEAT_COIL_FITTED: None}


@pytest.mark.parametrize(("variant", "address"), [("OPTIMA_301", 4), ("OPTIMA_312", 4), ("OPTIMA_314", 65)])
def test_an_optimas_sensor_t5_is_the_air_before_the_evaporator(variant: str, address: int) -> None:
    """The Optima 312's user manual: "T5 Before cooling coil, T6 Cooling coil"."""
    at_t5 = [point.key for point in _points(variant) if point.read == DatapointRegister(address)]
    assert at_t5 == [PointKey.TEMP_BEFORE_EVAPORATOR]


@pytest.mark.parametrize("variant", ["OPTIMA_301", "OPTIMA_312"])
def test_an_optimas_sensor_t2_is_the_room_at_its_panel(variant: str) -> None:
    """Genvex's workbook: 3x0009 "T2 Panel"."""
    at_9 = [point.key for point in _points(variant) if point.read == DatapointRegister(9)]
    assert at_9 == [PointKey.TEMP_ROOM_PANEL]


def test_an_optima_314s_datapoint_24_is_the_hot_water_tanks_bottom() -> None:
    """The user manual calls sensor T8 the tank bottom."""
    at_24 = [point.key for point in _points("OPTIMA_314") if point.read == DatapointRegister(24)]
    assert at_24 == [PointKey.TEMP_HOTWATER_BOTTOM]


# ================================================================== levels and candidates

POINTS: dict[str, dict[str, str]] = json.loads((Path(__file__).parent / "points.json").read_text(encoding="utf-8"))
"""Every point of each variant but its candidates, by key, inferred ones included."""


def _alarm_bits(address: int, keys: Mapping[int, str]) -> dict[str, str]:
    """Reported alarm bits of datapoint `address`, by key, from `keys` by bit."""
    return {key: f"reported DatapointRegister(address={address}, obj=0) None DataType.bit({bit}) x1+0"
            for bit, key in keys.items()}


OPTIMA_270_314_ALARMS_114 = {
    2: "alarm_external_stop", 3: "alarm_sensor_t1_error", 4: "alarm_sensor_t2_error", 5: "alarm_sensor_t3_error",
    6: "alarm_sensor_t4_error", 7: "alarm_sensor_t5_error", 8: "alarm_sensor_t6_error", 9: "alarm_sensor_t7_error",
    10: "alarm_sensor_t8_error", 11: "alarm_sensor_t9_error", 12: "alarm_humidity_sensor_error",
    13: "alarm_fire_test_error", 14: "alarm_supply_fan_error", 15: "alarm_extract_fan_error"}
"""The alarm bits of datapoint 114 material published online gives an Optima 270 and 314, by bit."""

OPTIMA_270_314_ALARMS_115 = {
    1: "alarm_fire_damper_1_error", 2: "alarm_fire_damper_2_error", 3: "alarm_fire_damper_3_error",
    4: "alarm_fire_damper_4_error", 5: "alarm_fire_box_1_error", 6: "alarm_fire_box_2_error"}
"""The alarm bits of datapoint 115 material published online gives an Optima 270 and 314, by bit."""

def _setpoint(certainty: str, read: int | None, write: int | None, data_type: str, scale: str = "x1+0") -> str:
    """How a setpoint candidate is described, from its read and write addresses."""
    described = [f"SetpointRegister(address={address}, obj=0)" if address is not None else "None"
                 for address in (read, write)]
    return f"{certainty} {described[0]} {described[1]} {data_type} {scale}"


OPTIMA_79250_ALARMS = {0: "alarm_external_stop", 2: "alarm_high_pressure", 3: "alarm_frost_failure",
                       4: "alarm_panel_communication", 5: "alarm_external_filter", 6: "alarm_fan_error"}
"""Datapoint 101's alarm bits but the filter's, as Genvex's Modbus document for the OPT250 controller
gives them, by bit."""

OPTIMA_250_CANDIDATES = {
    "bypass_active": "reported DatapointRegister(address=107, obj=0) None DataType.BOOL x1+0",
    **_alarm_bits(101, {7: "alarm_sensor_error"}),
    "panel_reheat_enable": _setpoint("reported", 102, 102, "DataType.BOOL"),
    "party_timer": _setpoint("reported", 106, 106, "DataType.UINT16"),
}
"""What an Optima 250 and 251 are tried with at the Test level."""

OPTIMA_270_314_PRESETS = {
    key: _setpoint("reported", address, None, "DataType.UINT16") for address, key in enumerate((
        "fan_level4_supply_preset", "fan_level4_extract_preset", "fan_level1_supply_preset",
        "fan_level2_supply_preset", "fan_level3_supply_preset", "fan_level1_extract_preset",
        "fan_level2_extract_preset", "fan_level3_extract_preset"), start=8)}
"""The fans' speeds an Optima 270 and 314 have at setpoints 8 to 15, which are only read."""

CANDIDATES: dict[str, dict[str, str]] = {
    "CTS400": {
        **{f"alarm_history_{n}{kind}": f"reported DatapointRegister(address={n + 50}, obj=0) None DataType.UINT16 x1+0"
           for n in (4, 5) for kind in ("", "_code")},
        "user_selection_1_fan_level": _setpoint("reported", 79, 79, "DataType.UINT16"),
        "user_selection_2_fan_level": _setpoint("reported", 85, 85, "DataType.UINT16"),
        "fan_level_room_temperature": "reported DatapointRegister(address=97, obj=0) None DataType.UINT16 x1+0",
        "fan_level5_supply_preset": "reported SetpointRegister(address=67, obj=0) None DataType.UINT16 x0.1+0",
        "fan_level6_supply_preset": "reported SetpointRegister(address=68, obj=0) None DataType.UINT16 x0.1+0",
    },
    "OPTIMA_270": {
        **_alarm_bits(114, OPTIMA_270_314_ALARMS_114),
        **_alarm_bits(115, {0: "alarm_frost_failure", **OPTIMA_270_314_ALARMS_115, 7: "alarm_rotor"}),
        "filter_replace_interval": _setpoint("reported", 5, 20, "DataType.UINT16"),
        "filter_stop_enable": _setpoint("reported", 18, 46, "DataType.BOOL"),
        "fan_level_timer_enable": _setpoint("reported", 4, 18, "DataType.BOOL"),
        "fan_level_timer": _setpoint("reported", 17, 44, "DataType.UINT16"),
        "control_sensor": _setpoint("reported", 19, 48, "DataType.UINT16"),
        "temp_preheat": _setpoint("reported", 20, 50, "DataType.UINT16", "x0.1-15"),
        "bypass_min_time": _setpoint("reported", 59, 128, "DataType.UINT16"),
    },
    "OPTIMA_314": {
        **_alarm_bits(114, {1: "filter_ok", **OPTIMA_270_314_ALARMS_114}),
        **_alarm_bits(115, {**OPTIMA_270_314_ALARMS_115, 8: "alarm_internal_modbus", 9: "alarm_high_pressure",
                            10: "alarm_low_pressure", 11: "alarm_flow_temperature_error",
                            12: "alarm_return_temperature_error", 13: "alarm_sensor_t10_error",
                            14: "alarm_sensor_t11_error"}),
        **OPTIMA_270_314_PRESETS,
        "filter_replace_interval": _setpoint("reported", 5, 20, "DataType.UINT16"),
    },
    "OPTIMA_250": OPTIMA_250_CANDIDATES,
    "OPTIMA_251": {
        **_alarm_bits(101, OPTIMA_79250_ALARMS),
        **OPTIMA_250_CANDIDATES,
        **_alarm_bits(16, {0: "alarm_fire_damper_1_error", 1: "alarm_fire_damper_2_error",
                           3: "alarm_fire_damper_3_error", 4: "alarm_fire_damper_4_error"}),
        **_alarm_bits(17, {7: "alarm_fire_test_error"}),
        "temp_reheat": _setpoint("reported", 36, 36, "DataType.UINT16", "x0.1+15"),
        "damper_test_hour": _setpoint("reported", 44, 44, "DataType.UINT16"),
    },
    "OPTIMA_260": {
        "temp_room": "reported DatapointRegister(address=1, obj=0) None DataType.INT16 x0.1-30",
        "reheat_enable": _setpoint("reported", 1, 1, "DataType.BOOL"),
        "preheat_enable": _setpoint("reported", 3, 3, "DataType.BOOL"),
        "temp_reheat": _setpoint("reported", 37, 37, "DataType.UINT16", "x0.1+15"),
        "demand_control": _setpoint("reported", 46, 46, "DataType.UINT16"),
        **_alarm_bits(15, {10: "bypass_active"}),
    },
    "OPTIMA_301": {
        **_alarm_bits(101, {**OPTIMA_79250_ALARMS, 7: "alarm_sensor_error"}),
        "aux_relay_r9_function": _setpoint("reported", 23, 23, "DataType.UINT16"),
        "temp_cooling_outdoor_min": _setpoint("reported", 32, 32, "DataType.UINT16"),
    },
    "OPTIMA_312": _alarm_bits(101, {**OPTIMA_79250_ALARMS, 7: "alarm_sensor_error"}),
}
"""What each variant's candidates put in place at the Test level."""


def _described(point: Point[Any]) -> str:
    return f"{point.certainty} {point.read!r} {point.write!r} {point.data_type} x{point.scale:g}{point.offset:+g}"


def _used(variant: str, level: Level) -> dict[str, str]:
    return {key: _described(point) for key, point in _resolved(variant, level).used.items()}


@pytest.mark.parametrize("level", [Level.VERIFIED, Level.DOCUMENTED])
@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_below_the_test_level_a_variant_has_the_points_it_had_before_the_candidates_that_the_level_admits(
        variant: str, level: Level) -> None:
    assert _used(variant, level) == {
        key: described for key, described in POINTS[variant].items() if level.admits(Certainty(described.split()[0]))}


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_at_the_test_level_a_variant_has_every_point_it_had_with_its_candidates_in_place(variant: str) -> None:
    assert _used(variant, Level.TEST) == {**POINTS[variant], **CANDIDATES.get(variant, {})}


def test_the_candidates_are_those_read_on_no_unit_and_each_replaces_what_it_was_built_to() -> None:
    found = {variant: {key: point.candidate.replaces for key, point in _resolved(variant, Level.TEST).used.items()
                       if point.candidate is not None} for variant in VARIANTS}
    assert {variant: candidates for variant, candidates in found.items() if candidates} == {
        variant: {key: PointKey.BYPASS_ACTIVE if key == "bypass_active" else None
                  for key in candidates} for variant, candidates in CANDIDATES.items()}


async def test_at_the_test_level_an_optima_260s_bypass_is_open_by_bit_10_of_datapoint_15() -> None:
    """Genvex's workbook: bit 10 of the OPT 260's status word is "Bypass ON/OFF"; datapoint 11 is
    the bypass's opening, 0-100."""
    async for client, _ in _client(VARIANTS["OPTIMA_260"][1], {11: 63, 15: 0}, {}, Level.TEST):
        assert _value(client, PointKey.BYPASS_ACTIVE) is False
        assert _value(client, PointKey.BYPASS_POSITION) == 63
    async for client, _ in _client(VARIANTS["OPTIMA_260"][1], {11: 63, 15: 0}, {}):
        assert _value(client, PointKey.BYPASS_ACTIVE) is True


@pytest.mark.parametrize("variant", ["OPTIMA_250", "OPTIMA_251"])
async def test_at_the_test_level_an_optima_250s_bypass_is_open_by_its_on_off_datapoint_107(variant: str) -> None:
    """Genvex's workbook and its Modbus document for the OPT250 controller: 3x0107 "Bypass ON/OFF";
    3x0104 is the bypass's opening, 0-100 %."""
    async for client, _ in _client(VARIANTS[variant][1], {104: 63, 107: 0}, {}, Level.TEST):
        assert _value(client, PointKey.BYPASS_ACTIVE) is False
        assert _value(client, PointKey.BYPASS_POSITION) == 63
    async for client, _ in _client(VARIANTS[variant][1], {104: 63, 107: 0}, {}):
        assert _value(client, PointKey.BYPASS_ACTIVE) is True


async def test_an_optima_301_reads_and_writes_its_preheat_at_setpoint_16() -> None:
    """Genvex's workbook: 4x0016 "20) Preheat (on/off)"."""
    async for client, simulated in _client(VARIANTS["OPTIMA_301"][1], {}, {16: 1}):
        assert _value(client, PointKey.PREHEAT_ENABLE) is True
        assert await client.write(PointKey.PREHEAT_ENABLE, False) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 16, 0),)]


async def test_an_optima_301_reads_and_writes_its_minimum_air_volume_at_setpoint_20() -> None:
    """Genvex's workbook: 4x0020 "24) Min air volume (%)", 0-100."""
    async for client, simulated in _client(VARIANTS["OPTIMA_301"][1], {}, {20: 30}):
        assert _value(client, PointKey.MIN_AIR_VOLUME) == 30
        assert client.points[PointKey.MIN_AIR_VOLUME].limits == Limits(0, 100, step=1)
        assert await client.write(PointKey.MIN_AIR_VOLUME, 40) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 20, 40),)]


async def test_at_the_test_level_an_optima_270_reads_its_filter_timer_in_months_at_setpoint_5() -> None:
    """The user manual's EF2 "Filter timer", 0-12 months; an Optima 270 read 3 while its panel
    showed 3 months (HairingX/nilan_connect#31)."""
    async for client, simulated in _client(VARIANTS["OPTIMA_270"][1], {}, {5: 3}, Level.TEST):
        assert _value(client, PointKey.FILTER_REPLACE_INTERVAL) == 3
        point = client.points[PointKey.FILTER_REPLACE_INTERVAL]
        assert (point.unit, point.limits) == (Unit.MONTHS, Limits(0, 12, step=1))
        assert await client.write(PointKey.FILTER_REPLACE_INTERVAL, 6) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 20, 6),)]


async def test_at_the_test_level_an_optima_270_reads_its_filter_stop_at_setpoint_18_and_writes_it_at_46() -> None:
    """The user manual's EF3 "Filter/stop"; an Optima 270 read 0 while its panel showed Off
    (HairingX/nilan_connect#31)."""
    async for client, simulated in _client(VARIANTS["OPTIMA_270"][1], {}, {18: 0}, Level.TEST):
        assert _value(client, PointKey.FILTER_STOP_ENABLE) is False
        assert await client.write(PointKey.FILTER_STOP_ENABLE, True) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 46, 1),)]


async def test_below_the_test_level_an_optima_270_has_neither_a_filter_timer_nor_a_filter_stop() -> None:
    async for client, _ in _client(VARIANTS["OPTIMA_270"][1], {}, {5: 3, 18: 0}):
        assert not client.has(PointKey.FILTER_REPLACE_INTERVAL) and not client.has(PointKey.FILTER_STOP_ENABLE)


async def test_at_the_test_level_an_optima_270_reads_the_alarm_bits_material_published_online_gives() -> None:
    async for client, _ in _client(VARIANTS["OPTIMA_270"][1], {114: 1 << 2 | 1 << 15, 115: 1 | 1 << 7}, {},
                                   Level.TEST):
        assert _value(client, PointKey.FILTER_OK) is True
        assert _value(client, PointKey.ALARM_EXTERNAL_STOP) is True
        assert _value(client, PointKey.ALARM_SENSOR_T1_ERROR) is False
        assert _value(client, PointKey.ALARM_EXTRACT_FAN_ERROR) is True
        assert _value(client, PointKey.ALARM_FROST_FAILURE) is True
        assert _value(client, PointKey.ALARM_FIRE_DAMPER_1_ERROR) is False
        assert _value(client, PointKey.ALARM_ROTOR) is True


@pytest.mark.parametrize(("variant", "certainty"), [
    ("OPTIMA_250", Certainty.REPORTED), ("OPTIMA_251", None), ("OPTIMA_301", None), ("OPTIMA_312", None)])
def test_only_an_optima_250s_alarm_bits_0_to_6_are_documented_and_bit_7_nowhere(
        variant: str, certainty: Certainty | None) -> None:
    """Genvex's Modbus document for the OPT250 controller names bits 0 to 6 of datapoint 101 and
    leaves bit 7 unnamed; it says nothing of the other controllers."""
    bits = {point.key: point.certainty for point in _resolved(variant).used.values()
            if point.read == DatapointRegister(101) and point.data_type.bit_index is not None}
    assert bits == {PointKey.FILTER_OK: Certainty.REPORTED, **(
        {} if certainty is None else {key: certainty for key in (
            PointKey.ALARM_EXTERNAL_STOP, PointKey.ALARM_HIGH_PRESSURE, PointKey.ALARM_FROST_FAILURE,
            PointKey.ALARM_PANEL_COMMUNICATION, PointKey.ALARM_EXTERNAL_FILTER, PointKey.ALARM_FAN_ERROR)})}
    assert PointKey.ALARM_SENSOR_ERROR in _resolved(variant, Level.TEST).used


@pytest.mark.parametrize(("variant", "address"), [
    ("OPTIMA_250", 24), ("OPTIMA_251", 24), ("OPTIMA_301", 24), ("OPTIMA_312", 24), ("OPTIMA_260", 25)])
async def test_an_optimas_system_stop_off_is_the_panels_on_off_button_locked(variant: str, address: int) -> None:
    """The user manuals' "system stop": "If the set point is OFF, the system cannot be turned off"."""
    async for client, simulated in _client(VARIANTS[variant][1], {}, {address: 0}):
        assert _value(client, PointKey.PANEL_LOCK_ON_OFF) is True
        assert await client.write(PointKey.PANEL_LOCK_ON_OFF, False) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, address, 1),)]


@pytest.mark.parametrize(("variant", "address", "raw", "sensor"), [
    ("OPTIMA_250", 15, 0, ControlSensor.USER_PANEL), ("OPTIMA_251", 15, 1, ControlSensor.INLET),
    ("OPTIMA_301", 15, 2, ControlSensor.EXHAUST), ("OPTIMA_260", 16, 2, ControlSensor.EXHAUST)])
async def test_an_optimas_regulation_method_is_the_sensor_it_controls_by(
        variant: str, address: int, raw: int, sensor: ControlSensor) -> None:
    """Genvex's workbook: "19) Regform (0=Rum,1=indbl, 2=udsug)"; the user manuals: T2 the room, T1
    the supply air, T7 the extract air."""
    async for client, _ in _client(VARIANTS[variant][1], {}, {address: raw}):
        assert _value(client, PointKey.CONTROL_SENSOR) is sensor


def test_an_optima_260s_regulation_method_is_never_the_room() -> None:
    """The Optima 260's user manual, item 19: "0. kan ikke benyttes"."""
    assert _point("OPTIMA_260", PointKey.CONTROL_SENSOR).states == (ControlSensor.INLET, ControlSensor.EXHAUST)


@pytest.mark.parametrize(("variant", "key", "address", "raw", "expected"), [
    ("OPTIMA_250", PointKey.TEMP_ROOM_PANEL_OFFSET, 12, 20, -3.0),
    ("OPTIMA_250", PointKey.TEMP_PREHEAT, 16, 120, -3.0),
    ("OPTIMA_260", PointKey.TEMP_PREHEAT, 17, 250, 10.0),
    ("OPTIMA_250", PointKey.TEMP_FROST_PROTECTION_THRESHOLD, 22, 50, 5.0),
    ("OPTIMA_301", PointKey.TEMP_COMPRESSOR_HYSTERESIS, 26, 4, 0.4),
    ("OPTIMA_312", PointKey.TEMP_SUPPLY_REDUCTION, 30, 50, -10.0),
    ("OPTIMA_312", PointKey.TEMP_HOTWATER_BOOST, 15, 500, 50.0),
    ("OPTIMA_251", PointKey.TEMP_REHEAT, 36, 50, 20.0),
], ids=["t2-adjustment", "preheat-250", "preheat-260", "frost-protection", "compressor", "supply-reduction",
        "immersion-heater", "reheat-251"])
async def test_an_optimas_setting_is_read_at_the_workbooks_offset_and_resolution(
        variant: str, key: Any, address: int, raw: int, expected: float) -> None:
    """Genvex's workbook gives each setting's register range, offset and resolution."""
    async for client, _ in _client(VARIANTS[variant][1], {}, {address: raw}, Level.TEST):
        assert _value(client, key) == pytest.approx(expected)


async def test_an_optima_250s_humidity_fan_correction_is_0_to_200_for_minus_to_plus_100_percent() -> None:
    """Genvex's workbook: 3x0106 "Humidity FAN control +/-", "0=-100%, 200=100%"."""
    async for client, _ in _client(VARIANTS["OPTIMA_250"][1], {106: 85}, {}):
        assert _value(client, PointKey.HUMIDITY_FAN_CORRECTION) == pytest.approx(-15)


@pytest.mark.parametrize(("variant", "address", "raw", "function"), [
    ("OPTIMA_250", 23, 3, AuxRelayFunction.FILTER_ALARM), ("OPTIMA_260", 24, 5, AuxRelayFunction.EARTH_HEAT_EXCHANGER),
    ("OPTIMA_312", 23, 1, AuxRelayFunction.RUNNING)])
async def test_an_optimas_relay_r9_is_switched_on_for_the_function_its_help_function_names(
        variant: str, address: int, raw: int, function: AuxRelayFunction) -> None:
    async for client, _ in _client(VARIANTS[variant][1], {}, {address: raw}):
        assert _value(client, PointKey.AUX_RELAY_R9_FUNCTION) is function


@pytest.mark.parametrize(("raw", "function"), [
    (0, AuxRelayFunction.SOLAR_PUMP_STOP_60), (1, AuxRelayFunction.HEAT_DEMAND), (2, AuxRelayFunction.RUNNING),
    (3, AuxRelayFunction.SOLAR_PUMP_STOP_52)])
async def test_an_optima_312s_relay_r8_is_numbered_as_its_user_manuals_item_36(
        raw: int, function: AuxRelayFunction) -> None:
    async for client, simulated in _client(VARIANTS["OPTIMA_312"][1], {}, {32: raw}):
        assert _value(client, PointKey.AUX_RELAY_R8_FUNCTION) is function
        assert await client.write(PointKey.AUX_RELAY_R8_FUNCTION, AuxRelayFunction.RUNNING) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)][-1:] == [((0, 32, 2),)]


@pytest.mark.parametrize(("raw", "mode", "priority"), [
    (0, MinAirVolumeMode.OFF, CompressorPriority.HOT_WATER), (3, MinAirVolumeMode.AUTO, CompressorPriority.INLET_AIR)])
async def test_an_optima_312s_minimum_air_mode_and_priority_are_its_user_manuals_items_40_and_21(
        raw: int, mode: MinAirVolumeMode, priority: CompressorPriority) -> None:
    """Item 21, "Heating air": OFF gives domestic water heating priority before room heating."""
    async for client, _ in _client(VARIANTS["OPTIMA_312"][1], {}, {36: raw, 17: min(raw, 1)}):
        assert _value(client, PointKey.MIN_AIR_VOLUME_MODE) is mode
        assert _value(client, PointKey.COMPRESSOR_PRIORITY) is priority


@pytest.mark.parametrize(("bits", "filter_ok"), [(1 << 3, False), (0b0111_0111, True)])
async def test_an_optima_260s_filter_alarm_is_bit_3_of_datapoint_15(bits: int, filter_ok: bool) -> None:
    """Genvex's workbook: 3x0015 "Digital (Look at Alarmbit page)", whose bit 3 for the OPT 260 is
    "Filter fejl"."""
    async for client, _ in _client(VARIANTS["OPTIMA_260"][1], {15: bits}, {}):
        assert _value(client, PointKey.FILTER_OK) is filter_ok


async def test_an_optima_260s_status_bits_are_its_relays_and_inputs() -> None:
    async for client, _ in _client(VARIANTS["OPTIMA_260"][1], {15: 1 << 12 | 1 << 14 | 1 << 6}, {}):
        assert _value(client, PointKey.RUNNING) is True
        assert _value(client, PointKey.PREHEAT_ACTIVE) is True
        assert _value(client, PointKey.HYGROSTAT_ACTIVE) is True
        assert _value(client, PointKey.REHEAT_ACTIVE) is False
        assert _value(client, PointKey.AUX_RELAY_R9_ACTIVE) is False


async def test_an_optima_251_starts_its_fire_damper_test_by_writing_1_to_setpoint_42() -> None:
    """The Optima 251's user manual, item 46: "1 = fire test now"."""
    async for client, simulated in _client(VARIANTS["OPTIMA_251"][1], {}, {}):
        assert await client.write(PointKey.FIRE_DAMPER_TEST_START, True) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 42, 1),)]


def test_an_optima_251s_fire_test_day_is_monday_to_sunday_and_never_off() -> None:
    """The user manual's item 47: "1 = Monday ... 7 = Sunday"."""
    assert _point("OPTIMA_251", PointKey.DAMPER_TEST_DAY).states == tuple(Weekday)[1:]


@pytest.mark.parametrize(("variant", "certainty"), [("OPTIMA_270", Certainty.REPORTED), ("OPTIMA_314", None)])
async def test_an_optima_270s_and_314s_fan_presets_are_setpoints_8_to_15_and_only_read(
        variant: str, certainty: Certainty | None) -> None:
    """Material published online read them; the gateway does not take writes to them."""
    async for client, _ in _client(VARIANTS[variant][1], {}, {8: 100, 10: 30, 15: 75}, Level.TEST):
        assert _value(client, PointKey.FAN_LEVEL4_SUPPLY_PRESET) == 100
        assert _value(client, PointKey.FAN_LEVEL1_SUPPLY_PRESET) == 30
        assert _value(client, PointKey.FAN_LEVEL3_EXTRACT_PRESET) == 75
        with pytest.raises(ValueError, match="cannot be written"):
            await client.write(PointKey.FAN_LEVEL1_SUPPLY_PRESET, 40)
    assert (PointKey.FAN_LEVEL1_SUPPLY_PRESET in _resolved(variant).used) is (certainty is not None)


async def test_at_the_test_level_an_optima_314_reads_its_filter_timer_at_setpoint_5_and_writes_it_at_20() -> None:
    """The user manual's EF2 "Filter timer", 0-12 months, at the Optima 270's setpoint."""
    async for client, simulated in _client(VARIANTS["OPTIMA_314"][1], {}, {5: 3}, Level.TEST):
        assert _value(client, PointKey.FILTER_REPLACE_INTERVAL) == 3
        assert await client.write(PointKey.FILTER_REPLACE_INTERVAL, 6) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 20, 6),)]


async def test_at_the_test_level_an_optima_270_reads_its_rtu_registers_and_writes_them_where_it_takes_writes() -> None:
    """Holding register n of the controller is setpoint n, written at 2n + 10."""
    async for client, simulated in _client(VARIANTS["OPTIMA_270"][1], {}, {19: 1, 20: 180, 59: 5}, Level.TEST):
        assert _value(client, PointKey.CONTROL_SENSOR) is ControlSensor.INLET
        assert _value(client, PointKey.TEMP_PREHEAT) == pytest.approx(3.0)
        assert await client.write(PointKey.CONTROL_SENSOR, ControlSensor.EXHAUST) is True
        assert await client.write(PointKey.BYPASS_MIN_TIME, 10) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 48, 2),), ((0, 128, 10),)]


def test_an_inverted_switch_reads_and_writes_its_setpoint_the_other_way_round() -> None:
    point = switch(PointKey.PANEL_LOCK_ON_OFF, 24, inverted=True)
    assert point.transform is not None
    assert (point.transform.read(0), point.transform.write(1)) == (1, 0)


# =================================================================== through a simulated gateway


async def _client(identity: Mapping[str, Any], datapoints: dict[int, int], setpoints: dict[int, int],
                  level: Level = Level.DOCUMENTED) -> AsyncGenerator[tuple[Client, SimulatedMicroNabtoDevice], None]:
    simulated = SimulatedMicroNabtoDevice(
        emails=frozenset({EMAIL}), identity={**HANDSHAKE_ZEROS, **identity},
        datapoint_registers={(0, a): v for a, v in datapoints.items()},
        setpoint_registers={(0, a): v for a, v in setpoints.items()})
    async with simulated:
        client = client_for(simulated, email=EMAIL, timeout=0.2, retries=1, level=level)
        await client.connect()
        try:
            yield client, simulated
        finally:
            await client.disconnect()


def _value(client: Client, key: Any) -> object:
    current = client.value(key)
    return None if current is None else current.value


@pytest.mark.parametrize("variant", sorted(VARIANTS))
async def test_every_point_a_client_has_is_as_certain_as_its_model_gives_it(variant: str) -> None:
    every_register = {address: 0 for address in range(300)}
    async for client, _ in _client(VARIANTS[variant][1], every_register, every_register):
        assert client.points
        model = {point.key: point.certainty for point in _points(variant)}
        assert {key: point.certainty for key, point in client.points.items()} == {
            key: model[key] for key in client.points}


async def test_an_optima_reads_its_offset_temperatures_and_writes_where_it_takes_writes() -> None:
    async for client, simulated in _client(VARIANTS["OPTIMA_270"][1], {20: 500}, {1: 110}):
        assert _value(client, PointKey.TEMP_SUPPLY) == pytest.approx(20.0)
        assert _value(client, PointKey.TEMP_TARGET) == pytest.approx(21.0)
        assert await client.write(PointKey.TEMP_TARGET, 22.0) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 12, 120),)]


async def test_a_write_an_optima_270s_gateway_answers_0x01_is_taken_and_not_sent_again() -> None:
    """An Optima 270's gateway answered 0x01 to every write it took."""
    async for client, simulated in _client(VARIANTS["OPTIMA_270"][1], {}, {1: 110}):
        simulated.write_taken = frozenset({1})
        simulated.write_statuses = [1]
        assert await client.write(PointKey.TEMP_TARGET, 22.0) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 12, 120),)]


async def test_a_write_an_optima_314s_gateway_answers_0x01_is_taken_and_not_sent_again() -> None:
    async for client, simulated in _client(VARIANTS["OPTIMA_314"][1], {}, {1: 110}):
        simulated.write_taken = frozenset({1})
        simulated.write_statuses = [1]
        assert await client.write(PointKey.TEMP_TARGET, 22.0) is True
        assert len(simulated.received(SETPOINT_WRITE)) == 1


@pytest.mark.parametrize(("variant", "address"), [("OPTIMA_301", 104), ("OPTIMA_312", 104), ("OPTIMA_260", 11)])
async def test_an_optimas_bypass_opening_is_read_in_percent_beside_whether_it_is_open(
        variant: str, address: int) -> None:
    """Genvex's workbook gives the register as the bypass's opening, 0-100 %."""
    async for client, _ in _client(VARIANTS[variant][1], {address: 63}, {}):
        assert _value(client, PointKey.BYPASS_POSITION) == 63
        assert _value(client, PointKey.BYPASS_ACTIVE) is True
    assert _point(variant, PointKey.BYPASS_POSITION).unit is Unit.PERCENT


@pytest.mark.parametrize(("slave_model", "address"), [(13, 34), (3, 41)])
async def test_a_cts602_reads_its_extract_air_where_its_variant_has_it(slave_model: int, address: int) -> None:
    async for client, _ in _client(_cts602(slave_model), {address: 2150}, {}):
        assert _value(client, PointKey.TEMP_EXTRACT) == pytest.approx(21.5)


async def test_a_cts602_lights_supply_air_is_read_after_its_heater() -> None:
    """By its group, gateway 37 is IR 207 Input.T7_Inlet, "Inlet temperature (after heater)"; the
    Light's manual lists no T2."""
    async for client, _ in _client(VARIANTS["CTS602_LIGHT"][1], {37: 2150}, {}):
        assert _value(client, PointKey.TEMP_SUPPLY_AFTER_HEATER) == pytest.approx(21.5)
        assert not client.has(PointKey.TEMP_SUPPLY)


async def test_an_inferred_alarm_status_is_the_bit_the_manual_names_for_an_active_alarm() -> None:
    async for client, _ in _client(VARIANTS["CTS602_LIGHT"][1], {63: 0x80}, {}, Level.TEST):
        assert _value(client, PointKey.ALARM_STATUS) is True


async def test_an_inferred_alarms_time_is_its_dos_date_and_time() -> None:
    date_word, time_word = (46 << 9) | (9 << 5) | 29, (13 << 11) | (37 << 5) | 21
    async for client, _ in _client(VARIANTS["CTS602/0"][1], {66: date_word, 67: time_word}, {}, Level.TEST):
        assert _value(client, PointKey.ALARM_1_TIME) == datetime(2026, 9, 29, 13, 37, 42)


# =============================================================================== shared states


def test_the_same_alarm_is_one_state_whichever_code_a_controller_gives_it() -> None:
    """A CTS400 calls its filter alarm 1, a CTS602 19; to a CTS602, 1 is a hardware fault."""
    cts400_alarm = _point("CTS400", PointKey.INFO_HISTORY_1)
    assert cts400_alarm.codes is not None and cts400_alarm.codes[1] is Alarm.CHANGE_FILTER
    cts602_alarm = _point("CTS602/0", PointKey.ALARM_1)
    assert cts602_alarm.codes is not None
    assert cts602_alarm.codes[19] is Alarm.CHANGE_FILTER and cts602_alarm.codes[1] is Alarm.HARDWARE


async def test_an_alarm_code_stays_the_code_and_its_alarm_is_a_key_of_its_own() -> None:
    async for client, _ in _client(VARIANTS["CTS602/0"][1], {65: 19}, {}):
        assert _value(client, PointKey.ALARM_1_CODE) == 19
        assert _value(client, PointKey.ALARM_1) is Alarm.CHANGE_FILTER


async def test_an_optimas_alarm_bits_are_alarms_of_their_own_with_the_filter_as_filter_ok() -> None:
    async for client, _ in _client(VARIANTS["OPTIMA_270"][1], {114: 0b110, 115: 1 << 7}, {}, Level.TEST):
        assert _value(client, PointKey.FILTER_OK) is False
        assert _value(client, PointKey.ALARM_EXTERNAL_STOP) is True
        assert _value(client, PointKey.ALARM_ROTOR) is True
        assert _value(client, PointKey.ALARM_SENSOR_T1_ERROR) is False


def test_the_state_code_names_only_the_control_states_of_the_manual() -> None:
    state = _point("CTS602/0", PointKey.OPERATION_STATE)
    assert state.states[-1] is OperationState.HEATING_HOT_WATER and len(state.states) == 18


async def test_a_heat_pump_states_code_is_kept_beside_the_state_it_means() -> None:
    """Codes 6 and 10 both mean the heat pump has stopped; only the code tells them apart."""
    async for client, _ in _client(VARIANTS["CTS602/44"][1], {198: 10}, {}):
        assert _value(client, PointKey.HEAT_PUMP_STATE_CODE) == 10
        assert _value(client, PointKey.HEAT_PUMP_STATE) is OperationState.HEAT_PUMP_STOP


def test_heat_pump_states_that_share_a_text_are_one_state() -> None:
    heat_pump = _point("CTS602/44", PointKey.HEAT_PUMP_STATE)
    assert heat_pump.codes is not None
    assert heat_pump.codes[6] is heat_pump.codes[10] is OperationState.HEAT_PUMP_STOP


async def test_a_cts602s_electric_hot_water_supplement_is_a_switch() -> None:
    """HR 1704 HotWater.HeatType: "Use of electricity supplement: 0=OFF, 1=El"."""
    async for client, simulated in _client(VARIANTS["CTS602/9"][1], {}, {193: 1}, Level.TEST):
        assert _value(client, PointKey.HOTWATER_HEATER_ENABLE) is True
        assert await client.write(PointKey.HOTWATER_HEATER_ENABLE, False) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 193, 0),)]


async def test_a_weekday_is_numbered_as_the_manual_numbers_it() -> None:
    """HotWater.LegioType: "0=OFF, 1=Mandag, ..., 7=sondag"."""
    async for client, simulated in _client(VARIANTS["CTS602/9"][1], {}, {194: 1}, Level.TEST):
        assert _value(client, PointKey.ANTILEGIONELLA_DAY) is Weekday.MONDAY
        assert await client.write(PointKey.ANTILEGIONELLA_DAY, Weekday.SUNDAY) is True
        assert [c.items for c in simulated.received(SETPOINT_WRITE)] == [((0, 194, 7),)]
