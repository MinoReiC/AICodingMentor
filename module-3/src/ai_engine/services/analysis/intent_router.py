import re
import unicodedata
from enum import StrEnum

from ai_engine.schemas.debug_case import DebugCase


class AnalysisIntent(StrEnum):
    SOCIAL = "social"
    WEATHER = "weather"
    DATE_TIME = "date_time"
    DEBUG = "debug"
    CODE_QUESTION = "code_question"
    FEATURE_REQUEST = "feature_request"
    PROJECT_QUESTION = "project_question"
    GENERAL = "general"


def normalize_message(message: str) -> str:
    normalized = unicodedata.normalize("NFD", message.casefold())
    normalized = "".join(
        character
        for character in normalized
        if unicodedata.category(character) != "Mn"
    )
    normalized = normalized.replace("đ", "d")
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    return " ".join(normalized.split())


_SOCIAL_MESSAGES = {
    "xin chao",
    "chao",
    "chao ban",
    "hello",
    "hello ban",
    "hi",
    "hey",
    "alo",
    "cam on",
    "cam on ban",
    "ban khoe khong",
    "hom nay the nao",
    "hom nay the nao ban",
    "ban lam duoc gi",
}

_EXPLICIT_DEBUG = re.compile(
    r"\b(debug|bug|exception|traceback|crash|syntaxerror|syntax error|"
    r"compile error|compilation error|"
    r"khong chay|khong hoat dong|ket qua sai|sai ket qua|"
    r"sua loi|sua giup|giup minh sua|help me fix|fix this|"
    r"loi gi|nguyen nhan|tai sao bi|vi sao bi)\b"
)
_FEATURE_REQUEST = re.compile(
    r"\b(them|tao|xay dung|bo sung|implement|add|create|build|doi|"
    r"thay doi|cap nhat|nang cap|refactor|"
    r"sua giao dien|sua code|chinh sua|remove|delete|update)\b"
)
_DEBUG_QUESTION = re.compile(
    r"\b(loi|error|fails|failing|broken|khong dung|khong ra|"
    r"vi sao|tai sao|why)\b"
)
_CODE_QUESTION = re.compile(
    r"\b(giai thich.*(code|doan|ham)|phan tich|code nay lam gi|"
    r"doan nay lam gi|ham nay lam gi|how does|what does|explain|review)\b"
)
_PROJECT_QUESTION = re.compile(
    r"\b(project|du an|kien truc|cau truc|dependency|dependencies|"
    r"phu thuoc|cac file|nhieu file|workspace)\b"
)
_DATE_TIME_QUESTION = re.compile(
    r"\b(nay la thu may|hom nay (la )?thu may|hom nay la ngay nao|"
    r"ngay hom nay|bay gio may gio|may gio roi|"
    r"what day is it|what time is it|what is the date)\b"
)
_GENERAL_CONVERSATION = re.compile(
    r"\b(tro chuyen|noi chuyen|so thich|tam su|ke chuyen|"
    r"thong tin ve|tell me about|talk about|chat about)\b"
)
_WEATHER_QUESTION = re.compile(
    r"\b(thoi tiet|weather|forecast|du bao thoi tiet)\b"
)
_LOCATION_RESPONSE = re.compile(
    r"^(toi|minh|em|anh|chi|ban|chung toi|gia dinh toi)\s+o\s+\S+"
)


def route_intent(debug_case: DebugCase) -> AnalysisIntent:
    message = normalize_message(debug_case.user_message)

    if message in _SOCIAL_MESSAGES:
        return AnalysisIntent.SOCIAL

    if _WEATHER_QUESTION.search(message):
        return AnalysisIntent.WEATHER

    if _is_weather_location_follow_up(debug_case):
        return AnalysisIntent.WEATHER

    if _LOCATION_RESPONSE.search(message):
        return AnalysisIntent.WEATHER

    if _DATE_TIME_QUESTION.search(message):
        return AnalysisIntent.DATE_TIME

    if _GENERAL_CONVERSATION.search(message):
        return AnalysisIntent.GENERAL

    if _EXPLICIT_DEBUG.search(message):
        return AnalysisIntent.DEBUG

    informational_more = re.search(
        r"\b(tim hieu them|biet them|noi them|hoc them)\b",
        message,
    )
    if _FEATURE_REQUEST.search(message) and not informational_more:
        return AnalysisIntent.FEATURE_REQUEST

    if _PROJECT_QUESTION.search(message):
        return AnalysisIntent.PROJECT_QUESTION

    if _DEBUG_QUESTION.search(message):
        return AnalysisIntent.DEBUG

    if (
        debug_case.parsed_error is not None
        or bool(debug_case.terminal_log and debug_case.terminal_log.strip())
    ):
        return AnalysisIntent.DEBUG

    if _CODE_QUESTION.search(message):
        return AnalysisIntent.CODE_QUESTION

    return AnalysisIntent.GENERAL


def _is_weather_location_follow_up(debug_case: DebugCase) -> bool:
    history = debug_case.conversation_history
    if not history or history[-1].role != "assistant":
        return False

    assistant_message = normalize_message(history[-1].content)
    if not (
        "thanh pho" in assistant_message
        or "khu vuc" in assistant_message
        or "location" in assistant_message
    ):
        return False

    previous_weather_question = any(
        item.role == "user"
        and _WEATHER_QUESTION.search(normalize_message(item.content))
        for item in history[:-1]
    )
    current_message = normalize_message(debug_case.user_message)
    return (
        previous_weather_question
        and bool(current_message)
        and len(current_message.split()) <= 8
        and not _FEATURE_REQUEST.search(current_message)
    )
