import pytest

from inlay.prompt import build_system_prompt
from inlay.services import stt_context
from inlay.speech import speakable, speakable_transform


@pytest.mark.parametrize("text,spoken", [
    ("Das kostet 39 € bzw. 79,50 EUR.", "Das kostet 39 Euro beziehungsweise 79,50 Euro."),
    ("Geöffnet 07:30-17:00 Uhr", "Geöffnet 7 Uhr 30 bis 17 Uhr"),
    ("Heute bis 14:30.", "Heute bis 14 Uhr 30."),
    ("Um 9:00 Uhr.", "Um 9 Uhr."),
    ("Ihre Nummer ist 0170 1234567, richtig?",
     "Ihre Nummer ist 0 1 7 0, 1 2 3, 4 5 6 7, richtig?"),
    ("Unter +49 30 1234567.", "Unter plus 4 9, 3 0, 1 2 3, 4 5 6 7."),
    ("**Gern!** 😊 Das sind 10 % & mehr.", "Gern! Das sind 10 Prozent und mehr."),
    ("Musterstr. 12, z. B. am Mo.", "Musterstraße 12, zum Beispiel am Montag"),
    ("Das kostet 1250,00 Euro, PLZ 10115.", "Das kostet 1250,00 Euro, PLZ 10115."),
])
def test_speakable(text, spoken):
    assert speakable(text) == spoken


async def test_transform_signature():
    assert await speakable_transform("ca. 5 Min.", "sentence") == "circa 5 Minuten"


def test_stt_context_has_business_words(tenant):
    context = stt_context(tenant)
    assert "Autowerkstatt Beispiel" in context and "Reifenwechsel" in context
    assert len(context) <= 2000


def test_prompt_knows_caller_and_tomorrow(tenant):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    when = datetime(2026, 12, 2, 10, 0, tzinfo=ZoneInfo("Europe/Berlin"))
    prompt = build_system_prompt(tenant, when, caller="+491701234567")
    assert "Morgen ist Donnerstag, 3. Dezember" in prompt
    assert "ruft von +491701234567 an" in prompt
    assert "112" in prompt and "buchstabieren" in prompt
    unknown = build_system_prompt(tenant, when)
    assert "Nummer des Anrufers ist unbekannt" in unknown
