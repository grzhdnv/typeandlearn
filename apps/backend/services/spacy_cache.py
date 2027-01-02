"""Keep one spaCy pipeline resident in each application process."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import gc
from threading import Lock

from spacy.language import Language


class SpacyPipelineCache:
    """Reuse the active pipeline and serialize access across NLP services."""

    def __init__(self) -> None:
        self._key: str | None = None
        self._pipeline: Language | None = None
        self._lock = Lock()

    @contextmanager
    def use(self, key: str, load: Callable[[], Language]) -> Iterator[Language]:
        with self._lock:
            if self._key != key:
                if self._pipeline is not None:
                    # Release cyclic references before allocating another model.
                    self._pipeline = None
                    self._key = None
                    gc.collect()
                self._pipeline = load()
                self._key = key
            assert self._pipeline is not None
            yield self._pipeline


shared_spacy_cache = SpacyPipelineCache()
