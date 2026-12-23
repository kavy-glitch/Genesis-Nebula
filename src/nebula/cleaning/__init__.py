"""Stage 1, CLEAN. A scanned image goes in; a cleaned image (plus quality notes) comes out. Built in Phase 2."""
from nebula.cleaning.pipeline import CleaningNotes, CleaningResult, clean_array, clean_file, clean_image

__all__ = ["CleaningNotes", "CleaningResult", "clean_array", "clean_file", "clean_image"]
