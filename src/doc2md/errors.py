"""Exception types used across doc2md."""


class Doc2MdError(Exception):
    """Base class for all doc2md errors."""


class DocumentParseError(Doc2MdError):
    """A source document could not be parsed."""


class UnsupportedLanguageError(Doc2MdError):
    """The requested OCR language is not supported."""


class MissingOptionalDependencyError(Doc2MdError):
    """An optional dependency required by the requested feature is missing."""


class OcrModelNotFoundError(Doc2MdError):
    """The local OCR model files were not found."""


class NetworkDuringConvertError(Doc2MdError):
    """A network access was attempted during conversion."""


class LoopbackViolationError(Doc2MdError):
    """A non-loopback endpoint was specified."""


class VisionConnectionError(Doc2MdError):
    """Could not connect to the local vision model endpoint."""


class VisionTimeoutError(Doc2MdError):
    """The vision model request timed out."""


class FigureExtractionError(Doc2MdError):
    """A figure could not be extracted."""


class OcrEngineNotInstalledError(Doc2MdError):
    """The selected OCR engine (e.g. Tesseract binary) is not installed."""


class OcrPageError(Doc2MdError):
    """OCR failed for a page."""


class ConfigValidationError(Doc2MdError):
    """The configuration is invalid."""


class ChunkSizeInvalidError(Doc2MdError):
    """The chunk size is invalid."""


class ChunkWriteError(Doc2MdError):

    """Writing a chunk file failed; chunks generated in this run were removed."""


class PerFileTimeoutError(Doc2MdError):
    """Conversion of a single file exceeded the time limit."""


class FidelityStrictModeError(Doc2MdError):
    """Fidelity differences were detected while strict mode is enabled."""


class UnrenderableContentError(Doc2MdError):
    """Content could not be rendered to Markdown."""


class OutputDirectoryError(Doc2MdError):

    """The output directory could not be created or is not writable."""


class OutputWriteError(Doc2MdError):

    """A Document_Output could not be written."""


class ReportWriteError(Doc2MdError):
    """The Conversion_Report could not be written."""
