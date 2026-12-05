/**
 * formatMessage.jsx - Chuyển câu trả lời của Bibo thành dạng dễ đọc cho trẻ em.
 *
 * Gemini đôi khi trả về công thức toán dạng LaTeX ($25 \times 4$) và chữ đậm
 * kiểu Markdown (**110**). File này chuyển chúng thành văn bản thuần + thẻ <strong>
 * để bé 6-10 tuổi đọc được ngay mà không thấy ký hiệu lạ.
 */

// Bảng dịch ký hiệu LaTeX -> ký tự / chữ dễ đọc
const LATEX_SYMBOLS = {
  "\\times": "×",
  "\\cdot": "×",
  "\\div": "÷",
  "\\pm": "±",
  "\\sqrt": "√",
  "\\le": "≤",
  "\\ge": "≥",
  "\\neq": "≠",
  "\\%": "%",
};

/**
 * Gỡ bỏ LaTeX/Markdown, trả về văn bản thuần dễ đọc.
 * Ví dụ: "Phép tính $25 \\times 4$ = **100**" -> "Phép tính 25 × 4 = **100**"
 */
export function latexToPlainText(text) {
  let plain = text;
  // Gỡ cặp $...$ hoặc $$...$$, giữ lại nội dung bên trong
  plain = plain.replace(/\$\$?([^$]+)\$\$?/g, "$1");
  // \frac{a}{b} -> a/b
  plain = plain.replace(/\\frac\{([^{}]*)\}\{([^{}]*)\}/g, "$1/$2");
  // Thay các ký hiệu LaTeX phổ biến
  for (const [symbol, readable] of Object.entries(LATEX_SYMBOLS)) {
    plain = plain.split(symbol).join(readable);
  }
  // Gỡ dấu ngoặc nhọn, gạch chéo ngược và dấu ` còn sót lại
  plain = plain.replace(/[{}\\`]/g, "");
  return plain;
}

/**
 * Biến văn bản thành các phần tử React: **chữ đậm** -> <strong> màu cam,
 * *chữ nghiêng* -> bỏ dấu sao, giữ nguyên phần chữ thường còn lại.
 */
export function renderMessageText(text) {
  const plain = latexToPlainText(text);
  const parts = plain.split(/(\*\*[^*]+\*\*|\*[^*]+\*)/g);

  return parts.map((part, index) => {
    const boldMatch = part.match(/^\*\*([^*]+)\*\*$/);
    if (boldMatch) {
      return (
        <strong key={index} className="font-extrabold text-orange-500">
          {boldMatch[1]}
        </strong>
      );
    }
    const italicMatch = part.match(/^\*([^*]+)\*$/);
    if (italicMatch) {
      return <span key={index}>{italicMatch[1]}</span>;
    }
    return <span key={index}>{part}</span>;
  });
}
