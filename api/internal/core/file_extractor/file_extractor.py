#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os.path
import tempfile
import csv
import shutil
import subprocess
from urllib.parse import urlsplit
from dataclasses import dataclass
from pathlib import Path
from typing import Union

from internal.lib.safe_http import request as safe_request
from injector import inject
from langchain_community.document_loaders import (
    UnstructuredExcelLoader,
    UnstructuredPDFLoader,
    UnstructuredMarkdownLoader,
    UnstructuredHTMLLoader,
    UnstructuredCSVLoader,
    UnstructuredPowerPointLoader,
    UnstructuredXMLLoader,
    UnstructuredFileLoader,
    TextLoader,
)
from langchain_core.documents import Document as LCDocument

from internal.model import UploadFile
from internal.exception import FailException
from internal.service import CosService


@inject
@dataclass
class FileExtractor:
    """文件提取提，用于将远程文件、upload_file记录加载成LangChain对应的文档或字符串"""
    cos_service: CosService

    def load(
            self,
            upload_file: UploadFile,
            return_text: bool = False,
            is_unstructured: bool = True,
    ) -> Union[list[LCDocument], str]:
        """加载传入的upload_file记录，返回LangChain文档列表或者字符串"""
        # 1.创建一个临时的文件夹
        with tempfile.TemporaryDirectory() as temp_dir:
            # 2.构建一个临时文件路径
            file_path = os.path.join(temp_dir, os.path.basename(upload_file.key))

            # 3.将对象存储中的文件下载到本地
            self.cos_service.download_file(upload_file.key, file_path)

            # 4.从指定的路径中去加载文件
            return self.load_from_file(file_path, return_text, is_unstructured)

    @classmethod
    def load_from_url(cls, url: str, return_text: bool = False) -> Union[list[LCDocument], str]:
        """从传入的URL中去加载数据，返回LangChain文档列表或者字符串"""
        # 1.下载远程URL的文件到本地
        response = safe_request("GET", url, max_bytes=15 * 1024 * 1024)
        response.raise_for_status()

        # 2.将文件下载到本地的临时文件夹
        with tempfile.TemporaryDirectory() as temp_dir:
            # 3.获取文件的扩展名，并构建临时存储路径，将远程文件存储到本地
            file_path = os.path.join(temp_dir, os.path.basename(urlsplit(url).path) or "download.txt")
            with open(file_path, "wb") as file:
                file.write(response.content)

            return cls.load_from_file(file_path, return_text)

    @classmethod
    def load_from_file(
            cls,
            file_path: str,
            return_text: bool = False,
            is_unstructured: bool = True,
    ) -> Union[list[LCDocument], str]:
        """从本地文件中加载数据，返回LangChain文档列表或者字符串"""
        # 1.获取文件的扩展名
        delimiter = "\n\n"
        file_extension = Path(file_path).suffix.lower()

        # Use format-native readers, avoiding optional OCR/system tools for
        # ordinary digital documents on both Windows and minimal API containers.
        source = {"source": file_path}
        documents = []
        if file_extension in {".txt", ".md", ".markdown", ".csv", ".htm", ".html"}:
            raw = Path(file_path).read_bytes()
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("gb18030")
            if file_extension in {".htm", ".html"}:
                from bs4 import BeautifulSoup
                html = BeautifulSoup(text, "html.parser")
                for element in html(["script", "style"]):
                    element.decompose()
                text = html.get_text("\n", strip=True)
            documents = [LCDocument(page_content=text, metadata=source)]
        elif file_extension == ".pdf":
            from pypdf import PdfReader
            documents = [LCDocument(page_content=page.extract_text() or "", metadata={**source, "page": i})
                         for i, page in enumerate(PdfReader(file_path).pages)]
            if not any(document.page_content.strip() for document in documents):
                raise FailException("PDF 未包含可提取文字；扫描件需要先进行 OCR")
        elif file_extension == ".docx":
            from docx import Document
            document = Document(file_path)
            text = "\n".join([paragraph.text for paragraph in document.paragraphs] +
                             ["\t".join(cell.text for cell in row.cells) for table in document.tables for row in table.rows])
            documents = [LCDocument(page_content=text, metadata=source)]
        elif file_extension == ".xlsx":
            from openpyxl import load_workbook
            workbook = load_workbook(file_path, read_only=True, data_only=True)
            try:
                for sheet in workbook:
                    text = "\n".join("\t".join("" if cell is None else str(cell) for cell in row)
                                     for row in sheet.iter_rows(values_only=True))
                    documents.append(LCDocument(page_content=text, metadata={**source, "sheet": sheet.title}))
            finally:
                workbook.close()
        elif file_extension == ".xls":
            import xlrd
            workbook = xlrd.open_workbook(file_path)
            try:
                for sheet in workbook.sheets():
                    text = "\n".join("\t".join(str(cell) for cell in sheet.row_values(row)) for row in range(sheet.nrows))
                    documents.append(LCDocument(page_content=text, metadata={**source, "sheet": sheet.name}))
            finally:
                workbook.release_resources()
        elif file_extension == ".pptx":
            from pptx import Presentation
            for i, slide in enumerate(Presentation(file_path).slides):
                text = "\n".join(shape.text for shape in slide.shapes if shape.has_text_frame)
                documents.append(LCDocument(page_content=text, metadata={**source, "page": i}))
        elif file_extension == ".doc":
            converter = shutil.which("libreoffice") or shutil.which("soffice")
            if not converter:
                raise FailException("旧版 .doc 需要 LibreOffice，请先另存为 .docx 后上传")
            with tempfile.TemporaryDirectory() as converted:
                subprocess.run([converter, "--headless", "--convert-to", "docx", "--outdir", converted, file_path],
                               check=True, capture_output=True, timeout=60)
                return cls.load_from_file(str(Path(converted) / (Path(file_path).stem + ".docx")), return_text)
        else:
            loader = UnstructuredFileLoader(file_path) if is_unstructured else TextLoader(file_path)
            documents = loader.load()
        return delimiter.join(document.page_content for document in documents) if return_text else documents
