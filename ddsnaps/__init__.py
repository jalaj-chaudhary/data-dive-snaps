"""Data Dive Snaps: find your photos in a big event gallery.

The core idea is content-based image retrieval:

1. Every photo in an event is turned into a feature vector (an "embedding").
2. A new query photo (a selfie, an uploaded picture) is turned into a vector too.
3. Cosine similarity ranks the gallery; only photos at or above a similarity
   threshold are returned.
"""

__version__ = "1.0.0"
