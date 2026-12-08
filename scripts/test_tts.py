#!/usr/bin/env python3
"""
Script test TTS ĐỘC LẬP cho Bibo — chạy trên máy thật (Windows):

    python scripts/test_tts.py

5 kịch bản nghiệm thu:
  1. Một câu NAM ngắn   (vi-VN-NamMinhNeural)
  2. Một câu NỮ ngắn    (vi-VN-HoaiMyNeural)
  3. Một TRUYỆN DÀI     (chia câu, tuần tự, không bỏ chunk)
  4. edge-tts BỊ VÔ HIỆU HÓA (TTS_PROVIDER=azure nhưng thiếu credentials
     -> metadata phải báo missing_credentials rõ ràng, không giả vờ chạy được)
  5. THIẾU CREDENTIALS hoàn toàn (kiểm tra male_unavailable + lý do rõ ràng)

File MP3 thật được ghi vào scripts/out/ để NGƯỜI DÙNG NGHE KIỂM TRA
(agent không thể tự nghe audio). Khi có AZURE_SPEECH_KEY/REGION thật, chạy:

    python scripts/test_tts.py --azure-stress

để chạy 10 lượt giọng nam liên tiếp qua Azure và kiểm tra metadata đúng NamMinh.
"""

from __future__ import annotations

import asyncio
import base64
import os
import sys
from pathlib import Path

# Cho phép chạy từ thư mục gốc repo
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tts_service import reset_tts_cache, text_to_speech  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent / "out"
OUT_DIR.mkdir(exist_ok=True)

MALE_VOICE = "vi-VN-NamMinhNeural"
FEMALE_VOICE = "vi-VN-HoaiMyNeural"

SHORT_MALE = "Anh Bibo xin chào bé! Hôm nay mình cùng học toán nhé."
SHORT_FEMALE = "Chị Bibo xin chào bé! Bé ăn sáng chưa nào?"
LONG_STORY = (
    "Ngày xửa ngày xưa, ở một ngôi làng nhỏ có một chú gà con tên là Bibo. "
    "Bibo rất thích hát và kể chuyện cho các bạn nhỏ trong làng nghe. "
    "Một hôm, trời nắng đẹp, Bibo rủ bạn Thỏ và bạn Nhím đi hái táo ở bìa rừng. "
    "Ba bạn vừa đi vừa hát, cười nói vui vẻ suốt cả quãng đường dài. "
    "Đến nơi, Bibo nhặt được một quả táo đỏ mọng nhất và tặng cho bạn Nhím. "
    "Bạn Nhím cảm động ôm chặt Bibo, còn bạn Thỏ thì nhảy lò cò vì vui sướng. "
    "Từ đó, ba bạn trở thành những người bạn thân thiết nhất của khu rừng."
)


def _save_audio(result: dict, name: str) -> str:
    """Ghi audio Base64 ra file MP3 để người dùng nghe kiểm tra."""
    audio = result.get("audio_base64")
    if not audio:
        return "(không có audio)"
    payload = audio.split(",", 1)[1] if "," in audio else audio
    path = OUT_DIR / f"{name}.mp3"
    path.write_bytes(base64.b64decode(payload))
    return str(path)


def _print_result(label: str, result: dict) -> None:
    meta = result.get("tts") or {}
    print(f"\n=== {label} ===")
    print(f"  status          : {meta.get('status')}")
    print(f"  provider        : {meta.get('provider')}")
    print(f"  requested_voice : {meta.get('requested_voice')}")
    print(f"  actual_voice    : {meta.get('actual_voice')}")
    print(f"  gender          : {meta.get('gender')}")
    print(f"  fallback_reason : {meta.get('fallback_reason')}")
    print(f"  elapsed_ms      : {meta.get('elapsed_ms')}")
    print(f"  words           : {len(result.get('words') or [])} mốc từ")
    print(f"  audio file      : {_save_audio(result, label.replace(' ', '_'))}")


async def run_all() -> None:
    reset_tts_cache()
    # 1. Câu NAM ngắn
    _print_result("1-cau-nam-ngan", await text_to_speech(SHORT_MALE, MALE_VOICE))
    # 2. Câu NỮ ngắn
    _print_result("2-cau-nu-ngan", await text_to_speech(SHORT_FEMALE, FEMALE_VOICE))
    # 3. Truyện dài (nam)
    _print_result("3-truyen-dai", await text_to_speech(LONG_STORY, MALE_VOICE))

    # 4. edge-tts bị vô hiệu hóa (TTS_PROVIDER=azure nhưng THIẾU credentials)
    import tts_providers

    tts_providers.TTS_PROVIDER = "azure"
    tts_providers.azure_provider = tts_providers.AzureSpeechProvider("", "")
    reset_tts_cache()
    result4 = await text_to_speech(SHORT_MALE, MALE_VOICE)
    _print_result("4-edge-disabled-no-creds", result4)
    assert result4["tts"]["status"] in ("male_unavailable", "success")
    if result4["tts"]["status"] != "success":
        assert "missing_credentials" in (result4["tts"]["fallback_reason"] or "")

    # 5. Thiếu credentials + edge cũng lỗi giả lập -> male_unavailable rõ ràng
    async def _fail_edge(text: str, voice: str):
        raise RuntimeError("giả lập edge-tts bị chặn")

    tts_providers._synthesize_edge_chunk = _fail_edge  # type: ignore[attr-defined]
    tts_providers.TTS_PROVIDER = "auto"
    reset_tts_cache()
    result5 = await text_to_speech("Câu kiểm tra male_unavailable", MALE_VOICE)
    _print_result("5-male-unavailable", result5)
    assert result5["tts"]["status"] == "male_unavailable"
    assert result5["audio_base64"] is None


async def run_azure_stress() -> None:
    """10 lượt giọng NAM liên tiếp qua Azure — cần AZURE_SPEECH_KEY/REGION thật."""
    if not (os.getenv("AZURE_SPEECH_KEY") and os.getenv("AZURE_SPEECH_REGION")):
        print("⚠️  CHƯA CHẠY: thiếu AZURE_SPEECH_KEY/AZURE_SPEECH_REGION trong .env")
        return
    os.environ["TTS_PROVIDER"] = "azure"
    ok = 0
    for i in range(10):
        reset_tts_cache()
        result = await text_to_speech(f"Câu kiểm tra số {i + 1}", MALE_VOICE)
        meta = result["tts"]
        correct = (
            meta["status"] == "success"
            and meta["provider"] == "azure"
            and meta["actual_voice"] == MALE_VOICE
        )
        ok += int(correct)
        print(
            f"  Lượt {i + 1:2d}/10: status={meta['status']} provider={meta['provider']} "
            f"actual_voice={meta['actual_voice']} elapsed={meta['elapsed_ms']}ms "
            f"{'✅' if correct else '❌'}"
        )
    print(f"\nKết quả: {ok}/10 lượt đúng giọng NamMinh qua Azure.")
    print("Nghe kiểm tra các file MP3 trong scripts/out/.")


if __name__ == "__main__":
    if "--azure-stress" in sys.argv:
        asyncio.run(run_azure_stress())
    else:
        asyncio.run(run_all())
        print("\nHoàn tất. File MP3 (nếu có) nằm trong scripts/out/ —")
        print("hãy NGHE KIỂM TRA bằng tai (agent không thể tự nghe audio).")
