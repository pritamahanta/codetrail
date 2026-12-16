from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FunctionInfo(BaseModel):
    name: str
    kind: Literal['function', 'function_variable']
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class ImportInfo(BaseModel):
    specifier: str
    line: int = Field(ge=1)
    target: str | None


class FileAnalysis(BaseModel):
    path: str
    functions: list[FunctionInfo]
    imports: list[ImportInfo]


class AnalysisResult(BaseModel):
    schema_version: Literal[1]
    files: list[FileAnalysis]


class FileResponse(FileAnalysis):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class FilePage(BaseModel):
    items: list[FileResponse]
    offset: int
    limit: int
