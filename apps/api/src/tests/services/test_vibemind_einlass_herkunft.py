"""Die Einlass-Kopie von VibeMind bleibt unveraendert.

``src/services/auth/vibemind_einlass.py`` ist eine byte-genaue Kopie aus vibemind-os. Die Datei
``vibemind_einlass.herkunft`` daneben nennt Quelle, Commit und SHA-256. Wer die Kopie aendert, ohne
sie neu aus der Quelle zu holen, laesst diesen Test scheitern.
"""
import hashlib
import re
from pathlib import Path

AUTH = Path(__file__).resolve().parents[2] / "services" / "auth"
KOPIE = AUTH / "vibemind_einlass.py"
HERKUNFT = AUTH / "vibemind_einlass.herkunft"

ZEILE = re.compile(
    r"^vibemind-os (?P<commit>[0-9a-f]{8,40}) spaces/zugang/einlass\.py sha256 (?P<hash>[0-9a-f]{64})$"
)

# Der Stand, der ``Auskunft.mail`` mitbringt (die hinterlegte Adresse des Mitglieds).
COMMIT = "a74164982b2571e9fdcb667e40b0b5ac89a7f65e"
SHA256 = "88879a46c56db026d6fab872cdf8b528a753d54ca97aa2e2f2ab1bff9e9f243e"


def test_kopie_unveraendert():
    zeilen = HERKUNFT.read_text(encoding="ascii").splitlines()
    assert len(zeilen) == 1, "die Herkunft ist genau eine Zeile"
    treffer = ZEILE.fullmatch(zeilen[0])
    assert treffer, "Herkunftszeile hat nicht das erwartete Format"
    assert hashlib.sha256(KOPIE.read_bytes()).hexdigest() == treffer["hash"]


def test_kopie_ist_der_stand_mit_mail():
    treffer = ZEILE.fullmatch(HERKUNFT.read_text(encoding="ascii").strip())
    assert treffer
    assert treffer["commit"] == COMMIT
    assert treffer["hash"] == SHA256
