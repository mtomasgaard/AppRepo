"""Saturation-height modelling: fluid contacts, capillary pressure, the Leverett
J-function and its alternatives, fitted from logs and applied to the grid.

Methods note: docs/saturation.md.
"""

from .contacts import ContactError, ContactModel  # noqa: F401
from .errors import SaturationError  # noqa: F401
from .functions import FUNCTIONS, FitOptions  # noqa: F401
from .model import RockTyping, SaturationModel  # noqa: F401
