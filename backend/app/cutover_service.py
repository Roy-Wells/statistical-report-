from __future__ import annotations

import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def _docx_text(path: Path) -> tuple[str, int]:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
        root = ElementTree.fromstring(xml)
        namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paragraphs = []
        for paragraph in root.findall(".//w:p", namespace):
            text = "".join(node.text or "" for node in paragraph.findall(".//w:t", namespace)).strip()
            if text:
                paragraphs.append(text)
        images = sum(1 for name in archive.namelist() if name.startswith("word/media/") and not name.endswith("/"))
    return "\n".join(paragraphs), images


def extract_cutover_document(filename: str, content: bytes) -> dict[str, object]:
    suffix = Path(filename).suffix.lower()
    if suffix not in {".doc", ".docx"}:
        raise ValueError("仅支持 .doc、.docx 文件")
    with tempfile.TemporaryDirectory(prefix="cutover-") as folder:
        work = Path(folder)
        source = work / ("source" + suffix)
        source.write_bytes(content)
        parsed = source
        if suffix == ".doc":
            office = shutil.which("soffice") or shutil.which("libreoffice")
            if not office:
                raise ValueError("服务器尚未安装 LibreOffice，暂时无法解析旧版 .doc；请另存为 .docx 后上传")
            result = subprocess.run(
                [office, "--headless", "--convert-to", "docx", "--outdir", str(work), str(source)],
                capture_output=True,
                timeout=90,
                check=False,
            )
            parsed = work / "source.docx"
            if result.returncode or not parsed.exists():
                raise ValueError("旧版 .doc 转换失败，请检查文件是否损坏")
        try:
            text, image_count = _docx_text(parsed)
        except (KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
            raise ValueError("Word 文件结构损坏或无法识别") from exc
        return {"name": filename, "text": text, "imageCount": image_count, "pages": []}
