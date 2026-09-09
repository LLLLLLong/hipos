"""文本分块器 —— 固定长度 + 递归字符。

每个分块保持上下文窗口合适（默认 512 字符），overlap 确保信息连续。
"""

from .loader import Document


class TextSplitter:
    """固定长度分块器 —— 按字符数切分，重叠平滑过渡。"""

    def __init__(self, chunk_size: int = 512, chunk_overlap: int = 64):
        """初始化固定长度分块器。

        Args:
            chunk_size: 每个分块的最大字符数，默认 512。
            chunk_overlap: 相邻分块之间的重叠字符数，默认 64。
        """
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split(self, text: str) -> list[str]:
        """按固定长度切分文本为多个分块。

        Args:
            text: 待切分的原始文本。

        Returns:
            切分后的文本分块列表，每个分块不超过 chunk_size 字符，
            相邻分块重叠 chunk_overlap 字符。
        """
        if len(text) <= self.chunk_size:
            return [text] if text.strip() else []

        chunks = []
        start = 0
        step = max(1, self.chunk_size - self.chunk_overlap)  # 防止重叠>块大小导致死循环
        while start < len(text):
            end = min(start + self.chunk_size, len(text))
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            start += step

        return chunks

    def split_documents(self, documents: list[Document]) -> list[Document]:
        """将文档列表拆分为多个分块 Document。"""
        chunks = []
        for doc in documents:
            for i, chunk_text in enumerate(self.split(doc.page_content)):
                chunks.append(Document(
                    page_content=chunk_text,
                    metadata={
                        **doc.metadata,
                        "chunk_index": i,
                        "chunk_size": len(chunk_text),
                    },
                    id=f"{doc.id}_chunk_{i}",
                ))
        return chunks


class RecursiveCharacterSplitter(TextSplitter):
    """递归字符分块器 —— 按分隔符优先级递归切分长文档。

    优先级：段落 → 句子 → 逗号 → 空格 → 字符
    """

    _separators = ["\n\n", "\n", "。", "！", "？", "；", ". ", "! ", "? ", "; ", ", ", " "]

    def split(self, text: str) -> list[str]:
        """按分隔符优先级递归切分文本。

        Args:
            text: 待切分的原始文本。

        Returns:
            切分后的文本分块列表，每个分块不超过 chunk_size 字符。
        """
        return self._split_recursive(text, self._separators)

    def _split_recursive(self, text: str, separators: list[str]) -> list[str]:
        """递归切分文本，逐级降级分隔符直到字符级切分。

        Args:
            text: 待切分的文本片段。
            separators: 当前可用的分隔符列表，按优先级排序。

        Returns:
            切分并合并后的文本分块列表。
        """
        if len(text) <= self.chunk_size:
            return [text] if text.strip() else []

        sep = separators[0] if separators else ""
        if sep:
            parts = text.split(sep)
            # 合并太短的部分
            merged = []
            buf = ""
            for p in parts:
                if len(buf) + len(p) + len(sep) <= self.chunk_size:
                    buf = (buf + sep + p) if buf else p
                else:
                    if buf:
                        merged.append(buf)
                    buf = p
            if buf:
                merged.append(buf)
        else:
            # 逐字符切分
            merged = [
                text[i:i + self.chunk_size]
                for i in range(0, len(text), self.chunk_size - self.chunk_overlap)
            ]

        # 递归处理超长块
        result = []
        for part in merged:
            if len(part) > self.chunk_size and len(separators) > 1:
                result.extend(self._split_recursive(part, separators[1:]))
            else:
                result.append(part.strip())

        return [r for r in result if r.strip()]


