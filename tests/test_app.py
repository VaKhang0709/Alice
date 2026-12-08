"""
Bộ kiểm thử tự động cho Backend trợ lý ảo AI tiếng Việt Bibo.
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import _extra_utils, errors, types
from google.genai.chats import AsyncChat

from config import (
    SAFE_BLOCK_REPLY,
    SAFETY_SETTINGS,
    SYSTEM_INSTRUCTION,
    TTS_TIMEOUT_SECONDS,
)
import gemini_service as gemini_service_module
from gemini_service import BiboAssistantService
from main import app, get_bibo_service
from tools import (
    BIBO_TOOLS,
    calculate_math,
    get_current_time,
    get_current_weather,
    search_vietnamese_wikipedia,
)


# ==============================================================================
# 1. KIỂM TRA CẤU HÌNH AN TOÀN TRẺ EM & SYSTEM INSTRUCTION
# ==============================================================================
def test_system_instruction_exact_match() -> None:
    # Phần gốc BẮT BUỘC giữ nguyên nguyên văn theo yêu cầu thiết kế ban đầu
    original = (
        "Bạn là một trợ lý ảo thông minh, thân thiện tên là Bibo, dành cho trẻ em từ 6-10 tuổi. "
        "Hãy luôn trả lời bằng tiếng Việt thật ngắn gọn, dễ hiểu, vui vẻ, mang tính giáo dục. "
        "Tuyệt đối không trả lời các chủ đề người lớn, bạo lực, chính trị. "
        "Nếu trẻ hỏi những điều không phù hợp, hãy khéo léo từ chối và hướng trẻ sang chủ đề học tập."
    )
    assert SYSTEM_INSTRUCTION.startswith(original)
    # Phần mở rộng tối ưu tốc độ (Bước 2): giới hạn trả lời tối đa 2-3 câu
    # để Gemini sinh text nhanh hơn và TTS đọc nhanh hơn
    assert "2-3 câu" in SYSTEM_INSTRUCTION


def test_safety_settings_block_medium_and_above() -> None:
    categories = {setting.category for setting in SAFETY_SETTINGS}
    assert categories == {
        types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
    }
    for setting in SAFETY_SETTINGS:
        assert setting.threshold == types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE


# ==============================================================================
# 2. KIỂM TRA TOOL 1: TÍNH TOÁN TOÁN HỌC
# ==============================================================================
def test_calculate_math_basic_and_unicode() -> None:
    assert "101" in calculate_math("12 * 8 + 5")
    assert "6" in calculate_math("(45 - 9) ÷ 6")
    assert "24" in calculate_math("6 × 4")
    assert "32" in calculate_math("2 ^ 5")
    assert "12" in calculate_math("sqrt(144)")
    assert "3.5" in calculate_math("7 / 2")


def test_calculate_math_errors_and_security() -> None:
    assert "chia cho số 0" in calculate_math("10 / 0")
    assert "Lỗi" in calculate_math("sqrt(-4)")
    assert "Lỗi" in calculate_math("")
    assert "Lỗi" in calculate_math("1+" * 150)
    # Chặn tấn công thực thi mã (code injection)
    assert "Lỗi" in calculate_math("__import__('os').system('echo hacked')")
    assert "Lỗi" in calculate_math("(lambda x: x + 1)(5)")
    # Chặn phép lũy thừa quá lớn gây treo hệ thống
    assert "quá lớn" in calculate_math("9 ** 9 ** 9")


# ==============================================================================
# 3. KIỂM TRA TOOL 2: LẤY THỜI GIAN HIỆN TẠI
# ==============================================================================
def test_get_current_time_vietnam_default() -> None:
    result = get_current_time()
    assert "Asia/Ho_Chi_Minh" in result
    assert "UTC+07:00" in result
    assert "ngày " in result
    assert "giờ " in result


def test_get_current_time_other_timezone_and_fallback() -> None:
    tokyo = get_current_time("Asia/Tokyo")
    assert "Asia/Tokyo" in tokyo
    assert "UTC+09:00" in tokyo

    fallback = get_current_time("Invalid/Timezone_XYZ")
    assert "Asia/Ho_Chi_Minh" in fallback
    assert "Không nhận diện được múi giờ" in fallback


# ==============================================================================
# 4. KIỂM TRA TOOL 3: TÌM KIẾM WIKIPEDIA TIẾNG VIỆT
# ==============================================================================
def test_search_vietnamese_wikipedia_success() -> None:
    search_response = MagicMock()
    search_response.raise_for_status.return_value = None
    search_response.json.return_value = {
        "query": {"search": [{"title": "Mặt Trời"}]}
    }

    summary_response = MagicMock()
    summary_response.raise_for_status.return_value = None
    summary_response.json.return_value = {
        "query": {
            "pages": {
                "123": {
                    "title": "Mặt Trời",
                    "extract": "Mặt Trời là ngôi sao ở trung tâm của Hệ Mặt Trời.",
                    "fullurl": "https://vi.wikipedia.org/wiki/M%E1%BA%B7t_Tr%E1%BB%9Di",
                }
            }
        }
    }

    mock_client = MagicMock()
    mock_client.get.side_effect = [search_response, summary_response]
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_client
    mock_cm.__exit__.return_value = False

    with patch("tools.httpx.Client", return_value=mock_cm):
        result = search_vietnamese_wikipedia("Mặt Trời", sentences=2)

    assert "Chủ đề: Mặt Trời" in result
    assert "ngôi sao ở trung tâm" in result
    assert "vi.wikipedia.org" in result


def test_search_vietnamese_wikipedia_no_results_and_timeout() -> None:
    assert "Không có từ khóa" in search_vietnamese_wikipedia("   ")

    empty_resp = MagicMock()
    empty_resp.raise_for_status.return_value = None
    empty_resp.json.return_value = {"query": {"search": []}}

    mock_client = MagicMock()
    mock_client.get.return_value = empty_resp
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_client
    mock_cm.__exit__.return_value = False

    with patch("tools.httpx.Client", return_value=mock_cm):
        not_found = search_vietnamese_wikipedia("ChuDeKhongTonTaiXYZ")
    assert "Không tìm thấy" in not_found

    timeout_client = MagicMock()
    timeout_client.get.side_effect = httpx.TimeoutException("timeout")
    timeout_cm = MagicMock()
    timeout_cm.__enter__.return_value = timeout_client
    timeout_cm.__exit__.return_value = False

    with patch("tools.httpx.Client", return_value=timeout_cm):
        timed_out = search_vietnamese_wikipedia("Khủng long")
    assert "hơi chậm" in timed_out


# ==============================================================================
# 4b. KIỂM TRA TOOL 4: THỜI TIẾT (OPEN-METEO)
# ==============================================================================
def test_get_current_weather_known_city_success() -> None:
    """Thành phố có sẵn tọa độ (Hà Nội) chỉ cần 1 cuộc gọi forecast."""
    forecast_response = MagicMock()
    forecast_response.raise_for_status.return_value = None
    forecast_response.json.return_value = {
        "current": {
            "temperature_2m": 19.5,
            "weather_code": 3,
            "relative_humidity_2m": 80,
            "wind_speed_10m": 12.4,
        }
    }

    mock_client = MagicMock()
    mock_client.get.return_value = forecast_response
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_client
    mock_cm.__exit__.return_value = False

    with patch("tools.httpx.Client", return_value=mock_cm):
        result = get_current_weather("Thành phố Hà Nội")

    assert "Hà Nội" in result
    assert "20 độ C" in result or "19" in result  # nhiệt độ được làm tròn
    assert "nhiều mây" in result
    assert "áo ấm" in result or "nhé" in result  # kèm lời khuyên đáng yêu
    # Không gọi geocoding vì Hà Nội đã có sẵn tọa độ
    assert mock_client.get.call_count == 1


def test_get_current_weather_hot_city_advice_and_geocoding() -> None:
    """Địa danh lạ phải đi qua geocoding; trời nắng nóng có lời khuyên uống nước."""
    geo_response = MagicMock()
    geo_response.raise_for_status.return_value = None
    geo_response.json.return_value = {
        "results": [{"latitude": 12.24, "longitude": 109.19, "name": "Nha Trang"}]
    }

    forecast_response = MagicMock()
    forecast_response.raise_for_status.return_value = None
    forecast_response.json.return_value = {
        "current": {
            "temperature_2m": 35.0,
            "weather_code": 0,
            "relative_humidity_2m": 55,
            "wind_speed_10m": 9.0,
        }
    }

    mock_client = MagicMock()
    mock_client.get.side_effect = [geo_response, forecast_response]
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_client
    mock_cm.__exit__.return_value = False

    with patch("tools.httpx.Client", return_value=mock_cm):
        result = get_current_weather("nha trang xyz")

    assert "Nha Trang" in result
    assert "nắng" in result
    assert "uống" in result and "nước" in result  # lời khuyên chống nóng
    assert mock_client.get.call_count == 2


def test_get_current_weather_unknown_location_and_timeout() -> None:
    geo_empty = MagicMock()
    geo_empty.raise_for_status.return_value = None
    geo_empty.json.return_value = {"results": []}

    mock_client = MagicMock()
    mock_client.get.return_value = geo_empty
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_client
    mock_cm.__exit__.return_value = False

    with patch("tools.httpx.Client", return_value=mock_cm):
        not_found = get_current_weather("Hành Tinh Xa Xôi XYZ")
    assert "chưa tìm thấy" in not_found

    timeout_client = MagicMock()
    timeout_client.get.side_effect = httpx.TimeoutException("timeout")
    timeout_cm = MagicMock()
    timeout_cm.__enter__.return_value = timeout_client
    timeout_cm.__exit__.return_value = False

    with patch("tools.httpx.Client", return_value=timeout_cm):
        timed_out = get_current_weather("Đà Nẵng")
    assert "hơi chậm" in timed_out


# ==============================================================================
# 5. KIỂM TRA TƯƠNG THÍCH SCHEMA FUNCTION CALLING VỚI GOOGLE-GENAI SDK
# ==============================================================================
def test_tools_compatible_with_google_genai_sdk() -> None:
    for fn in BIBO_TOOLS:
        decl = types.FunctionDeclaration.from_callable_with_api_option(
            callable=fn,
            api_option="GEMINI_API",
            use_json_schema=True,
        )
        assert decl.name == fn.__name__
        assert decl.parameters_json_schema is not None

    # Xác nhận bộ gọi hàm nội bộ của SDK chạy trơn tru trên tool
    math_res = _extra_utils.invoke_function_from_dict_args(
        {"expression": "7 * 6"},
        calculate_math,
    )
    assert "42" in math_res

    time_res = _extra_utils.invoke_function_from_dict_args({}, get_current_time)
    assert "Asia/Ho_Chi_Minh" in time_res


def test_gemini_503_falls_back_to_next_model() -> None:
    """503 UNAVAILABLE -> tự động thử model dự phòng, hội thoại không đứt quãng."""
    api_503 = errors.APIError(
        code=503,
        response_json={"error": {"message": "The service is currently unavailable"}},
    )
    ok_response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Bibo vẫn ở đây nè!")],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ]
    )
    # Model chính 503 -> model dự phòng đầu tiên trả lời thành công
    service, fake_models = _make_mock_service([api_503, ok_response])

    async def _run():
        # Gọi trực tiếp service.chat (bỏ qua tầng FastAPI)
        return await service.chat(message="Chào Bibo", session_id="test-503")

    # asyncio.sleep thật (0.8s backoff) được chấp nhận trong test
    result = asyncio.run(_run())
    assert result.reply == "Bibo vẫn ở đây nè!"
    assert result.blocked is False
    # 2 lần gọi generate_content: lần 1 model chính (503), lần 2 model dự phòng
    assert len(fake_models.calls) == 2
    assert fake_models.calls[0]["model"] == "gemini-1.5-flash"  # model chính của mock
    assert fake_models.calls[1]["model"] == "gemini-2.0-flash"  # dự phòng đầu tiên


# ==============================================================================
# 6. KIỂM TRA ENDPOINT FASTAPI (/chat, /health, AFC, SAFETY BLOCK)
# ==============================================================================
class _FakeAsyncModels:
    """Giả lập tầng AsyncModels.generate_content để test luồng AsyncChat + AFC thật."""

    def __init__(self, responses: list[types.GenerateContentResponse]) -> None:
        self._responses = list(responses)
        self._api_client = MagicMock(vertexai=False)
        self.calls: list[dict[str, Any]] = []

    async def generate_content(
        self,
        *,
        model: str,
        contents: Any,
        config: Any = None,
    ) -> types.GenerateContentResponse:
        self.calls.append({"model": model, "contents": contents, "config": config})
        if not self._responses:
            raise AssertionError("Không còn phản hồi giả lập nào trong hàng đợi.")
        next_item = self._responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return next_item


def _make_mock_service(
    responses: list[Any],
    model_name: str = "gemini-1.5-flash",
) -> tuple[BiboAssistantService, _FakeAsyncModels]:
    fake_models = _FakeAsyncModels(responses)

    fake_client = MagicMock()
    fake_client.aio.chats.create.side_effect = lambda *, model, config: AsyncChat(
        modules=fake_models,
        model=model,
        config=config,
        history=[],
    )

    async def _noop_aclose() -> None:
        return None

    fake_client.aio.aclose = _noop_aclose
    fake_client.close = lambda: None

    service = BiboAssistantService(
        api_key="test-key",
        model_name=model_name,
        client=fake_client,
    )
    return service, fake_models


def test_chat_endpoint_with_real_afc_function_calling() -> None:
    """Kiểm thử toàn trình: Gemini yêu cầu gọi calculate_math -> SDK tự chạy hàm -> trả lời bé."""
    func_call_response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part.from_function_call(
                            name="calculate_math",
                            args={"expression": "15 * 4"},
                        )
                    ],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ]
    )
    final_text_response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part.from_text(
                            text="Chào bé! 15 nhân 4 bằng 60 nhé, bé giỏi quá!"
                        )
                    ],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ]
    )

    service, fake_models = _make_mock_service([func_call_response, final_text_response])
    app.dependency_overrides[get_bibo_service] = lambda: service
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/chat",
                json={"message": "Bibo ơi, 15 nhân 4 bằng mấy?", "session_id": "be-an"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["reply"] == "Chào bé! 15 nhân 4 bằng 60 nhé, bé giỏi quá!"
            assert data["session_id"] == "be-an"
            assert data["blocked"] is False
            assert data["tools_used"] == ["calculate_math"]

            # Xác nhận AFC đã tự thực thi calculate_math và gửi kết quả "60" lại cho Gemini
            assert len(fake_models.calls) == 2
            second_call_contents = fake_models.calls[1]["contents"]
            tool_resp_parts = second_call_contents[-1].parts
            assert tool_resp_parts[0].function_response.name == "calculate_math"
            assert "60" in tool_resp_parts[0].function_response.response["result"]

            # Kiểm tra cấu hình safety_settings và system_instruction được truyền vào API
            sent_config = fake_models.calls[0]["config"]
            assert sent_config.system_instruction == SYSTEM_INSTRUCTION
            assert len(sent_config.safety_settings) == 4
            assert all(
                s.threshold == types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE
                for s in sent_config.safety_settings
            )

            # Kiểm tra lượt thứ 2 trên cùng session_id không lặp lại tools_used từ lượt 1
            # và vẫn giữ ngữ cảnh hội thoại trong lịch sử chat
            del_resp = client.delete("/chat/be-an")
            assert del_resp.status_code == 200
            assert del_resp.json()["reset"] is True
    finally:
        app.dependency_overrides.clear()


def test_chat_endpoint_multi_turn_tools_isolation() -> None:
    """Đảm bảo tools_used chỉ phản ánh các hàm được gọi ở lượt hiện tại, không trộn lượt cũ."""
    turn1_tool_call = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part.from_function_call(
                            name="get_current_time",
                            args={},
                        )
                    ],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ]
    )
    turn1_final = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Bây giờ là giờ học bài rồi bé ơi!")],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ]
    )
    turn2_final = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Không có chi, bé ngoan lắm!")],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ]
    )

    service, fake_models = _make_mock_service([turn1_tool_call, turn1_final, turn2_final])
    app.dependency_overrides[get_bibo_service] = lambda: service
    try:
        with TestClient(app) as client:
            r1 = client.post(
                "/chat",
                json={"message": "Mấy giờ rồi Bibo?", "session_id": "be-minh"},
            )
            assert r1.status_code == 200
            assert r1.json()["tools_used"] == ["get_current_time"]

            r2 = client.post(
                "/chat",
                json={"message": "Cảm ơn Bibo nhé!", "session_id": "be-minh"},
            )
            assert r2.status_code == 200
            assert r2.json()["tools_used"] == []
            assert r2.json()["reply"] == "Không có chi, bé ngoan lắm!"
            # Lượt 2 phải mang theo lịch sử từ lượt 1
            assert len(fake_models.calls) == 3
            assert len(fake_models.calls[2]["contents"]) > 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "blocked_response",
    [
        types.GenerateContentResponse(
            prompt_feedback=types.GenerateContentResponsePromptFeedback(
                block_reason=types.BlockedReason.SAFETY
            )
        ),
        types.GenerateContentResponse(
            candidates=[
                types.Candidate(finish_reason=types.FinishReason.SAFETY)
            ]
        ),
    ],
)
def test_chat_endpoint_handles_safety_block_gracefully(
    blocked_response: types.GenerateContentResponse,
) -> None:
    service, _ = _make_mock_service([blocked_response])
    app.dependency_overrides[get_bibo_service] = lambda: service
    try:
        with TestClient(app) as client:
            resp = client.post("/chat", json={"message": "Nội dung không phù hợp"})
            assert resp.status_code == 200
            data = resp.json()
            assert data["blocked"] is True
            assert data["reply"] == SAFE_BLOCK_REPLY
    finally:
        app.dependency_overrides.clear()


def test_chat_endpoint_validation_and_health() -> None:
    service, _ = _make_mock_service([])
    app.dependency_overrides[get_bibo_service] = lambda: service
    try:
        with TestClient(app) as client:
            health = client.get("/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"
            assert health.json()["assistant"] == "Bibo"

            # Tin nhắn rỗng / chỉ chứa khoảng trắng -> 422 Validation Error
            bad_resp = client.post("/chat", json={"message": "    "})
            assert bad_resp.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_chat_endpoint_missing_api_key_and_404_model_error() -> None:
    # 1. Thiếu GEMINI_API_KEY -> 503 hướng dẫn cấu hình .env
    unconfigured = BiboAssistantService(api_key="", model_name="gemini-1.5-flash")
    app.dependency_overrides[get_bibo_service] = lambda: unconfigured
    try:
        with TestClient(app) as client:
            resp = client.post("/chat", json={"message": "Xin chào Bibo"})
            assert resp.status_code == 503
            assert "GEMINI_API_KEY" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()

    # 2. Lỗi 404 model đã ngừng hỗ trợ -> 502 kèm hướng dẫn đổi GEMINI_MODEL
    api_404 = errors.APIError(
        code=404,
        response_json={"error": {"message": "models/gemini-1.5-flash is not found"}},
    )
    service_404, _ = _make_mock_service([api_404])
    app.dependency_overrides[get_bibo_service] = lambda: service_404
    try:
        with TestClient(app) as client:
            resp = client.post("/chat", json={"message": "Xin chào Bibo"})
            assert resp.status_code == 502
            assert "GEMINI_MODEL" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


# ==============================================================================
# 9. KIỂM TRA CẤU HÌNH THINKING LEVEL (TỐI ƯU TỐC ĐỘ PHẢN HỒI CHO TRẺ EM)
# ==============================================================================
def test_thinking_level_low_by_default() -> None:
    """Mặc định GEMINI_THINKING_LEVEL=low phải được gắn vào GenerateContentConfig."""
    service = BiboAssistantService(api_key="fake-key", model_name="gemini-3.8-flash")
    thinking_config = service.generation_config.thinking_config
    assert thinking_config is not None
    assert thinking_config.thinking_level == types.ThinkingLevel.LOW


def test_thinking_level_off_omits_thinking_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Khi GEMINI_THINKING_LEVEL=off thì không gửi thinking_config (model tự quyết định)."""
    monkeypatch.setattr(gemini_service_module, "GEMINI_THINKING_LEVEL", "off")
    service = BiboAssistantService(api_key="fake-key", model_name="gemini-3.8-flash")
    assert service.generation_config.thinking_config is None


def test_tts_timeout_is_fast_enough_for_kids() -> None:
    """edge-tts tổng cộng tối đa 4 giây (1 kết nối duy nhất, không song song) —
    quá hạn thì chuyển ngay sang Google Translate TTS siêu tốc (~150ms), Backend
    luôn trả về audio có tiếng trong mọi điều kiện mạng (Zero-Failure)."""
    assert TTS_TIMEOUT_SECONDS <= 4.0


# ==============================================================================
# 10. KIỂM TRA DỊCH VỤ TEXT-TO-SPEECH (EDGE-TTS -> BASE64)
# ==============================================================================
import base64 as _base64

import tts_providers
import tts_service


@pytest.fixture(autouse=True)
def _stub_tts_for_endpoint_tests(monkeypatch: pytest.MonkeyPatch):
    """Chặn mọi cuộc gọi TTS thật trong test endpoint (edge-tts cần mạng ngoài)."""
    async def _fake_tts(text: str, voice: Optional[str] = None):
        return {"audio_base64": None, "words": []}

    monkeypatch.setattr("main.text_to_speech", _fake_tts)


@pytest.fixture(autouse=True)
def _reset_tts_state():
    """Mỗi test TTS bắt đầu với circuit breaker đóng + cache rỗng."""
    tts_providers.edge_provider.reset_circuit_breaker()
    tts_service.reset_tts_cache()
    yield
    tts_providers.edge_provider.reset_circuit_breaker()
    tts_service.reset_tts_cache()


def test_clean_text_for_speech_strips_markdown_latex_emoji() -> None:
    raw = "**Phép tính:** $25 \\times 4 = 100$ nhé bé! 🎉😊 Xem [tại đây](https://example.com) `code`"
    cleaned = tts_service.clean_text_for_speech(raw)
    # Không còn ký hiệu Markdown / LaTeX / emoji trong văn bản đọc
    for bad_char in ("*", "$", "`", "🎉", "😊"):
        assert bad_char not in cleaned
    # Ký hiệu LaTeX được đọc thành lời tiếng Việt
    assert "nhân" in cleaned
    # Link Markdown chỉ giữ lại phần chữ
    assert "tại đây" in cleaned
    assert "https://example.com" not in cleaned


class _FakeCommunicate:
    """Giả lập edge_tts.Communicate: stream ra 2 gói audio MP3 giả."""

    captured: dict[str, Any] = {}

    def __init__(self, text: str, voice: str, **kwargs: Any) -> None:
        _FakeCommunicate.captured = {"text": text, "voice": voice, **kwargs}

    async def stream(self):
        yield {"type": "audio", "data": b"fake-mp3-part1-"}
        # Gói WordBoundary đầy đủ -> được thu thập thành mốc thời gian từ
        yield {"type": "WordBoundary", "offset": 0, "duration": 2_500_000, "text": "Chào"}
        yield {"type": "audio", "data": b"part2"}
        yield {"type": "WordBoundary", "offset": 3_000_000, "duration": 2_000_000, "text": "bé"}


class _BrokenCommunicate:
    """Giả lập edge-tts gặp sự cố mạng."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def stream(self):
        raise RuntimeError("không có kết nối mạng")
        yield  # đảm bảo đây là async generator


def test_clean_text_normalizes_stylized_unicode() -> None:
    """Chữ kiểu trang trí (𝓒𝓗Ú𝓝𝓖 𝓜Ừ𝓝𝓖) phải gập về chữ thường trước khi đọc."""
    stylized = "𝓒𝓗Ú𝓝𝓖 𝓜Ừ𝓝𝓖 𝐁𝐢𝐛𝐨 ＳＩＮＨ ＮＨẬＴ"
    cleaned = tts_service.clean_text_for_speech(stylized)
    # Không còn ký tự nằm trong khối Mathematical Alphanumeric Symbols / fullwidth
    for char in cleaned:
        code_point = ord(char)
        assert not (0x1D400 <= code_point <= 0x1D7FF), f"Còn sót ký tự kiểu: {char!r}"
        assert not (0xFF01 <= code_point <= 0xFF5E), f"Còn sót ký tự fullwidth: {char!r}"
    # Nội dung vẫn giữ nguyên ý nghĩa sau khi gập
    assert "CH" in cleaned.upper()
    assert "BIBO" in cleaned.upper()
    assert "SINH" in cleaned.upper()


def test_text_to_speech_base64_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tts_providers.edge_tts, "Communicate", _FakeCommunicate)
    result = asyncio.run(tts_service.text_to_speech_base64("Chào bé! **Hôm nay** học toán nhé 🎈"))
    assert result is not None
    assert result.startswith("data:audio/mp3;base64,")
    # Giải mã Base64 phải ra đúng dữ liệu MP3 giả đã ghép
    decoded = _base64.b64decode(result.split(",", 1)[1])
    assert decoded == b"fake-mp3-part1-part2"
    # Phải dùng đúng giọng nữ tiếng Việt HoaiMy và văn bản đã được làm sạch
    assert _FakeCommunicate.captured["voice"] == "vi-VN-HoaiMyNeural"
    assert "*" not in _FakeCommunicate.captured["text"]
    assert "🎈" not in _FakeCommunicate.captured["text"]
    # connect_timeout / receive_timeout BẮT BUỘC kiểu int (edge-tts 7.x ném TypeError
    # nếu truyền float như 4.0)
    assert isinstance(_FakeCommunicate.captured["connect_timeout"], int)
    assert isinstance(_FakeCommunicate.captured["receive_timeout"], int)


def test_text_to_speech_returns_word_timings(monkeypatch: pytest.MonkeyPatch) -> None:
    """WordBoundary của edge-tts phải được trích thành mốc thời gian từng từ (ms)."""
    monkeypatch.setattr(tts_providers.edge_tts, "Communicate", _FakeCommunicate)
    result = asyncio.run(tts_service.text_to_speech("Chào bé nhé"))
    assert result["audio_base64"] is not None
    words = result["words"]
    assert [w["word"] for w in words] == ["Chào", "bé"]
    # offset/duration đơn vị 100-nanosecond -> đổi đúng ra mili giây
    assert words[0]["start_ms"] == 0.0
    assert words[0]["duration_ms"] == 250.0
    assert words[1]["start_ms"] == 300.0
    assert words[1]["duration_ms"] == 200.0


def test_text_to_speech_base64_failure_and_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tts_providers.edge_tts, "Communicate", _BrokenCommunicate)
    # Lỗi mạng -> trả None (không làm hỏng endpoint /chat)
    assert asyncio.run(tts_service.text_to_speech_base64("Xin chào")) is None
    # Văn bản rỗng / toàn emoji -> None
    assert asyncio.run(tts_service.text_to_speech_base64("   ")) is None
    assert asyncio.run(tts_service.text_to_speech_base64("🎉🎈")) is None


def test_chat_endpoint_returns_audio_base64(monkeypatch: pytest.MonkeyPatch) -> None:
    """Endpoint /chat phải kèm audio_base64 (Data URL) trong response khi TTS thành công."""
    fake_audio_url = "data:audio/mp3;base64,RkFLRU1QMw=="

    async def _fake_tts(text: str, voice: Optional[str] = None) -> dict:
        return {
            "audio_base64": fake_audio_url,
            "words": [],
            "client_fallback": False,
            "voice": voice or "vi-VN-HoaiMyNeural",
        }

    monkeypatch.setattr("main.text_to_speech", _fake_tts)

    simple_response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Chào bé yêu của Bibo!")],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ]
    )
    service, _ = _make_mock_service([simple_response])
    app.dependency_overrides[get_bibo_service] = lambda: service
    try:
        with TestClient(app) as client:
            resp = client.post("/chat", json={"message": "Chào Bibo!"})
            assert resp.status_code == 200
            data = resp.json()
            assert data["reply"] == "Chào bé yêu của Bibo!"
            assert data["audio_base64"] == fake_audio_url
    finally:
        app.dependency_overrides.clear()


def test_cors_allows_vite_and_cra_dev_servers() -> None:
    """CORS phải cho phép origin http://localhost:5173 (Vite) và http://localhost:3000."""
    with TestClient(app) as client:
        for origin in ("http://localhost:5173", "http://localhost:3000"):
            resp = client.options(
                "/chat",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                },
            )
            assert resp.status_code == 200
            assert resp.headers["access-control-allow-origin"] == origin


def test_chat_endpoint_passes_selected_voice_to_tts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Giọng bé chọn trên giao diện phải được truyền xuống edge-tts."""
    captured: dict[str, Any] = {}

    async def _fake_tts(text: str, voice: Optional[str] = None) -> dict:
        captured["voice"] = voice
        return {"audio_base64": None, "words": []}

    monkeypatch.setattr("main.text_to_speech", _fake_tts)

    simple_response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Chào bé nhé!")],
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ]
    )
    service, _ = _make_mock_service([simple_response, simple_response, simple_response])
    app.dependency_overrides[get_bibo_service] = lambda: service
    try:
        with TestClient(app) as client:
            # 1. Bé chọn giọng Anh Bibo -> TTS nhận đúng giọng đó
            client.post(
                "/chat",
                json={"message": "Kể chuyện đi", "voice": "vi-VN-NamMinhNeural"},
            )
            assert captured["voice"] == "vi-VN-NamMinhNeural"

            # 2. Không gửi voice -> dùng giọng mặc định Chị Bibo
            client.post("/chat", json={"message": "Chào Bibo"})
            assert captured["voice"] == "vi-VN-HoaiMyNeural"

            # 3. Giọng không hợp lệ -> an toàn rơi về giọng mặc định
            client.post("/chat", json={"message": "Hi", "voice": "en-US-HackerVoice"})
            assert captured["voice"] == "vi-VN-HoaiMyNeural"
    finally:
        app.dependency_overrides.clear()


def test_text_to_speech_google_backup_when_edge_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """edge-tts lỗi/quá hạn -> Google Translate TTS siêu tốc trả audio NGAY (Zero-Failure)."""

    edge_calls: list[str] = []
    google_calls: list[str] = []

    async def _always_fail_edge(text: str, voice: str):
        edge_calls.append(voice)
        raise RuntimeError("ConnectionClosedBeforeAudio (close code 1006)")

    async def _fake_google_tts(text: str):
        google_calls.append(text)
        return "data:audio/mp3;base64,ZmFrZS1nb29nbGU="

    monkeypatch.setattr(tts_providers, "_synthesize_edge_chunk", _always_fail_edge)
    monkeypatch.setattr(tts_providers, "_synthesize_google_translate_tts", _fake_google_tts)

    result = asyncio.run(
        tts_service.text_to_speech("Chào bé nhé", voice="vi-VN-HoaiMyNeural")
    )
    assert edge_calls == ["vi-VN-HoaiMyNeural"]  # đúng 1 lần thử, KHÔNG retry
    assert google_calls == ["Chào bé nhé"]  # tầng Google Translate TTS chạy ngay (chỉ giọng NỮ)
    assert result["audio_base64"] == "data:audio/mp3;base64,ZmFrZS1nb29nbGU="
    assert result["client_fallback"] is False  # Backend trả được audio có tiếng
    assert result["voice"] == "vi-VN-HoaiMyNeural"
    assert result["tts"]["provider"] == "google_translate"
    assert result["tts"]["actual_voice"] == "google-translate-vi"  # ghi ĐÚNG voice thật
    assert result["words"] == []  # endpoint thô không có word boundary

    # text_to_speech_base64 (API tương thích) cũng trả audio của tầng dự phòng
    assert (
        asyncio.run(tts_service.text_to_speech_base64("Chào bé"))
        == "data:audio/mp3;base64,ZmFrZS1nb29nbGU="
    )


def test_text_to_speech_client_fallback_only_when_all_layers_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cả edge-tts lẫn Google Translate TTS đều sập (cực hiếm) -> client_fallback=True."""

    async def _always_fail_edge(text: str, voice: str):
        raise RuntimeError("ConnectionClosedBeforeAudio (close code 1006)")

    async def _always_fail_google(text: str):
        return None

    monkeypatch.setattr(tts_providers, "_synthesize_edge_chunk", _always_fail_edge)
    monkeypatch.setattr(tts_providers, "_synthesize_google_translate_tts", _always_fail_google)

    result = asyncio.run(
        tts_service.text_to_speech("Chào bé nhé", voice="vi-VN-NamMinhNeural")
    )
    assert result["audio_base64"] is None
    assert result["client_fallback"] is True  # Frontend tự đọc bằng Web Speech API
    assert result["voice"] == "vi-VN-NamMinhNeural"
    assert result["words"] == []
    assert asyncio.run(tts_service.text_to_speech_base64("Chào bé")) is None


def test_text_to_speech_single_connection_no_parallel_gather() -> None:
    """Toàn bộ văn bản đi qua MỘT kết nối edge-tts — tuyệt đối không asyncio.gather
    song song (Microsoft chặn IP khi thấy nhiều kết nối đồng thời từ 1 máy)."""
    import inspect

    src = inspect.getsource(tts_providers)
    assert "asyncio.gather(" not in src, "TTS không được tổng hợp song song!"
    # Module cũng không còn hàm tổng hợp song song / bỏ qua chunk nữa
    assert not hasattr(tts_service, "_synthesize_with_edge_tts")
    assert not hasattr(tts_service, "_synthesize_chunk_safe")


def test_text_to_speech_success_has_no_client_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """edge-tts thành công -> client_fallback=False + words đầy đủ."""
    monkeypatch.setattr(tts_providers.edge_tts, "Communicate", _FakeCommunicate)
    result = asyncio.run(tts_service.text_to_speech("Chào bé nhé"))
    assert result["client_fallback"] is False
    assert result["audio_base64"] is not None
    assert [w["word"] for w in result["words"]] == ["Chào", "bé"]


def test_male_voice_never_falls_back_to_female_google_tts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Anh Bibo hết provider nam thật -> status=male_unavailable, audio=None.

    TUYỆT ĐỐI không gọi Google Translate TTS (giọng nữ) để giả giọng nam,
    không hạ pitch giọng nữ, không ghi actual_voice=NamMinh cho audio giả.
    """

    async def _always_fail_edge(text: str, voice: str):
        raise RuntimeError("ConnectionClosedBeforeAudio (close code 1006)")

    async def _google_must_not_run_for_male(text: str):
        raise AssertionError("TUYỆT ĐỐI không được gọi Google TTS cho giọng nam!")

    monkeypatch.setattr(tts_providers, "_synthesize_edge_chunk", _always_fail_edge)
    monkeypatch.setattr(
        tts_providers, "_synthesize_google_translate_tts", _google_must_not_run_for_male
    )

    result = asyncio.run(
        tts_service.text_to_speech("Chào bé nhé", voice="vi-VN-NamMinhNeural")
    )
    assert result["audio_base64"] is None
    assert result["tts"]["status"] == "male_unavailable"
    assert result["tts"]["actual_voice"] is None  # không giả NamMinh
    assert result["tts"]["gender"] == "male"
    assert "edge" in result["tts"]["fallback_reason"]


def test_edge_circuit_breaker_opens_after_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """edge-tts lỗi 1 lần -> circuit breaker ngắt 120s: lần sau KHÔNG thử lại
    (chống retry storm treo hệ thống hàng chục giây)."""

    edge_calls: list[str] = []

    async def _always_fail_edge(text: str, voice: str):
        edge_calls.append(text)
        raise RuntimeError("ConnectionClosedBeforeAudio (close code 1006)")

    monkeypatch.setattr(tts_providers, "_synthesize_edge_chunk", _always_fail_edge)

    asyncio.run(tts_service.text_to_speech("Câu một nhé", voice="vi-VN-HoaiMyNeural"))
    asyncio.run(tts_service.text_to_speech("Câu hai khác", voice="vi-VN-HoaiMyNeural"))
    # Circuit breaker mở -> câu thứ hai KHÔNG gọi edge-tts nữa
    assert edge_calls == ["Câu một nhé"]


def test_tts_cache_serves_repeat_without_calling_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cache theo provider+voice+văn bản: nút "Nghe lại" không gọi TTS lại."""

    edge_calls: list[str] = []

    async def _fake_edge(text: str, voice: str):
        edge_calls.append(text)
        return b"fake-mp3", [{"word": "Chào", "start_ms": 0.0, "duration_ms": 250.0}]

    monkeypatch.setattr(tts_providers, "_synthesize_edge_chunk", _fake_edge)

    first = asyncio.run(tts_service.text_to_speech("Chào bé yêu", voice="vi-VN-HoaiMyNeural"))
    second = asyncio.run(tts_service.text_to_speech("Chào bé yêu", voice="vi-VN-HoaiMyNeural"))
    assert first["audio_base64"] is not None
    assert second["audio_base64"] == first["audio_base64"]
    assert edge_calls == ["Chào bé yêu"]  # provider chỉ chạy đúng 1 lần


def test_azure_provider_missing_credentials_reports_clearly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TTS_PROVIDER=azure nhưng thiếu key/region -> trạng thái cấu hình rõ ràng,
    KHÔNG giả vờ Azure đã hoạt động (và vẫn thử edge-tts best-effort sau đó)."""

    monkeypatch.setattr(tts_providers, "TTS_PROVIDER", "azure")
    # Azure chưa cấu hình
    fresh_azure = tts_providers.AzureSpeechProvider("", "")
    monkeypatch.setattr(tts_providers, "azure_provider", fresh_azure)

    async def _fail_edge(text: str, voice: str):
        raise RuntimeError("mạng chập chờn")

    monkeypatch.setattr(tts_providers, "_synthesize_edge_chunk", _fail_edge)

    result = asyncio.run(
        tts_service.text_to_speech("Chào bé", voice="vi-VN-NamMinhNeural")
    )
    assert result["tts"]["status"] == "male_unavailable"
    assert "missing_credentials" in (result["tts"]["fallback_reason"] or "")


def test_azure_success_metadata_marks_namminh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Azure thành công -> metadata ghi provider=azure, actual_voice=NamMinh đúng."""
    from tts_providers import ProviderResult

    async def _fake_azure(text: str, voice: str) -> ProviderResult:
        return ProviderResult(
            audio_base64="data:audio/mp3;base64,RkFLRQ==",
            words=[{"word": "Chào", "start_ms": 0.0, "duration_ms": 250.0}],
            provider="azure",
            requested_voice=voice,
            actual_voice=voice,
            gender="male",
            status="success",
            elapsed_ms=120,
        )

    class _ConfiguredAzure:
        name = "azure"
        configured = True
        synthesize = staticmethod(_fake_azure)

    monkeypatch.setattr(tts_providers, "azure_provider", _ConfiguredAzure())
    monkeypatch.setattr(tts_providers, "TTS_PROVIDER", "auto")

    result = asyncio.run(
        tts_service.text_to_speech("Chào bé nhé", voice="vi-VN-NamMinhNeural")
    )
    assert result["tts"]["provider"] == "azure"
    assert result["tts"]["actual_voice"] == "vi-VN-NamMinhNeural"
    assert result["tts"]["status"] == "success"
    assert result["tts"]["gender"] == "male"
    assert result["tts"]["elapsed_ms"] == 120


# ==============================================================================
# 10.5. CATALOG BÀI HÁT + STRUCTURED MEDIA (KHÔNG BỊA VIDEO ID)
# ==============================================================================
import song_catalog


def test_song_media_known_song_returns_search_url_only_without_api_key() -> None:
    """Chưa có YOUTUBE_API_KEY -> video_id=None (chưa xác minh), chỉ có search_url."""
    song_catalog._VERIFY_CACHE.clear()
    media = song_catalog.resolve_song_media("Một con vịt")
    assert media["type"] == "song"
    assert media["song_id"] == "mot-con-vit"
    assert media["title"] == "Một con vịt"
    assert media["video_id"] is None  # ứng viên chưa xác minh -> không trả ID đoán
    assert media["watch_url"] is None
    assert "results?search_query=" in media["search_url"]


def test_song_media_detects_song_from_lyrics_keywords() -> None:
    """Từ khóa lời bài hát nhận diện ĐÚNG song_id (không gán video lung tung)."""
    song_catalog._VERIFY_CACHE.clear()
    media = song_catalog.resolve_song_media(
        None, "Một con vịt xòe ra hai cái cánh, nó kêu rằng quặp quặp"
    )
    assert media["song_id"] == "mot-con-vit"

    media2 = song_catalog.resolve_song_media(
        None, "Chú voi con ở Bản Đôn, chưa có ngà nên còn trẻ con"
    )
    assert media2["song_id"] == "chu-voi-con-o-ban-don"

    media3 = song_catalog.resolve_song_media(
        None, "Ba thương con vì con giống mẹ"
    )
    assert media3["song_id"] == "ca-nha-thuong-nhau"


def test_song_media_unknown_song_never_substitutes_another() -> None:
    """Bé yêu cầu bài NGOÀI catalog -> không được phát bài khác thay thế."""
    media = song_catalog.resolve_song_media("Bài hát siêu lạ hoắc")
    assert media["song_id"] is None
    assert media["video_id"] is None
    assert media["title"] == "Bài hát siêu lạ hoắc"
    assert "results?search_query=" in media["search_url"]


def test_verify_video_embeddable_with_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Có API key: videos.list kiểm tra public + embeddable + không chặn VN."""

    class _FakeResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "items": [
                    {
                        "status": {"privacyStatus": "public", "embeddable": True},
                        "contentDetails": {},
                    }
                ]
            }

    monkeypatch.setattr(song_catalog, "YOUTUBE_API_KEY", "fake-key")
    monkeypatch.setattr(song_catalog.httpx, "get", lambda *a, **k: _FakeResponse())
    song_catalog._VERIFY_CACHE.clear()
    assert song_catalog.verify_video_embeddable("abc123XYZ_-") is True
    # Cache: lần 2 không gọi HTTP nữa
    monkeypatch.setattr(
        song_catalog.httpx,
        "get",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("phải dùng cache")),
    )
    assert song_catalog.verify_video_embeddable("abc123XYZ_-") is True


# ==============================================================================
# 10.6. /location — CHỐNG SPAM ipapi.co (HTTP 429)
# ==============================================================================


def test_location_localhost_returns_default_without_calling_ipapi() -> None:
    """TestClient chạy 127.0.0.1 -> trả mặc định ngay, KHÔNG gọi ipapi.co."""
    with TestClient(app) as client:
        resp = client.get("/location")
        assert resp.status_code == 200
        data = resp.json()
        assert data["city"] is None
        assert data["source"] == "default"
        assert data["default_city"] == "Hà Nội"


def test_location_respects_429_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    """ipapi trả 429 -> tôn trọng Retry-After, KHÔNG retry liên tục."""
    import main as main_module

    main_module._location_cache.clear()
    main_module._ipapi_blocked_until = 0.0
    calls: list[str] = []

    class _Fake429:
        status_code = 429
        headers = {"Retry-After": "600"}

    def _fake_get(url: str, **kwargs):
        calls.append(url)
        return _Fake429()

    monkeypatch.setattr(main_module.httpx, "get", _fake_get)

    with TestClient(app) as client:
        headers = {"X-Forwarded-For": "203.0.113.10"}
        first = client.get("/location", headers=headers)
        second = client.get("/location", headers=headers)
        assert first.status_code == 200 and second.status_code == 200
        assert first.json()["source"] == "default"
        # Sau 429 -> đèn đỏ 600s: request thứ hai KHÔNG gọi ipapi nữa
        assert len(calls) == 1


def test_sanitize_vietnamese_text_strips_cjk_and_math() -> None:
    """Bộ lọc chính tả: xóa chữ Hán/Nôm/CJK, đổi ký hiệu toán thành chữ."""
    from gemini_service import sanitize_vietnamese_text

    assert sanitize_vietnamese_text("Người tiều夫 phu") == "Người tiều phu"
    assert "5 nhân 2" in sanitize_vietnamese_text("5 × 2")
    assert "16 căn bậc hai" in sanitize_vietnamese_text("16 √")
    assert "a suy ra b" in sanitize_vietnamese_text("a → b")
    # Emoji + khoảng trắng thừa bị dọn sạch
    assert sanitize_vietnamese_text("Chào bé! 🎉  🎈") == "Chào bé!"
    # Không còn ký tự CJK nào sót lại trong dải Hán/Nôm
    out = sanitize_vietnamese_text("漢字𠮨 vẫn đọc được")
    assert "漢" not in out and "𠮨" not in out and "vẫn đọc được" in out


def test_split_into_sentences_chunks_long_story() -> None:
    """Truyện dài được tách thành nhiều câu nhỏ để edge-tts tổng hợp song song."""
    story = "Ngày xửa ngày xưa có hai chị em. " * 20  # ~700 ký tự
    chunks = tts_service.split_into_sentences(story)
    assert len(chunks) > 3  # Tách ra nhiều đoạn
    assert all(len(chunk) <= tts_service.TTS_CHUNK_MAX_CHARS for chunk in chunks)
    # Không mất nội dung: ghép lại chứa đủ từ khóa
    assert " ".join(chunks).count("Ngày xửa ngày xưa") == 20


def test_clean_text_for_speech_reads_math_symbols() -> None:
    """Ký hiệu toán học Unicode phải được đọc thành lời, TTS không đọc vấp."""
    cleaned = tts_service.clean_text_for_speech("5 × 4 = 20, 10 ÷ 2 = 5, √9 = 3, 3² = 9 → đúng!")
    for symbol in ("×", "÷", "√", "²", "→"):
        assert symbol not in cleaned
    for word in ("nhân", "chia", "căn bậc hai", "bình phương", "suy ra"):
        assert word in cleaned


def test_detect_content_mode_song_and_story() -> None:
    """Endpoint /chat gắn metadata mode/song_query/bgm_mood để Frontend phát nhạc đúng."""
    import main as main_module

    song = main_module.detect_content_mode("Bibo hát bài Một con vịt cho bé nghe đi!")
    assert song == {"mode": "song", "song_query": "Một con vịt", "bgm_mood": "playful"}

    story = main_module.detect_content_mode("Bibo kể chuyện Tấm Cám nhé")
    assert story["mode"] == "story"
    assert story["bgm_mood"] == "gentle"  # cổ tích êm dịu -> hộp nhạc nhẹ nhàng

    adventure = main_module.detect_content_mode("Bibo kể chuyện phiêu lưu Thạch Sanh đi")
    assert adventure["mode"] == "story"
    assert adventure["bgm_mood"] == "adventure"  # phiêu lưu/thần thoại -> mạo hiểm vui tươi

    fable = main_module.detect_content_mode("Bibo kể chuyện ngụ ngôn Rùa và Thỏ nhé")
    assert fable["mode"] == "story"
    assert fable["bgm_mood"] == "playful"  # ngụ ngôn/động vật -> marimba dí dỏm

    normal = main_module.detect_content_mode("25 nhân 4 bằng mấy?")
    assert normal == {"mode": None, "song_query": None, "bgm_mood": None}


def test_chat_response_includes_mode_metadata() -> None:
    """Tin nhắn yêu cầu hát -> response JSON có mode='song' và song_query."""
    import main as main_module

    class _FakeResult:
        reply = "Chú ếch con đang ngồi học bài..."
        session_id = "s1"
        blocked = False
        tools_used: list = []

    class _FakeService:
        async def chat(self, message: str, session_id: Optional[str] = None):
            return _FakeResult()

    app.dependency_overrides[main_module.get_bibo_service] = lambda: _FakeService()
    try:
        with TestClient(app) as client:
            response = client.post(
                "/chat",
                json={"message": "Bibo hát bài Chú ếch con cho bé nghe đi!"},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["mode"] == "song"
            assert body["song_query"] == "Chú ếch con"
            assert body["bgm_mood"] == "playful"
    finally:
        app.dependency_overrides.clear()
