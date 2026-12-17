"""Download Equinor's Reek case (res2df test data, GPL-3.0) once and convert it to the store."""
from simatlas import samples

print(samples.sample_path("reek", progress=lambda s, f: print(s, f"{f:.0%}")))
