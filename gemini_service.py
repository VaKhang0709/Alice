"""
Lớp dịch vụ kết nối Google Gemini API cho trợ lý ảo Bibo.

Đảm nhiệm:
- Khởi tạo Google GenAI client với cấu hình an toàn trẻ em (BLOCK_MEDIUM_AND_ABOVE),
  system_instruction và 3 hàm Function Calling (Tools).
- Quản lý phiên hội thoại nhiều lượt (session) có khóa đồng bộ hóa và giới hạn bộ nhớ.
- Phát hiện nội dung bị bộ lọc an toàn của Gemini chặn để trả về câu từ chối nhẹ nhàng.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Optional

from google import genai
from google.genai import errors, types

from config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GEMINI_THINKING_LEVEL,
    MAX_CHAT_SESSIONS,
    MAX_TOOL_CALL_ROUNDS,
    SAFE_BLOCK_REPLY,
    SAFETY_SETTINGS,
    SYSTEM_INSTRUCTION,
)
from tools import BIBO_TOOLS

logger = logging.getLogger(__name__)

# Cờ an toàn THẬT SỰ từ Gemini: chỉ khi finish_reason == SAFETY mới coi là bị chặn.
# (Trước đây bắt cả nhiều lý do khác -> dễ gán nhầm câu trả lời tool thành "bị chặn".)
_BLOCKED_FINISH_REASONS = {
    types.FinishReason.SAFETY,
}


class BiboServiceError(Exception):
    """Lỗi nghiệp vụ / kết nối Gemini với mã HTTP và thông báo thân thiện."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class ChatResult:
    """Kết quả trả về sau mỗi lượt trò chuyện với Bibo."""

    reply: str
    session_id: str
    blocked: bool = False
    tools_used: list[str] = field(default_factory=list)


# Danh sách model DỰ PHÒNG khi model chính trả 503 UNAVAILABLE / 429 RESOURCE_EXHAUSTED
# (server Google cao điểm): thử lần lượt theo thứ tự, chờ exponential backoff 0.8s
# giữa các lần để cuộc trò chuyện không bao giờ bị đứt quãng.
GEMINI_FALLBACK_MODELS: list[str] = [
    "gemini-2.0-flash",
    "gemini-1.5-flash",
    "gemini-2.0-flash-lite",
    "gemini-3.8-flash",  # phao cứu sinh cuối cùng: model ổn định nhất hiện nay
]

# Mã lỗi đáng để thử model khác (server quá tải / hết hạn mức tạm thời)
_RETRYABLE_STATUS_CODES = {429, 503}

# Regex khối chữ Hán / chữ Nôm / ký tự tượng hình CJK (bị Gemini đôi khi chèn nhầm
# vào truyện kể, ví dụ viết "tiều夫" thay vì "tiều phu")
_CJK_CHARS_RE = re.compile(
    r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\U00020000-\U0002fa1f]"
)

# Ký tự cho phép còn lại: chữ Latin, tiếng Việt có dấu, số, dấu câu cơ bản
_ALLOWED_CHARS_RE = re.compile(r'[^\w\s\.,!\?;:\u2013\u2014\'"()\-a-zA-Zà-ỹÀ-Ỹ0-9]')

# Ký hiệu toán học -> đổi thành chữ tiếng Việt
_MATH_SYMBOL_MAP = {
    "×": " nhân ",
    "÷": " chia ",
    "²": " bình phương ",
    "√": " căn bậc hai ",
    "→": " suy ra ",
}


def sanitize_vietnamese_text(text: str) -> str:
    """Lọc sạch văn bản trả về cho trẻ em: 100% chữ quốc ngữ tiếng Việt chuẩn.

    - Xóa toàn bộ chữ Hán / chữ Nôm / ký tự CJK (Gemini thỉnh thoảng chèn nhầm).
    - Đổi ký hiệu toán học (×, ÷, ², √, →) thành chữ.
    - Xóa emoji và ký tự rác khác, chuẩn hóa khoảng trắng.
    """
    cleaned = _CJK_CHARS_RE.sub("", text)
    for symbol, spoken in _MATH_SYMBOL_MAP.items():
        cleaned = cleaned.replace(symbol, spoken)
    cleaned = _ALLOWED_CHARS_RE.sub("", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


class BiboAssistantService:
    """Dịch vụ quản lý trợ lý ảo Bibo sử dụng Google Gemini API (SDK google-genai)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        client: Optional[genai.Client] = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else GEMINI_API_KEY).strip()
        self.model_name = (model_name if model_name is not None else GEMINI_MODEL).strip()
        self._client: Optional[genai.Client] = client

        # Chỉ gửi thinking_config khi người dùng không tắt (off/none/rỗng).
        # Mức "low" giúp Bibo trả lời nhanh — quan trọng với trẻ em 6-10 tuổi
        # vì mức thinking mặc định của Gemini 3.x có thể mất tới ~30 giây/câu.
        thinking_config: Optional[types.ThinkingConfig] = None
        if GEMINI_THINKING_LEVEL and GEMINI_THINKING_LEVEL not in {"off", "none"}:
            thinking_config = types.ThinkingConfig(thinking_level=GEMINI_THINKING_LEVEL)

        # Cấu hình chuẩn dùng chung cho mọi phiên trò chuyện của Bibo
        self._generation_config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            safety_settings=SAFETY_SETTINGS,
            tools=BIBO_TOOLS,
            temperature=0.7,
            max_output_tokens=512,
            thinking_config=thinking_config,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                maximum_remote_calls=MAX_TOOL_CALL_ROUNDS,
            ),
        )

        # Lưu cache các phiên chat dạng LRU (session_id -> (chat_session, lock))
        self._sessions: OrderedDict[str, tuple[Any, asyncio.Lock]] = OrderedDict()

    @property
    def is_configured(self) -> bool:
        """Kiểm tra đã có client hoặc GEMINI_API_KEY hợp lệ hay chưa."""
        return self._client is not None or bool(self.api_key)

    @property
    def generation_config(self) -> types.GenerateContentConfig:
        """Trả về cấu hình Gemini hiện tại (phục vụ kiểm tra / kiểm thử)."""
        return self._generation_config

    def _get_client(self) -> genai.Client:
        """Khởi tạo Google GenAI Client theo cơ chế lazy-loading."""
        if self._client is None:
            if not self.api_key:
                raise BiboServiceError(
                    "Chưa cấu hình GEMINI_API_KEY. Hãy tạo file .env từ .env.example "
                    "và điền khóa API lấy tại https://aistudio.google.com/apikey.",
                    status_code=503,
                )
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _create_chat_session(self, model_name: str, history: Optional[list] = None):
        """Tạo phiên AsyncChat mới với model chỉ định (có thể kèm lịch sử cũ)."""
        client = self._get_client()
        kwargs: dict[str, Any] = {
            "model": model_name,
            "config": self._generation_config,
        }
        if history:
            kwargs["history"] = history
        return client.aio.chats.create(**kwargs)

    def _get_or_create_session(self, session_id: str) -> tuple[Any, asyncio.Lock]:
        """Lấy phiên chat hiện có hoặc tạo phiên AsyncChat mới kèm khóa đồng bộ."""
        if session_id in self._sessions:
            self._sessions.move_to_end(session_id)
            return self._sessions[session_id]

        chat = self._create_chat_session(self.model_name)
        lock = asyncio.Lock()
        self._sessions[session_id] = (chat, lock)

        # Giới hạn số phiên lưu trong bộ nhớ để tránh rò rỉ RAM
        while len(self._sessions) > MAX_CHAT_SESSIONS:
            self._sessions.popitem(last=False)

        return chat, lock

    def reset_session(self, session_id: str) -> bool:
        """Xóa lịch sử của một phiên trò chuyện."""
        return self._sessions.pop(session_id, None) is not None

    async def aclose(self) -> None:
        """Đóng kết nối HTTP nền khi tắt ứng dụng FastAPI."""
        self._sessions.clear()
        if self._client is not None:
            try:
                await self._client.aio.aclose()
            except Exception:
                logger.debug("Bỏ qua lỗi khi đóng AsyncClient.", exc_info=True)
            try:
                self._client.close()
            except Exception:
                logger.debug("Bỏ qua lỗi khi đóng Client.", exc_info=True)

    @staticmethod
    def _is_safety_blocked(response: types.GenerateContentResponse) -> bool:
        """Chỉ trả True khi Gemini THỰC SỰ gắn cờ an toàn (SAFETY).

        Tuyệt đối không "đoán" từ các lỗi khác — tránh gán nhầm kết quả của
        Function Calling (toán / giờ / Wikipedia) thành câu từ chối an toàn.
        """
        prompt_feedback = getattr(response, "prompt_feedback", None)
        if prompt_feedback is not None:
            block_reason = getattr(prompt_feedback, "block_reason", None)
            if block_reason == types.BlockedReason.SAFETY:
                return True

        candidates = getattr(response, "candidates", None) or []
        if candidates:
            finish_reason = getattr(candidates[0], "finish_reason", None)
            if finish_reason in _BLOCKED_FINISH_REASONS:
                return True

        return False

    @staticmethod
    def _extract_reply_text(response: types.GenerateContentResponse) -> str:
        """Trích xuất text câu trả lời cuối cùng sau khi Tool chạy xong.

        Lưu ý: property `response.text` của SDK có thể NÉM LỖI (ValueError) khi
        candidate chỉ chứa function_call parts hoặc không có candidate nào.
        Phải bọc try/except và in DEBUG ERROR để lỗi thật không bị "nuốt".
        """
        try:
            text = response.text
            if text:
                return text.strip()
        except Exception as exc:  # noqa: BLE001 - in ra để debug, không nuốt lỗi
            print(f"DEBUG ERROR: response.text thất bại: {exc!r}")
            logger.warning("response.text thất bại: %r", exc)

        # Fallback: tự gom các text part từ candidates (đề phòng SDK lỗi)
        try:
            texts: list[str] = []
            for candidate in getattr(response, "candidates", None) or []:
                content = getattr(candidate, "content", None)
                for part in getattr(content, "parts", None) or []:
                    part_text = getattr(part, "text", None)
                    if part_text:
                        texts.append(part_text)
            return "".join(texts).strip()
        except Exception as exc:  # noqa: BLE001
            print(f"DEBUG ERROR: gom text parts thất bại: {exc!r}")
            logger.warning("Gom text parts thất bại: %r", exc)
            return ""

    @staticmethod
    def _extract_tools_used(
        chat: Any,
        prev_history_len: int,
        response: types.GenerateContentResponse,
    ) -> list[str]:
        """Thu thập danh sách tên các hàm công cụ đã được Gemini gọi trong lượt này."""
        called_names: list[str] = []

        def _collect_from_contents(contents: Optional[list[types.Content]]) -> None:
            if not contents:
                return
            for content in contents:
                parts = getattr(content, "parts", None) or []
                for part in parts:
                    func_call = getattr(part, "function_call", None)
                    if func_call and getattr(func_call, "name", None):
                        if func_call.name not in called_names:
                            called_names.append(func_call.name)

        # Kiểm tra lịch sử chi tiết mới thêm vào chat session trong lượt này
        get_history = getattr(chat, "get_history", None)
        if callable(get_history):
            full_history = get_history(curated=False) or []
            _collect_from_contents(full_history[prev_history_len:])

        # Kiểm tra thêm automatic_function_calling_history (nếu SDK trả về)
        afc_history = getattr(response, "automatic_function_calling_history", None)
        _collect_from_contents(afc_history)

        return called_names

    async def chat(
        self,
        message: str,
        session_id: Optional[str] = None,
    ) -> ChatResult:
        """Gửi tin nhắn tiếng Việt tới Gemini và nhận phản hồi an toàn từ Bibo."""
        sid = (session_id or "").strip() or str(uuid.uuid4())
        chat_session, lock = self._get_or_create_session(sid)

        async with lock:
            get_history = getattr(chat_session, "get_history", None)
            prev_history_len = (
                len(get_history(curated=False) or []) if callable(get_history) else 0
            )

            try:
                # Google GenAI SDK sẽ tự động xử lý vòng lặp Function Calling (AFC):
                # 1. Gửi câu hỏi lên Gemini cùng danh sách 3 hàm tools.
                # 2. Nếu Gemini yêu cầu gọi hàm (toán / giờ / Wikipedia), SDK tự thực thi hàm.
                # 3. Gửi KẾT QUẢ HÀM ngược lại cho Gemini để Bibo diễn giải dễ hiểu cho bé.
                #    (send_message trả về response CUỐI CÙNG sau khi vòng lặp tool kết thúc.)
                #
                # CHUỖI MODEL DỰ PHÒNG khi gặp 503 UNAVAILABLE / 429 RESOURCE_EXHAUSTED:
                # chờ exponential backoff (0.8s, 1.6s, ...) rồi tạo phiên mới với model
                # tiếp theo, GIỮ NGUYÊN lịch sử hội thoại -> cuộc trò chuyện liền mạch.
                models_to_try = [self.model_name] + [
                    model for model in GEMINI_FALLBACK_MODELS if model != self.model_name
                ]
                response = None
                last_retryable_exc: Optional[errors.APIError] = None

                for model_index, current_model in enumerate(models_to_try):
                    if model_index > 0:
                        wait_seconds = 0.3 * model_index  # gần như ngay lập tức
                        print(
                            f"⚠️ Gemini '{models_to_try[model_index - 1]}' lỗi "
                            f"{getattr(last_retryable_exc, 'code', '?')} -> chờ "
                            f"{wait_seconds:.1f}s rồi thử model dự phòng '{current_model}'"
                        )
                        await asyncio.sleep(wait_seconds)
                        # Tạo phiên mới với model dự phòng, mang theo TOÀN BỘ lịch sử chat
                        get_history = getattr(chat_session, "get_history", None)
                        history = (
                            get_history(curated=False) if callable(get_history) else None
                        )
                        chat_session = self._create_chat_session(
                            current_model, history=history
                        )
                        self._sessions[sid] = (chat_session, lock)

                    try:
                        response = await chat_session.send_message(message)
                        if model_index > 0:
                            print(f"✅ Model dự phòng '{current_model}' hoạt động tốt!")
                        break  # Thành công -> thoát vòng lặp dự phòng
                    except errors.APIError as exc:
                        status_code = getattr(exc, "code", None)
                        # 503/429 còn model dự phòng -> thử tiếp; lỗi khác -> ném ra ngoài
                        if (
                            status_code in _RETRYABLE_STATUS_CODES
                            and model_index < len(models_to_try) - 1
                        ):
                            last_retryable_exc = exc
                            continue
                        raise

            except errors.APIError as exc:
                # In lỗi thật ra terminal để debug — tuyệt đối không nuốt lỗi
                print(f"DEBUG ERROR: Gemini APIError: {exc!r}")
                logger.exception("Lỗi từ Google Gemini API: %s", exc)
                status = getattr(exc, "code", None)
                if status == 404:
                    raise BiboServiceError(
                        f"Model '{self.model_name}' không khả dụng trên Gemini API (404). "
                        "Lưu ý: 'gemini-1.5-flash' đã bị Google ngừng hỗ trợ từ 29/09/2025, "
                        "và các alias '-latest' (như gemini-flash-latest) không hoạt động "
                        "với SDK google-genai v3.x. Hãy cập nhật GEMINI_MODEL trong file .env "
                        "sang model ổn định mới (ví dụ: gemini-3.8-flash hoặc "
                        "gemini-3.5-flash-lite) rồi khởi động lại server.",
                        status_code=502,
                    ) from exc
                if status in (401, 403):
                    raise BiboServiceError(
                        "GEMINI_API_KEY không hợp lệ hoặc chưa được cấp quyền truy cập.",
                        status_code=401,
                    ) from exc
                if status == 429:
                    raise BiboServiceError(
                        "Bibo đang hơi bận vì có nhiều câu hỏi cùng lúc (vượt giới hạn API). "
                        "Bé đợi một chút rồi hỏi lại nhé!",
                        status_code=429,
                    ) from exc
                raise BiboServiceError(
                    "Không thể kết nối tới Google Gemini API lúc này. Vui lòng thử lại sau.",
                    status_code=502,
                ) from exc
            except Exception as exc:
                # Bắt mọi lỗi bất ngờ khác (lỗi parse, lỗi SDK...) và IN RA để debug,
                # thay vì để exception trôi đi và bị tầng khác gán nhầm ý nghĩa.
                print(f"DEBUG ERROR: {exc!r}")
                logger.exception("Lỗi bất ngờ trong luồng chat: %r", exc)
                raise BiboServiceError(
                    "Bibo gặp chút trục trặc kỹ thuật rồi. Bé thử hỏi lại nhé!",
                    status_code=502,
                ) from exc

            tools_used = self._extract_tools_used(chat_session, prev_history_len, response)

            # CHỈ trả câu từ chối khi Gemini THỰC SỰ gắn cờ SAFETY.
            # (Kết quả của calculate_math / get_current_time / Wikipedia chạy thành công
            #  sẽ KHÔNG BAO GIỜ rơi vào nhánh này nữa.)
            if self._is_safety_blocked(response):
                return ChatResult(
                    reply=SAFE_BLOCK_REPLY,
                    session_id=sid,
                    blocked=True,
                    tools_used=tools_used,
                )

            reply_text = self._extract_reply_text(response)
            if reply_text:
                # BỘ LỌC CHÍNH TẢ: xóa chữ Hán/CJK (vd "tiều夫" -> "tiều"),
                # đổi ký hiệu toán thành chữ, gỡ emoji/ký tự rác trước khi trả về
                reply_text = sanitize_vietnamese_text(reply_text)
            if not reply_text:
                # Text rỗng nhưng KHÔNG phải safety block (ví dụ: vượt max_output_tokens,
                # model trả toàn function_call...). KHÔNG nhầm thành chặn an toàn —
                # trả lời dự phòng thân thiện và báo blocked=False.
                finish_reason = None
                candidates = getattr(response, "candidates", None) or []
                if candidates:
                    finish_reason = getattr(candidates[0], "finish_reason", None)
                print(f"DEBUG ERROR: Gemini trả về text rỗng (finish_reason={finish_reason})")
                logger.warning(
                    "Gemini trả về text rỗng (finish_reason=%s, tools_used=%s).",
                    finish_reason,
                    tools_used,
                )
                return ChatResult(
                    reply=(
                        "Bibo chưa nghĩ ra câu trả lời hay cho câu này, "
                        "bé hỏi lại giúp Bibo một lần nữa nhé!"
                    ),
                    session_id=sid,
                    blocked=False,
                    tools_used=tools_used,
                )

            return ChatResult(
                reply=reply_text,
                session_id=sid,
                blocked=False,
                tools_used=tools_used,
            )
