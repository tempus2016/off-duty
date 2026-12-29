"""Asking an administrator to wake a device: who may ask, who gets it, and that nobody else can say yes."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant import components
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY, GROUP_ID_USER
from homeassistant.auth.models import User
from homeassistant.components.notify import BaseNotificationService
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.asking import ALL_HOUR, EACH_HOUR, asking, owners, plain_name
from custom_components.off_duty.buttons import EVENT
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_readers import _connect

DAD, MUM, KID_PHONE = "notify.mobile_app_dad", "notify.mobile_app_mum", "notify.mobile_app_kid"
FAMILY = "notify.family"
WHILE, RULE, NO = "30 minutes", "Until its rule changes", "No"


@pytest.fixture(autouse=True)
def somebody_owns_the_house(hass_owner_user: User) -> None:
    """Or the first user a test makes would be the owner, who is an administrator whatever the groups say."""


class House:
    """A games console and a radio that are off duty, a freezer that must stay on, and a family with phones."""

    def __init__(self, hass: HomeAssistant, clock: FrozenDateTimeFactory, ws: Any) -> None:
        self.hass, self.clock, self.ws = hass, clock, ws
        self.sent: dict[str, list[dict[str, Any]]] = {}

    async def build(self, notify: tuple[str, ...] = (DAD, MUM, KID_PHONE, FAMILY), **options: Any) -> House:
        hass = self.hass
        install_fake(hass)
        self.sam = await self.user("Sam")
        self.dad = await self.user("Dad", GROUP_ID_ADMIN)
        self.mum = await self.user("Mum", GROUP_ID_ADMIN)
        hass.data["mobile_app"] = {"notify": SimpleNamespace(registered_targets={}), "config_entries": {}}
        for place, owner in ((DAD, self.dad), (MUM, self.mum), (KID_PHONE, self.sam)):
            self.phone(place, owner.id)
        for place in (DAD, MUM, KID_PHONE, FAMILY):
            self.sent[place] = []
            hass.services.async_register("notify", place.removeprefix("notify."), self._records(place))
        names = ["console", "radio", "freezer"]
        for name in names:
            await add_fake_entry(hass, [name])
        self.console, self.radio, self.freezer = (device_id(hass, name) for name in names)
        rules = {
            self.console: {"rule": "manual"},
            self.radio: {"rule": "manual"},
            self.freezer: {"rule": "must_stay_on"},
        }
        options = {"admins_control": True, "ask_to_wake": True, **options}
        self.od = await add_off_duty(hass, rules, notify=list(notify), **options)
        await self.manager.async_set([self.console, self.radio], None, False)
        await evaluate(hass, self.od)
        return self

    def _records(self, place: str) -> Any:
        async def record(call: ServiceCall) -> None:
            self.sent[place].append(dict(call.data))

        return record

    def phone(self, place: str, owner: Any) -> None:
        """As `mobile_app` keeps it: the action, the webhook behind it, and who registered that."""
        data, webhook = self.hass.data["mobile_app"], f"hook {place}"
        data["notify"].registered_targets[place.removeprefix("notify.")] = webhook
        data["config_entries"][webhook] = SimpleNamespace(data={"user_id": owner})

    async def user(self, name: str, group: str = GROUP_ID_USER) -> User:
        return await self.hass.auth.async_create_user(name, group_ids=[group])

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def requests(self) -> Any:
        return asking(self.hass).open

    def off(self, device: str | None = None) -> bool:
        return self.manager.devices[device or self.console].off_duty

    async def call(self, user: User, command: str, **data: Any) -> dict[str, Any]:
        client = await _connect(self.hass, self.ws, user)
        await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
        answer = await client.receive_json()
        await self.hass.async_block_till_done()
        await client.close()
        return answer

    async def ask(self, user: User | None = None, device: str | None = None) -> str:
        """Ask. "" when that worked, or the code of the error."""
        answer = await self.call(user or self.sam, "ask", device_id=device or self.console)
        return "" if answer["success"] else answer["error"]["code"]

    def under(self, place: str) -> dict[str, str]:
        """The buttons under the last message on a phone: what each sends back, by its text."""
        return {action["title"]: action["action"] for action in self.sent[place][-1]["data"].get("actions", [])}

    async def press(self, text: Any, user: User | None) -> None:
        self.hass.bus.async_fire(EVENT, {"action": text}, context=Context(user_id=user.id) if user else Context())
        await self.hass.async_block_till_done()

    async def wait(self, minutes: float) -> None:
        self.clock.tick(timedelta(minutes=minutes))
        await evaluate(self.hass, self.od)

    def log(self, action: str) -> list[str]:
        return [line["reason"] for line in self.manager.log if line["action"] == action]

    def shown(self, user: User) -> dict[str, Any]:
        return asking(self.hass).shown_to(user)


@pytest.fixture
def home(hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_ws_client: Any) -> House:
    freezer.move_to("2026-12-29T14:00:00+00:00")
    return House(hass, freezer, hass_ws_client)


# ---------------------------------------------------------------------- a request and its answers


async def test_a_request_goes_to_the_phones_of_administrators_only(home: House) -> None:
    await home.build()
    assert await home.ask() == ""
    assert home.sent[KID_PHONE] == home.sent[FAMILY] == []
    for place in (DAD, MUM):
        (message,) = home.sent[place]
        assert message["title"] == "Sam asks: wake Console"
        assert message["data"]["tag"] == f"off_duty_ask_{home.console}"
        assert list(home.under(place)) == [WHILE, RULE, NO]
        # Not from a locked phone on the table.
        assert all(action["authenticationRequired"] for action in message["data"]["actions"])
    assert home.off(), "asking alone does nothing"
    assert home.log("wake_asked") == ["Asked by Sam"]


@pytest.mark.parametrize(("button", "minutes"), [(WHILE, 30), (RULE, None)])
async def test_yes(home: House, button: str, minutes: int | None) -> None:
    await home.build()
    await home.ask()
    await home.press(home.under(DAD)[button], home.dad)
    state = home.manager.devices[home.console]
    assert not state.off_duty and state.woken
    assert (state.woken_until is not None) is (minutes is not None)
    assert home.off(home.radio) and not home.requests
    assert home.log("wake_allowed") == ["Answered by Dad"]
    # In the place of the request, without buttons, on every phone that got it.
    said = "for 30 minutes" if minutes else "until its rule changes"
    for place in (DAD, MUM):
        assert home.sent[place][-1]["title"] == "Answered: wake Console"
        assert home.sent[place][-1]["message"] == f"Dad said yes, {said}."
        assert home.under(place) == {} and len(home.sent[place]) == 2
    if minutes:
        await home.wait(31)
        assert home.off(), "off duty again, as it was"


async def test_no(home: House) -> None:
    await home.build()
    await home.ask()
    assert home.shown(home.sam)["devices"][home.console]["state"] == "waiting"
    await home.press(home.under(MUM)[NO], home.mum)
    assert home.off() and not home.requests
    assert home.sent[DAD][-1]["message"] == "Mum said no."
    assert home.shown(home.sam)["devices"][home.console]["state"] == "no"
    assert home.log("wake_refused") == ["Answered by Mum"]
    # Forgotten after an hour.
    await home.wait(61)
    assert home.shown(home.sam) == {"ask": True, "devices": {}}


async def test_the_first_answer_counts(home: House) -> None:
    await home.build()
    await home.ask()
    dad, mum = home.under(DAD), home.under(MUM)
    await home.press(mum[NO], home.mum)
    for text, user in ((dad[WHILE], home.dad), (dad[RULE], home.dad), (mum[NO], home.mum), (mum[WHILE], home.mum)):
        await home.press(text, user)
    assert home.off()
    assert home.log("wake_allowed") == [] and len(home.log("wake_refused")) == 1
    # Nor do they answer the next request.
    assert await home.ask() == ""
    await home.press(dad[WHILE], home.dad)
    assert home.off() and home.console in home.requests


async def test_two_presses_at_the_same_moment(home: House) -> None:
    await home.build()
    await home.ask()
    for text, user in ((home.under(DAD)[NO], home.dad), (home.under(MUM)[RULE], home.mum)):
        home.hass.bus.async_fire(EVENT, {"action": text}, context=Context(user_id=user.id))
    await home.hass.async_block_till_done()
    assert home.off() and len(home.log("wake_refused")) == 1 and home.log("wake_allowed") == []


async def test_the_wake_takes_the_usual_way(home: House, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the start order, the switch and the scripts of a wake: it is the same function."""
    await home.build()
    await home.ask()
    woken: list[Any] = []

    async def wake(self: Any, devices: list[str], until: Any = None, person: bool = False) -> None:
        woken.append((devices, until, person))

    monkeypatch.setattr("custom_components.off_duty.manager.OffDutyManager.async_wake", wake)
    await home.press(home.under(DAD)[RULE], home.dad)
    assert woken == [([home.console], None, True)]


# ---------------------------------------------------------------------- getting round a press


async def test_a_text_nobody_made(home: House) -> None:
    await home.build()
    await home.ask()
    real = home.under(DAD)[WHILE]
    for text in ("OFF_DUTY_" + "0" * 32, real[:-3], real.rsplit("_", 1)[0], real + "9", real + "_0", real + "x", 7):
        await home.press(text, home.dad)
    for number in ("", "-1", "2", "99999999999999999999", "٠x", "²"):
        await home.press(f"{real.rsplit('_', 1)[0]}_{number}", home.dad)
    assert home.off() and home.console in home.requests
    await home.press(real, home.dad)
    assert not home.off()


async def test_a_press_by_somebody_else(home: House) -> None:
    """The text of the button is known to somebody it was not sent to: it does nothing, and still works for Dad."""
    await home.build()
    await home.ask()
    text = home.under(DAD)[WHILE]
    # Whoever asked, an automation or a made up event without a user, a user who is not there, another administrator.
    for user in (home.sam, None, SimpleNamespace(id="gone"), home.mum):
        await home.press(text, user)
        assert home.off() and home.console in home.requests
    await home.press(text, home.dad)
    assert not home.off()


async def test_an_administrator_who_is_one_no_more(home: House) -> None:
    await home.build()
    await home.ask()
    text = home.under(DAD)[WHILE]
    await home.hass.auth.async_update_user(home.dad, group_ids=[GROUP_ID_USER])
    await home.press(text, home.dad)
    assert home.off()
    await home.hass.auth.async_update_user(home.dad, group_ids=[GROUP_ID_ADMIN], is_active=False)
    await home.press(text, home.dad)
    assert home.off() and home.console in home.requests
    # What Mum says is not told on his phone: the request is only taken away there.
    await home.press(home.under(MUM)[RULE], home.mum)
    assert not home.off()
    assert home.sent[DAD][-1]["message"] == "clear_notification"
    assert home.sent[MUM][-1]["message"] == "Mum said yes, until its rule changes."


async def test_a_phone_that_got_another_owner(home: House) -> None:
    await home.build()
    await home.ask()
    text = home.under(DAD)[WHILE]
    home.phone(DAD, home.sam.id)
    await home.press(text, home.dad)
    await home.press(text, home.sam)
    assert home.off()


async def test_whoever_asked_may_not_ask_any_more(home: House) -> None:
    await home.build()
    await home.ask()
    await home.hass.auth.async_deactivate_user(home.sam)
    await home.press(home.under(DAD)[WHILE], home.dad)
    assert home.off()


async def test_the_time_is_over(home: House) -> None:
    await home.build()
    await home.ask()
    text = home.under(DAD)[WHILE]
    # Before the pass that ends it: the time is looked at again at the press.
    home.clock.tick(timedelta(minutes=60))
    await home.press(text, home.dad)
    assert home.off()
    await home.wait(0)
    assert not home.requests
    assert home.shown(home.sam)["devices"][home.console]["state"] == "late"
    assert home.log("wake_unanswered") == ["Nobody answered"]
    for place in (DAD, MUM):
        assert home.sent[place][-1] == {
            "message": "clear_notification",
            "data": {"tag": f"off_duty_ask_{home.console}"},
        }
    await home.press(text, home.dad)
    assert home.off()


async def test_a_clock_that_was_set_back_ends_it(home: House) -> None:
    await home.build()
    await home.ask()
    home.clock.move_to("2026-12-29T09:00:00+00:00")
    await evaluate(home.hass, home.od)
    assert not home.requests


@pytest.mark.parametrize("rule", [None, {"rule": "must_stay_on"}])
async def test_the_rule_is_gone_or_another_one(home: House, rule: dict[str, Any] | None) -> None:
    await home.build()
    await home.ask()
    text = home.under(DAD)[RULE]
    rules = {device: one for device, one in home.od.options["devices"].items() if device != home.console}
    home.hass.config_entries.async_update_entry(
        home.od, options={**home.od.options, "devices": {**rules, **({home.console: rule} if rule else {})}}
    )
    await home.hass.async_block_till_done()
    assert not home.requests
    await home.press(text, home.dad)
    assert home.log("wake_allowed") == []


async def test_it_is_on_duty_already(home: House) -> None:
    await home.build()
    await home.ask()
    text = home.under(DAD)[WHILE]
    await home.manager.async_clear([home.console])
    await home.hass.async_block_till_done()
    assert not home.requests
    # Nothing left to answer: it is taken off the phones, and nothing is said.
    assert home.sent[DAD][-1]["message"] == "clear_notification"
    assert home.shown(home.sam)["devices"] == {}
    await home.press(text, home.dad)
    assert home.manager.devices[home.console].woken is False


# ---------------------------------------------------------------------- who may ask


async def test_only_when_an_administrator_chose_it(home: House) -> None:
    await home.build(ask_to_wake=False)
    assert home.shown(home.sam) == {"ask": False, "devices": {}}
    assert await home.ask() == "not_needed"
    # Alone it does nothing: waking is for everybody while the rest is.
    options = {**home.od.options, "admins_control": False, "ask_to_wake": True}
    home.hass.config_entries.async_update_entry(home.od, options=options)
    await home.hass.async_block_till_done()
    assert await home.ask() == "not_needed"
    context = Context(user_id=home.sam.id)
    await home.hass.services.async_call(DOMAIN, "wake", {"device_id": home.console}, blocking=True, context=context)
    assert not home.off()


async def test_nobody_wakes_without_asking(home: House) -> None:
    await home.build()
    wake = next(e.entity_id for e in er.async_get(home.hass).entities.values() if e.unique_id == f"{home.console}_wake")
    call = home.hass.services.async_call
    context = Context(user_id=home.sam.id)
    for domain, service, data in (
        (DOMAIN, "wake", {"device_id": home.console}),
        ("button", "press", {"entity_id": wake}),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await call(domain, service, data, blocking=True, context=context)
        assert err.value.translation_key == "ask_to_wake"
        assert home.off()
    # A script they start runs as them.
    script = {"sim": {"sequence": [{"action": "off_duty.wake", "data": {"device_id": home.console}}]}}
    assert await async_setup_component(home.hass, "script", {"script": script})
    with pytest.raises(ServiceValidationError):
        await call("script", "sim", {}, blocking=True, context=context)
    assert home.off()
    # Automations and administrators as before.
    await call("button", "press", {"entity_id": wake}, blocking=True, context=Context())
    assert not home.off()
    await call(DOMAIN, "wake", {"device_id": home.radio}, blocking=True, context=Context(user_id=home.dad.id))
    assert not home.off(home.radio)


async def test_an_administrator_does_not_ask(home: House) -> None:
    await home.build()
    assert home.shown(home.dad) == {"ask": False, "devices": {}}
    assert await home.ask(home.dad) == "not_needed"


async def test_only_for_a_device_they_see(home: House) -> None:
    """A user who is no reader may ask for a device whose sensor they can read. Any other device is unknown."""
    await home.build()
    guest = await home.hass.auth.async_create_user("Guest", group_ids=[GROUP_ID_READ_ONLY])
    assert await home.ask(guest) == ""
    blind = await home.user("Blind")
    blind.permissions = SimpleNamespace(check_entity=lambda entity, key: False)
    unknown = [await home.ask(blind, device) for device in (home.console, home.radio, home.freezer, "x")]
    assert unknown == ["not_watched"] * 4
    # Somebody who may look at the panel sees all of them there.
    home.hass.config_entries.async_update_entry(home.od, options={**home.od.options, "readers": [blind.id]})
    await home.hass.async_block_till_done()
    assert await home.ask(blind, home.radio) == ""


async def test_what_cannot_be_asked_for(home: House) -> None:
    await home.build()
    assert await home.ask(device="nothing") == "not_watched"
    # It has no off duty sensor of its own kind to be woken from.
    assert await home.ask(device=home.freezer) == "not_off_duty"
    await home.manager.async_clear([home.radio])
    assert await home.ask(device=home.radio) == "not_off_duty"
    assert not home.requests and home.sent[DAD] == []


async def test_one_request_for_a_device(home: House) -> None:
    await home.build()
    other = await home.user("Kim")
    assert await home.ask() == ""
    assert await home.ask() == await home.ask(other) == "already_asked"
    assert len(home.sent[DAD]) == 1
    # And Kim is not shown whose it is, or that there is one.
    assert home.shown(other) == {"ask": True, "devices": {}}


async def test_so_many_an_hour(home: House) -> None:
    await home.build()

    async def again(user: User) -> str:
        said = await home.ask(user)
        if not said:
            await home.press(home.under(DAD)[NO], home.dad)
        return said

    assert [await again(home.sam) for _ in range(EACH_HOUR + 1)] == [""] * EACH_HOUR + ["too_many"]
    # Everybody together: phones are not flooded by a whole family either.
    users = [await home.user(f"Kid {n}") for n in range(ALL_HOUR // EACH_HOUR)]
    said = [await again(user) for user in users for _ in range(EACH_HOUR)]
    assert said.count("") == ALL_HOUR - EACH_HOUR
    assert await again(await home.user("Fresh")) == "too_many"
    # A reload changes nothing about it.
    await home.hass.config_entries.async_reload(home.od.entry_id)
    assert await again(home.sam) == "too_many"
    await home.wait(61)
    assert await again(home.sam) == ""


# ---------------------------------------------------------------------- where it goes


async def _asked_and_silent(home: House) -> None:
    """A request that is on no phone, and that an administrator finds in the panel."""
    assert await home.ask() == ""
    assert all(sent == [] for sent in home.sent.values())
    (asked,) = [device["asked"] for device in home.manager.snapshot()["devices"] if device["id"] == home.console]
    assert asked["name"] == "Sam"


@pytest.mark.parametrize("notify", [(), (FAMILY,), (KID_PHONE, FAMILY)])
async def test_without_the_phone_of_an_administrator_nobody_gets_buttons(home: House, notify: tuple[str, ...]) -> None:
    await home.build(notify)
    await _asked_and_silent(home)


async def test_a_phone_of_nobody_known(home: House) -> None:
    await home.build((DAD,))
    for owner in (None, "gone", 7):
        home.phone(DAD, owner)
        asking(home.hass).open.clear()
        await _asked_and_silent(home)
    # And when Home Assistant keeps its phones in another way one day.
    for data in ({}, {"notify": None}, {"notify": SimpleNamespace()}, None):
        home.hass.data["mobile_app"] = data
        asking(home.hass).open.clear()
        asking(home.hass)._asked.clear()
        await _asked_and_silent(home)


async def test_a_phone_with_the_name_of_an_administrators_phone(home: House) -> None:
    """Any user can name a phone "Dad". What counts is which phone the action goes to."""
    await home.build((DAD,))
    home.phone(DAD, home.sam.id)
    await _asked_and_silent(home)


async def test_without_buttons_only_the_panel(home: House) -> None:
    await home.build(alert_buttons=False)
    await _asked_and_silent(home)


async def test_the_buttons_are_turned_off_after_it_was_sent(home: House) -> None:
    await home.build()
    await home.ask()
    text = home.under(DAD)[WHILE]
    home.hass.config_entries.async_update_entry(home.od, options={**home.od.options, "alert_buttons": False})
    await home.hass.async_block_till_done()
    await home.press(text, home.dad)
    assert home.off() and home.console in home.requests


async def test_do_not_disturb_only_the_panel(home: House) -> None:
    await home.build(do_not_disturb=True, do_not_disturb_from="00:00", do_not_disturb_to="23:59")
    await _asked_and_silent(home)


async def test_a_notifier_that_fails(home: House) -> None:
    await home.build()

    async def fail(call: ServiceCall) -> None:
        raise RuntimeError("no")

    home.hass.services.async_register("notify", "mobile_app_dad", fail)
    assert await home.ask() == ""
    await home.press(home.under(MUM)[WHILE], home.mum)
    assert not home.off()


# ---------------------------------------------------------------------- reload, restart, removal


async def test_a_reload_keeps_the_request_and_its_buttons(home: House) -> None:
    await home.build()
    await home.ask()
    home.hass.config_entries.async_update_entry(home.od, options={**home.od.options, "boot_delay": 30})
    await home.hass.async_block_till_done()
    assert home.shown(home.sam)["devices"][home.console]["state"] == "waiting"
    assert len(home.sent[DAD]) == 1, "not sent again"
    await home.press(home.under(DAD)[WHILE], home.dad)
    assert not home.off()


async def test_a_press_while_off_duty_is_not_running(home: House) -> None:
    await home.build()
    await home.ask()
    await home.hass.config_entries.async_unload(home.od.entry_id)
    await home.press(home.under(DAD)[WHILE], home.dad)
    await home.hass.config_entries.async_setup(home.od.entry_id)
    await home.hass.async_block_till_done()
    assert home.off() and home.console in home.requests


async def test_a_restart_and_a_removal_end_it(home: House) -> None:
    await home.build()
    await home.ask()
    # Nothing of a request is in the store, but for the lines in the log.
    stored = home.manager._data()
    stored.pop("log")
    assert "Sam" not in json.dumps(stored, default=str)
    old = asking(home.hass)
    await home.hass.config_entries.async_remove(home.od.entry_id)
    assert asking(home.hass) is not old and not home.requests


async def test_turning_the_setting_off_ends_it(home: House) -> None:
    await home.build()
    await home.ask()
    home.hass.config_entries.async_update_entry(home.od, options={**home.od.options, "ask_to_wake": False})
    await home.hass.async_block_till_done()
    assert not home.requests and home.sent[DAD][-1]["message"] == "clear_notification"
    assert home.shown(home.sam) == {"ask": False, "devices": {}}


# ---------------------------------------------------------------------- the panel


async def test_an_administrator_answers_in_the_panel(home: House) -> None:
    await home.build()
    await home.ask()
    answer = await home.call(home.sam, "ask/answer", device_id=home.console, answer="ask_rule")
    assert answer["error"]["code"] == "unauthorized" and home.off()
    assert (await home.call(home.dad, "ask/answer", device_id=home.console, answer="ask_rule"))["success"]
    assert not home.off()
    assert home.sent[MUM][-1]["message"] == "Dad said yes, until its rule changes."
    for device in (home.console, home.radio, "nothing"):
        answer = await home.call(home.dad, "ask/answer", device_id=device, answer="ask_while")
        assert answer["error"]["code"] == "over"
    assert home.off(home.radio), "no wake without a request"


async def test_whoever_asked_hears_what_became_of_it(home: House) -> None:
    await home.build()
    client = await _connect(home.hass, home.ws, home.sam)
    await client.send_json_auto_id({"type": "off_duty/ask/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"] == {"ask": True, "devices": {}}
    await home.ask()
    assert (await client.receive_json())["event"]["devices"][home.console]["state"] == "waiting"
    await home.press(home.under(DAD)[NO], home.dad)
    event = (await client.receive_json())["event"]
    assert event["devices"][home.console]["state"] == "no"
    assert "Dad" not in json.dumps(event)


# ---------------------------------------------------------------------- the name of who asked


async def test_the_name_is_for_administrators(
    home: House, hass_ws_client: Any, caplog: pytest.LogCaptureFixture
) -> None:
    await home.build()
    home.sam.name = "Zebulon"
    home.dad.name = "Quentin"
    events: list[Any] = []
    home.hass.bus.async_listen(
        "*", lambda event: events.append(event.as_dict()) if event.event_type != "call_service" else None
    )
    await home.ask()
    await home.ask(device=home.radio)
    snapshot = home.manager.snapshot()
    assert "Zebulon" in json.dumps(snapshot)

    async def clean() -> None:
        said = [
            for_reader(home.manager.snapshot()),
            log_for_reader(home.manager.log),
            [state.as_dict() for state in home.hass.states.async_all()],
            await async_get_config_entry_diagnostics(home.hass, home.od),
            events,
            [record.getMessage() for record in caplog.records if "off_duty" in record.name],
        ]
        for part in said:
            text = json.dumps(part, default=str)
            assert "Zebulon" not in text and "Quentin" not in text

    await clean()
    await home.press(home.under(DAD)[NO], home.dad)
    await clean()
    await home.wait(61)
    await clean()
    reasons = {line["action"]: line["reason"] for line in log_for_reader(home.manager.log)}
    assert reasons["wake_asked"] == reasons["wake_refused"] == ""


def test_a_name_is_a_plain_short_line() -> None:
    def name(text: str | None) -> str:
        return plain_name(SimpleNamespace(name=text))

    assert name("Sam  O'Neil") == "Sam O'Neil"
    assert name("<b>Sam</b>\n\u202eevil & co") == "b Sam /b evil co"
    assert name("x" * 500) == "x" * 39 + "…"
    assert name(None) == name("") == name("\n") == plain_name(None) == ""


async def test_somebody_without_a_name(home: House) -> None:
    await home.build()
    home.sam.name = None
    assert await home.ask() == ""
    assert home.sent[DAD][-1]["title"] == "Somebody asks: wake Console"


# ---------------------------------------------------------------------- as Home Assistant itself does it


async def test_the_owner_of_a_real_phone(hass: HomeAssistant, hass_admin_user: User) -> None:
    """`mobile_app` keeps its phones in a way that is not promised to anybody. This fails when that changes.

    The names are read from its files: loading it needs half of Home Assistant and libraries of cameras and voices.
    """
    folder = Path(components.__path__[0]) / "mobile_app"
    const, notify, setup = ((folder / f"{name}.py").read_text() for name in ("const", "notify", "__init__"))
    for line in ('CONF_USER_ID = "user_id"', 'DATA_CONFIG_ENTRIES = "config_entries"', 'DATA_NOTIFY = "notify"'):
        assert f"\n{line}\n" in const
    assert "hass.data[DOMAIN][DATA_NOTIFY] = MobileAppNotificationService()" in notify
    assert "hass.data[DOMAIN][DATA_CONFIG_ENTRIES][target]" in notify
    assert "hass.data[DOMAIN][DATA_CONFIG_ENTRIES][webhook_id] = entry" in setup

    # What makes the actions of its phones is Home Assistant's own.
    class Phones(BaseNotificationService):
        targets = {"Sim Phone": "hook"}

    service = Phones()
    await service.async_setup(hass, "mobile_app", "mobile_app")
    await service.async_register_services()
    entry = SimpleNamespace(data={"user_id": hass_admin_user.id})
    hass.data["mobile_app"] = {"config_entries": {"hook": entry}, "notify": service}
    assert hass.services.has_service("notify", "mobile_app_sim_phone")
    places = ["notify.mobile_app_sim_phone", "notify.mobile_app_other", "notify.mobile_app", "notify.x"]
    assert await owners(hass, places) == {"notify.mobile_app_sim_phone": hass_admin_user.id}
