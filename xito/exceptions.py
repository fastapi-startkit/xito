from json import JSON
from .server import reason

class HTTPException(Exception):
    """Raise in a handler to answer with an error status."""
    status_code: int
    detail: str
    detail_json: Optional[JSON]  # for frameworks that answer with more than text
    headers: Optional[Dict[str, str]]

    def __init__(self, status_code: int, detail: Optional[str] = None,
                 headers: Optional[Dict[str, str]] = None):
        text: str = detail.__val__() if detail is not None else reason(status_code)
        super().__init__(f"{status_code}: {text}")
        self.status_code = status_code
        self.detail = text
        self.detail_json = None
        self.headers = headers
