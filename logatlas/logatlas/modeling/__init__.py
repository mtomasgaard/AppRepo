"""Property-modelling engine: populate a 3D grid interval with a log property.

Pipeline (docs/modeling.md has the theory and the Petrel / RMS vocabulary):

1. scale up well logs to cells          :mod:`.scaleup`
2. data analysis transforms             :mod:`.transform`
3. variogram model in the simbox        :mod:`.variogram`, :mod:`.simbox`
4. Gaussian simulation / kriging        :mod:`.gaussian` (FFT), :mod:`.sgs` (reference)
5. back-transform, QC, grid properties  :mod:`.engine`, :mod:`.qc`

Pure numpy / scipy. xtgeo is only touched through :mod:`logatlas.grid`.
"""

from .variogram import ModelingError

__all__ = ["ModelingError"]
