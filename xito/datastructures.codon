from .parser import Headers, parse_query

class QueryParams:
    """Query parameters. For a repeated name, the last value wins."""
    _list: List[Tuple[str, str]]
    _dict: Dict[str, str]

    def __init__(self, query: str):
        self._list = parse_query(query)
        self._dict = {}
        for name, value in self._list:
            self._dict[name] = value

    def get(self, name: str) -> Optional[str]:
        if name in self._dict:
            return self._dict[name]
        return None

    def get(self, name: str, default: str) -> str:
        return self._dict.get(name, default)

    def getlist(self, name: str) -> List[str]:
        return [v for k, v in self._list if k == name]

    def multi_items(self) -> List[Tuple[str, str]]:
        return self._list[:]

    def keys(self) -> List[str]:
        return [k for k in self._dict.keys()]

    def values(self) -> List[str]:
        return [v for v in self._dict.values()]

    def items(self) -> List[Tuple[str, str]]:
        return [(k, v) for k, v in self._dict.items()]

    def __getitem__(self, name: str) -> str:
        return self._dict[name]

    def __contains__(self, name: str) -> bool:
        return name in self._dict

    def __iter__(self):
        yield from self.keys()

    def __len__(self) -> int:
        return len(self._dict)

def _is_host(host: str) -> bool:
    return len(host) > 0 and all(c.isalnum() or c in ".-_:[]" for c in host)

class URL:
    """The URL of a request. `path` is decoded, except for `?`, `#` and `\\`."""
    scheme: str
    netloc: str  # empty if the client sent no usable Host header
    path: str
    query: str

    def __init__(self, netloc: str, path: str, query: str):
        self.scheme = "http"
        self.netloc = netloc if _is_host(netloc) else ""
        self.path = path.replace("?", "%3F").replace("#", "%23").replace("\\", "%5C")
        self.query = query

    def __str__(self) -> str:
        url = self.path
        if len(self.netloc):
            url = f"{self.scheme}://{self.netloc}{url}"
        elif url.startswith("//"):  # would name another server
            url = "/%2F" + url[2:]
        return f"{url}?{self.query}" if len(self.query) else url

    def __repr__(self) -> str:
        return f"URL({repr(str(self))})"
