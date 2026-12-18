"""The live model chain: every computed grid property keeps the recipe it was made
with and what it depends on, so a changed parameter can be pushed through to the
volumes (graph logic: :mod:`.graph`; recording, status and update: :mod:`.chain`;
persistence: :mod:`.store`)."""
