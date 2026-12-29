"""The sentences for Assist, in the languages of `custom_sentences/`, without a file to copy.

Home Assistant reads the sentences for its own agent from `custom_sentences/` in the configuration folder
only. An integration cannot add any there, and Off Duty never writes in that folder. What an integration can
do is what an automation does with a sentence trigger: `conversation` is a trigger platform, so this goes
through the public helper for triggers. An intent of `intent.py` gives the answer.

A sentence trigger goes before everything else, also before an assistant with a language model, and what it
catches never gets any further. So there is no free text in these sentences. Where the file says
`{off_duty_name:name}`, the names of the devices are filled in, and only those of the devices whose Off Duty
sensor is exposed to Assist: "wake the children" is not ours, and with nothing exposed there are no sentences.
The names are looked at again when the exposure, a name, a room or an alias changes.

Only the languages somebody can speak to this Home Assistant: its own, and those of its assistants.

What the files can hold besides what Home Assistant knows:
- `expansion_rules`: filled in here, a sentence trigger does not know them.
- `endings`: how the end of a word of a name changes in a sentence ("drukarka", "obudź drukarkę"). The name
  as it is always works as well.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import probatio
from homeassistant.components.homeassistant.exposed_entities import async_listen_entity_updates
from homeassistant.const import EVENT_COMPONENT_LOADED, EVENT_CORE_CONFIG_UPDATE, MATCH_ALL
from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import intent
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.script import ScriptRunResult
from homeassistant.helpers.trigger import async_initialize_triggers, async_validate_trigger_config
from homeassistant.util.language import matches
from homeassistant.util.yaml import load_yaml_dict

from .const import DOMAIN
from .intent import Known, known_devices, match

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

FOLDER = Path(__file__).parent / "custom_sentences"
# The folders in it. The names are those of Home Assistant's own sentences.
SPOKEN = (
    "cs",
    "da",
    "de",
    "en",
    "es",
    "fi",
    "fr",
    "hu",
    "it",
    "nb",
    "nl",
    "pl",
    "pt",
    "pt-BR",
    "ru",
    "sv",
    "uk",
    "zh-CN",
)

CONVERSATION = "conversation"
PIPELINE = "assist_pipeline"
NAME = "{off_duty_name:name}"

# How long after a change the names are looked at, in seconds: changes come in bursts.
WAIT = 1.0
# An assistant that was added or got another language: Home Assistant does not tell.
LANGUAGES_EVERY = timedelta(minutes=5)
# A part of a name has at most this many words, or a long name would give dozens of parts.
LONGEST_PART = 4

# What divides a name into words. The signs of a sentence template are among them.
_BETWEEN = re.compile(r"[\s\-_/\\(){}<>\[\]|@:;]+")
_SIGNS = ".,;:!?¿¡؟。，！？；：、’'\"“”„«»…—–―"
_CJK = re.compile("[㐀-鿿぀-ヿ가-힯]")

type Words = tuple[str, ...]


def words_of(name: str) -> Words:
    """The words of a name as somebody says them: without the signs around them."""
    return tuple(word for part in _BETWEEN.split(name) if (word := part.strip(_SIGNS)))


def phrases(one: Known) -> set[Words]:
    """What a device can be called: its name or an alias, a part of its name, and its room before those.

    All of them are found again by `match`, which decides which device is meant.
    """
    name = words_of(one.name)
    parts = {name[a:b] for a in range(len(name)) for b in range(a + 1, min(len(name), a + LONGEST_PART) + 1)}
    # One letter or digit is no name, unless it is all there is.
    parts = {part for part in parts if len(part) > 1 or len(part[0]) > 1 or _CJK.match(part[0])}
    parts.add(name)
    rooms = [words_of(room) for room in one.rooms]
    with_room = {room + part for room in rooms if room for part in parts}
    return {phrase for phrase in parts | with_room | {words_of(alias) for alias in one.aliases} if phrase}


def grouped(known: list[Known]) -> list[tuple[Words, ...]]:
    """The phrases that mean the same devices, together. The longest first, so that it is tried first."""
    groups: dict[frozenset[str], set[Words]] = {}
    for phrase in {phrase for one in known for phrase in phrases(one)}:
        if found := match(known, " ".join(phrase)).states:
            groups.setdefault(frozenset(state.device_id for state in found), set()).add(phrase)
    sort = {devices: tuple(sorted(some, key=lambda p: (-len(p), p))) for devices, some in groups.items()}
    return sorted(sort.values(), key=lambda some: (-len(some[0]), some))


class Language:
    """The sentences of one file, ready to have names filled in."""

    def __init__(self, data: dict[str, Any]) -> None:
        rules: dict[str, str] = data.get("expansion_rules", {})
        self.endings: dict[str, str | list[str]] = data.get("endings", {})
        self.sentences: dict[str, list[str]] = {
            kind: [
                re.sub(r"<(\w+)>", lambda rule: rules[rule[1]], sentence)
                for block in intent_data["data"]
                for sentence in block["sentences"]
            ]
            for kind, intent_data in data["intents"].items()
        }
        texts = (sentence.replace(NAME, " ") for some in self.sentences.values() for sentence in some)
        self.own_words = {word.casefold() for text in texts for word in re.findall(r"[^\W\d_]+", text)}

    def _word(self, word: str) -> str:
        """A word of a name, with the other ends it can have in this language."""
        for end in sorted(self.endings, key=len, reverse=True):
            if len(word) > len(end) + 1 and word.casefold().endswith(end):
                others = self.endings[end]
                stem = word[: -len(end)]
                return f"({'|'.join([word, *(stem + o for o in ([others] if isinstance(others, str) else others))])})"
        return word

    def _phrase(self, phrase: Words) -> str:
        said = self._word(phrase[0])
        for before, word in zip(phrase, phrase[1:], strict=False):
            # Chinese has no spaces between words, and what turns speech into text writes them as it likes.
            space = "[ ]" if _CJK.match(before[-1]) or _CJK.match(word[0]) else " "
            said += space + self._word(word)
        return said

    def named(self, kind: str, some: Iterable[Words], whole: set[str]) -> list[str]:
        """The sentences about a device, with these phrases for it.

        A part of a name that only has words of the sentences themselves is left out: with a "Wake-up light",
        "wake up" would be a sentence of ours. `whole`: the full names, which always count.
        """
        fit = [p for p in some if " ".join(p) in whole or not {word.casefold() for word in p} <= self.own_words]
        if not fit:
            return []
        said = f"({'|'.join(self._phrase(phrase) for phrase in fit)})"
        return [sentence.replace(NAME, said) for sentence in self.sentences[kind]]


def load(language: str) -> Language:
    """Read the file of a language. Not in the event loop."""
    return Language(load_yaml_dict(str(FOLDER / language / f"{DOMAIN}.yaml")))


@callback
def languages(hass: HomeAssistant) -> tuple[str, ...]:
    """The languages with sentences that somebody can speak here."""
    spoken = {hass.config.language}
    if PIPELINE in hass.config.components:
        from homeassistant.components.assist_pipeline import async_get_pipelines

        for pipeline in async_get_pipelines(hass):
            spoken |= {pipeline.language, pipeline.conversation_language, pipeline.stt_language or ""}
    found = {next(iter(matches(one, SPOKEN)), None) for one in spoken if one and one != MATCH_ALL}
    return tuple(sorted(one for one in found if one))


def triggers(known: list[Known], spoken: list[Language]) -> list[tuple[str, str | None, list[str]]]:
    """What to listen for: the intent, a name for the device (None for the list), and the sentences."""
    if not known:
        return []
    whole = {" ".join(words_of(name)) for one in known for name in (one.name, *one.aliases)}
    found: list[tuple[str, str | None, list[str]]] = []
    kinds = list(dict.fromkeys(kind for language in spoken for kind in language.sentences))
    for kind in kinds:
        if not any(NAME in sentence for language in spoken for sentence in language.sentences[kind]):
            found.append((kind, None, [s for language in spoken for s in language.sentences[kind]]))
            continue
        for some in grouped(known):
            if said := [s for language in spoken for s in language.named(kind, some, whole)]:
                found.append((kind, " ".join(some[0]), said))
    return found


class Sentences:
    """Keeps the sentences in step with the names. One for each time Off Duty is loaded."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass, self.manager = hass, manager
        self._unsubs: list[CALLBACK_TYPE] = []
        self._remove: CALLBACK_TYPE | None = None
        self._loaded: dict[str, Language] = {}
        self._spoken: tuple[str, ...] = ()
        self._now: list[tuple[str, str | None, list[str]]] = []
        self._together: dict[tuple[str, str | None, str], list[int]] = {}
        self._listening = False
        self._stopped = False
        self._look = Debouncer(hass, _LOGGER, cooldown=WAIT, immediate=False, function=self._async_look)

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Start, also when Assist is not there yet. Gives back what stops it."""
        self._unsubs.append(self.hass.bus.async_listen(EVENT_COMPONENT_LOADED, self._component_loaded))
        if CONVERSATION in self.hass.config.components:
            self._listen()
        return self._stop

    @callback
    def _stop(self) -> None:
        self._stopped = True
        self._look.async_shutdown()
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._forget()

    @callback
    def _forget(self) -> None:
        if self._remove is not None:
            self._remove()
            self._remove = None

    @callback
    def _component_loaded(self, event: Event) -> None:
        if event.data["component"] == CONVERSATION and not self._listening:
            self._listen()
        elif event.data["component"] == PIPELINE and self._listening:
            self._plan()

    @callback
    def _listen(self) -> None:
        self._listening = True
        bus = self.hass.bus
        self._unsubs += [
            async_listen_entity_updates(self.hass, CONVERSATION, self._plan),
            bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._plan, event_filter=self._entity_matters),
            bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._plan, event_filter=self._device_matters),
            bus.async_listen(ar.EVENT_AREA_REGISTRY_UPDATED, self._plan),
            bus.async_listen(EVENT_CORE_CONFIG_UPDATE, self._plan),
            async_track_time_interval(self.hass, self._languages_changed, LANGUAGES_EVERY),
        ]
        self._plan()

    @callback
    def _entity_matters(self, data: er.EventEntityRegistryUpdatedData) -> bool:
        return data["action"] != "update" or bool(
            {"aliases", "device_id", "disabled_by", "entity_id"} & set(data["changes"])
        )

    @callback
    def _device_matters(self, data: dr.EventDeviceRegistryUpdatedData) -> bool:
        return data["device_id"] in self.manager.devices and (
            data["action"] != "update" or bool({"name", "name_by_user", "area_id"} & set(data["changes"]))
        )

    @callback
    def _plan(self, _event: Event | None = None) -> None:
        self._look.async_schedule_call()

    @callback
    def _languages_changed(self, _now: datetime) -> None:
        if languages(self.hass) != self._spoken:
            self._plan()

    async def _async_look(self) -> None:
        """Work out the sentences, and register them when they are others than before."""
        self._spoken = languages(self.hass)
        # Looked at before anything is read: with nothing exposed there is nothing to do.
        if known_devices(self.hass, self.manager, CONVERSATION):
            for language in self._spoken:
                if language not in self._loaded:
                    self._loaded[language] = await self.hass.async_add_executor_job(load, language)
        if self._stopped:
            return
        known = known_devices(self.hass, self.manager, CONVERSATION)
        wanted = triggers(known, [self._loaded[one] for one in self._spoken if one in self._loaded])
        if wanted == self._now:
            return
        configs = [
            {"platform": CONVERSATION, "id": str(number), "command": said}
            for number, (_kind, _name, said) in enumerate(wanted)
        ]
        try:
            valid = await async_validate_trigger_config(self.hass, configs)
        except (HomeAssistantError, probatio.Invalid):
            _LOGGER.exception("Home Assistant does not take the sentences for Assist")
            return
        if self._stopped:
            return
        self._forget()
        self._now = wanted
        if not valid:
            return
        remove = await async_initialize_triggers(self.hass, valid, self._async_heard, DOMAIN, "Assist", self._log)
        self._remove = remove
        if self._stopped:
            self._forget()

    @callback
    def _log(self, level: int, message: str, **kwargs: Any) -> None:
        # "Initialized trigger", at each start, is for whoever looks for it.
        _LOGGER.log(level if level > logging.INFO else logging.DEBUG, "%s (sentences for Assist)", message, **kwargs)

    async def _async_heard(self, variables: dict[str, Any], context: Context | None = None) -> ScriptRunResult | None:
        """Somebody said one of the sentences: the intent answers, as whoever said it."""
        heard = variables["trigger"]
        asked = heard["user_input"]
        number = int(heard["id"])
        # "The TV" and "TV" can be two devices, and then "the TV" is a sentence for both. Home Assistant starts
        # all that heard it at once, in any order. The one with the longest name, which is the first in the list,
        # answers: one question never wakes two devices.
        this = (asked["context"]["id"], asked["conversation_id"], heard["sentence"])
        together = self._together.setdefault(this, [])
        together.append(number)
        kind, name, _said = self._now[number]
        await asyncio.sleep(0)
        self._together.pop(this, None)
        if number != min(together):
            return None
        language = asked["language"]
        response = await intent.async_handle(
            self.hass,
            DOMAIN,
            kind,
            {} if name is None else {"name": {"value": name}},
            heard["sentence"],
            # The user goes along: some have to ask before they wake a device.
            Context(user_id=asked["context"]["user_id"], parent_id=asked["context"]["id"]),
            language if language and language != MATCH_ALL else self.hass.config.language,
            assistant=CONVERSATION,
            device_id=heard["device_id"],
            satellite_id=heard["satellite_id"],
        )
        return ScriptRunResult(response.speech["plain"]["speech"], None, {})
