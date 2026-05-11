import re
from dataclasses import dataclass


@dataclass
class CompiledKeyword:
    word: str
    is_regex: bool
    pattern: re.Pattern | None


class KeywordEngine:
    def __init__(self) -> None:
        self._keywords: list[CompiledKeyword] = []
        self._blacklist: list[CompiledKeyword] = []
        self._enabled_chats: set[int] | None = None

    def reload(self, keywords: list[dict], blacklist: list[dict], enabled_chat_ids: set[int] | None) -> None:
        self._keywords = [self._compile(k) for k in keywords]
        self._blacklist = [self._compile(k) for k in blacklist]
        self._enabled_chats = enabled_chat_ids

    @staticmethod
    def _compile(k: dict) -> CompiledKeyword:
        word = k["word"]
        is_regex = bool(k.get("is_regex"))
        pat = re.compile(word, re.IGNORECASE) if is_regex else None
        return CompiledKeyword(word=word, is_regex=is_regex, pattern=pat)

    def match(self, text: str, chat_id: int) -> str | None:
        if not text:
            return None
        if self._enabled_chats is not None and chat_id not in self._enabled_chats:
            return None
        lowered = text.lower()
        for bl in self._blacklist:
            if bl.is_regex and bl.pattern and bl.pattern.search(text):
                return None
            if not bl.is_regex and bl.word.lower() in lowered:
                return None
        for kw in self._keywords:
            if kw.is_regex and kw.pattern and kw.pattern.search(text):
                return kw.word
            if not kw.is_regex and kw.word.lower() in lowered:
                return kw.word
        return None


engine = KeywordEngine()
