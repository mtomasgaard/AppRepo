"""The saturation set-up of a project (contacts, fluids and the saturation-height
model) and where it is kept.

Like the data-quality edits, these are decisions the user makes *about* the
data, so they live in a sidecar file ``logatlas.saturation.json`` beside
``logatlas.edits.json`` (project folder, or ``~/.logatlas`` when the folder is
read-only) and the source files are never touched.

Where a project's first set-up comes from, in this order:

1. the sidecar file, once the user has saved anything;
2. a ``"saturation": {"contacts": {...}, "notes": [...]}`` block in the project
   manifest (``project.json``);
3. the suggestions below for the two bundled samples;
4. an empty set-up (generic fluid properties, no contact - the user enters the FWL).
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from weakref import WeakKeyDictionary

from ..edits import edits_paths
from ..model import Project
from .contacts import ContactError, ContactModel
from .model import SaturationModel

SIDECAR_FILENAME = "logatlas.saturation.json"
log = logging.getLogger(__name__)

# Suggested contacts for the bundled samples. Neither ships contacts as data; these are
# starting points with their reasoning, shown to the user and editable like any other input.
SAMPLE_SETUPS: dict[str, dict] = {
    "drogon": {
        "contacts": {
            "regionBy": "all",
            "default": {
                "fwl": 1677.0, "rhoWater": 970.0, "rhoOil": 680.0, "rhoGas": 267.0,
                "bo": 1.434, "bg": 0.0043, "rs": 140.8, "rv": 0.000153,
            },
            "regions": [
                {"name": "North Horst", "fwl": 1660.0, "goc": 1640.0, "bo": 1.628, "rs": 195.9, "wells": ["55_33-2"]},
            ],
        },
        "notes": [
            "Contacts, densities and volume factors are Equinor's Drogon model inputs (equinor/fmu-drogon, "
            "fmuconfig/input/global_master_config.yml): FWL = OWC = 1677 m in the central segments, 1660 m "
            "in the West Lowland, North Horst and East Lowland; a gas cap with GOC 1640 m in the North Horst; "
            "reservoir densities 970 / 680 / 267 kg/m3 (water / oil / gas); Bo 1.434 (1.628 in the North Horst), "
            "Bg 0.0043, Rs 140.8 (195.9), Rv 0.000153.",
            "Check against the logs: inverting the Sw logs for the free-water level gives 1676-1678 m in "
            "every oil well; 55_33-2 lies wholly above 1640 m in the North Horst gas cap.",
            "The shipped geogrid has no segment (region) property, so on the grid the central contact "
            "applies everywhere until a region property is made (Simulation model > Derived properties > Regions) and the "
            "contact regions are switched to it. The North Horst is tied to well 55_33-2 for the log study.",
            "Interfacial tension x cos(contact angle) is not part of the Drogon inputs; the generic 26 "
            "(oil-water) and 50 mN/m (gas-water) are used. It only scales J, not the fitted Sw.",
        ],
    },
    "volve": {
        "contacts": {
            "regionBy": "all",
            "default": {"fwl": 3200.0, "rhoWater": 1100.0, "rhoOil": 760.0, "bo": 1.33},
            "regions": [],
        },
        "notes": [
            "FWL 3200 m TVDSS is the oil-water contact (capillary pressure 0 at the contact) of the main-structure "
            "equilibration regions in Equinor's Volve Eclipse model (EQUIL keyword of the public deck, "
            "dabiged/Volve2OPM VOLVE_2020.DATA). Other regions of that model use shallower contacts "
            "(3025, 3000, 2910 m: flushed and prospect areas).",
            "The logs agree only loosely: 15/9-F-11 B, the one well with a long oil column, shows oil down "
            "to about 3170 m and an FWL scan prefers about 3155 m. Its Sw is a quick-look Archie estimate "
            "and its well path is approximated between picks (+/- 15 m), so the log evidence does not "
            "overrule the model value. 15/9-F-1 A is water-bearing and 15/9-F-1 C was drilled late into "
            "swept rock; neither should calibrate a saturation-height function.",
            "Fluid densities and Bo are typical North Sea values (saline Jurassic brine, light oil), not "
            "Volve PVT data. Replace them before using the volumes.",
        ],
    },
}


@dataclass
class Setup:
    contacts: ContactModel
    model: SaturationModel | None = None
    origin: str = "empty"  # 'saved' | 'manifest' | 'sample' | 'empty'
    path: str | None = None
    notes: list[str] = field(default_factory=list)


_SETUPS: "WeakKeyDictionary[Project, Setup]" = WeakKeyDictionary()


def sidecar_paths(project: Project) -> list[Path]:
    """Candidate sidecar locations, preferred first (same folders as the data-quality edits)."""
    return [p.with_name(SIDECAR_FILENAME) if p.parent.name != "edits" else p.with_name(p.stem + ".saturation.json")
            for p in edits_paths(project)]


def _manifest_block(project: Project) -> dict | None:
    sources = project.meta.get("sources")
    manifest = getattr(sources, "manifest", None)
    block = manifest.get("saturation") if isinstance(manifest, dict) else None
    return block if isinstance(block, dict) else None


def _sample_block(project: Project) -> dict | None:
    if not project.path:
        return None
    key = Path(project.path).name.lower()
    block = SAMPLE_SETUPS.get(key)
    # only for the bundled sample itself, not for any folder that happens to share its name
    return block if block is not None and key in project.name.lower() else None


def _initial(project: Project) -> Setup:
    for path in sidecar_paths(project):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            contacts = ContactModel.from_dict(data.get("contacts"))
            model = SaturationModel.from_dict(data["model"]) if data.get("model") else None
            return Setup(contacts, model, "saved", str(path), list(data.get("notes") or []))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("ignoring unreadable saturation set-up %s: %s", path, exc)
    for origin, block in (("manifest", _manifest_block(project)), ("sample", _sample_block(project))):
        if block is None:
            continue
        try:
            return Setup(ContactModel.from_dict(block.get("contacts")), None, origin, None, list(block.get("notes") or []))
        except ContactError as exc:
            log.warning("ignoring invalid %s contacts: %s", origin, exc)
    return Setup(ContactModel(), None, "empty")


def get_setup(project: Project) -> Setup:
    """The project's current saturation set-up (loaded on first use)."""
    setup = _SETUPS.get(project)
    if setup is None:
        setup = _initial(project)
        _SETUPS[project] = setup
    return setup


def save_setup(project: Project, setup: Setup) -> Path | None:
    """Write the set-up to the first writable sidecar location and make it current."""
    payload = {
        "version": 1,
        "contacts": setup.contacts.to_dict(),
        "model": setup.model.to_dict() if setup.model is not None else None,
        "notes": list(setup.notes),
    }
    text = json.dumps(payload, indent=2) + "\n"
    saved = None
    for path in sidecar_paths(project):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            saved = path
            break
        except OSError as exc:
            log.warning("cannot write the saturation set-up to %s: %s", path, exc)
    setup.origin = "saved" if saved else setup.origin
    setup.path = str(saved) if saved else None
    _SETUPS[project] = setup
    return saved
