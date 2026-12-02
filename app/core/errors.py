class PipelineError(Exception):
    """Mapped pipeline failure with a stable warning code."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


class DownloadFailed(PipelineError):
    def __init__(self, message: str = "Could not download file"):
        super().__init__("DOWNLOAD_FAILED", message)


class DisallowedHost(PipelineError):
    def __init__(self, message: str = "File host is not allowlisted"):
        super().__init__("DISALLOWED_HOST", message)


class FileTooLarge(PipelineError):
    def __init__(self, message: str = "File exceeds maximum size"):
        super().__init__("FILE_TOO_LARGE", message)


class UnsupportedFileType(PipelineError):
    def __init__(self, message: str = "Unsupported file type"):
        super().__init__("UNSUPPORTED_FILE_TYPE", message)


class TextExtractionFailed(PipelineError):
    def __init__(self, message: str = "Could not extract text"):
        super().__init__("TEXT_EXTRACTION_FAILED", message)
