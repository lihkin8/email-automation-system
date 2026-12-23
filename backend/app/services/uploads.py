"""Checks for uploaded files. The client's filename and type are not trusted."""
import io
import zipfile

from fastapi import HTTPException, UploadFile

MB = 1024 * 1024
MAX_RESUME_BYTES = 5 * MB
MAX_CONTACT_FILE_BYTES = 1 * MB

PDF_TYPE = "application/pdf"
DOC_TYPE = "application/msword"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EXTENSIONS = {PDF_TYPE: "pdf", DOC_TYPE: "doc", DOCX_TYPE: "docx"}

_OLE_SIGNATURE = bytes.fromhex("d0cf11e0a1b11ae1")  # Legacy .doc container.


def too_large(limit: int) -> HTTPException:
    return HTTPException(
        status_code=413, detail=f"File is too large. The limit is {limit // MB} MB."
    )


async def read_limited(file: UploadFile, limit: int) -> bytes:
    """The file's bytes, reading no more than one past ``limit``."""
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise too_large(limit)
    return content


def sniff_document_type(content: bytes) -> str | None:
    """The MIME type the content's signature says it is, or None."""
    if content.startswith(b"%PDF"):
        return PDF_TYPE
    if content.startswith(_OLE_SIGNATURE):
        return DOC_TYPE
    if content.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if "word/document.xml" in archive.namelist():
                    return DOCX_TYPE
        except (zipfile.BadZipFile, NotImplementedError, ValueError):
            return None
    return None


def display_filename(filename: str | None, extension: str) -> str:
    """The client's name for the file, without paths or control characters."""
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable() and c != '"').strip(" .")
    if not name:
        return f"resume.{extension}"
    if len(name) > 255:
        name = f"{name[: 254 - len(extension)]}.{extension}"
    return name
