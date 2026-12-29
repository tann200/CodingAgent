import logging
from typing import ClassVar, Dict, Type, Any, Optional, List
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# Simple registry for per-tool pydantic contracts
_TOOL_CONTRACTS: Dict[str, Type[BaseModel]] = {}


def register_tool_contract(name: str, model: Type[BaseModel]) -> None:
    _TOOL_CONTRACTS[name] = model


def get_tool_contract(name: str):
    return _TOOL_CONTRACTS.get(name)


class ToolContract(BaseModel):
    tool: str = Field(..., description="The name of the tool.")
    args: Dict[str, Any] = Field(..., description="The arguments passed to the tool.")
    result: Optional[Dict[str, Any]] = Field(
        None, description="The result of the tool execution."
    )
    error: Optional[str] = Field(
        None, description="Any error that occurred during tool execution."
    )


class ReadFileInputContract(BaseModel):
    path: str


class ReadFileOutputContract(BaseModel):
    path: Optional[str] = None
    status: str = ""
    ok: Optional[bool] = None
    content: Optional[str] = None
    error: Optional[str] = None


class ReadFileContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = ReadFileInputContract
    output_model: ClassVar[Type[BaseModel]] = ReadFileOutputContract
    path: str
    status: str = ""
    content: Optional[str] = None


class WriteFileInputContract(BaseModel):
    path: str
    content: Optional[str] = ""
    patch: Optional[str] = None
    old_string: Optional[str] = None
    new_string: Optional[str] = None


class WriteFileOutputContract(BaseModel):
    path: Optional[str] = None
    status: str = ""
    ok: Optional[bool] = None
    error: Optional[str] = None


class WriteFileContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = WriteFileInputContract
    output_model: ClassVar[Type[BaseModel]] = WriteFileOutputContract
    path: str
    content: str = ""
    status: str = ""


class GeneratePatchInputContract(BaseModel):
    path: str
    new_content: str


class GeneratePatchOutputContract(BaseModel):
    status: str = ""
    ok: Optional[bool] = None
    patch: Optional[str] = None
    error: Optional[str] = None


class GeneratePatchContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = GeneratePatchInputContract
    output_model: ClassVar[Type[BaseModel]] = GeneratePatchOutputContract
    path: Optional[str] = None
    new_content: Optional[str] = None
    patch: Optional[str] = None


class ApplyPatchInputContract(BaseModel):
    path: str
    patch: str


class ApplyPatchOutputContract(BaseModel):
    path: Optional[str] = None
    status: str = ""
    ok: Optional[bool] = None
    error: Optional[str] = None


class ApplyPatchContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = ApplyPatchInputContract
    output_model: ClassVar[Type[BaseModel]] = ApplyPatchOutputContract
    path: str
    status: str = ""


class RunTestsInputContract(BaseModel):
    pass


class RunTestsOutputContract(BaseModel):
    status: str = ""
    ok: Optional[bool] = None
    returncode: int = 0
    error: Optional[str] = None


class RunTestsContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = RunTestsInputContract
    output_model: ClassVar[Type[BaseModel]] = RunTestsOutputContract
    status: str = ""
    returncode: int = 0


class BashInputContract(BaseModel):
    command: str


class BashOutputContract(BaseModel):
    command: str = ""
    status: str = ""
    ok: Optional[bool] = None
    returncode: int = 0
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    error: Optional[str] = None


class BashContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = BashInputContract
    output_model: ClassVar[Type[BaseModel]] = BashOutputContract
    command: str = ""
    status: str = ""
    returncode: int = 0
    stdout: Optional[str] = None
    stderr: Optional[str] = None


class GlobInputContract(BaseModel):
    pattern: str = "*"
    path: Optional[str] = None


class GlobOutputContract(BaseModel):
    status: str = ""
    ok: Optional[bool] = None
    matches: List[Any] = []
    error: Optional[str] = None


class GlobContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = GlobInputContract
    output_model: ClassVar[Type[BaseModel]] = GlobOutputContract
    pattern: str
    status: str = ""
    matches: List[Any] = []


class GrepInputContract(BaseModel):
    pattern: str


class GrepOutputContract(BaseModel):
    status: str = ""
    ok: Optional[bool] = None
    output: Optional[Any] = None
    matches: List[Any] = []
    error: Optional[str] = None


class GrepContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = GrepInputContract
    output_model: ClassVar[Type[BaseModel]] = GrepOutputContract
    pattern: str
    status: str = ""
    matches: List[Any] = []


class EditFileAtomicInputContract(BaseModel):
    path: str
    old_string: str
    new_string: str


class EditFileAtomicContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = EditFileAtomicInputContract
    output_model: ClassVar[Type[BaseModel]] = WriteFileOutputContract
    status: str = ""
    path: Optional[str] = None
    error: Optional[str] = None


class DeleteFileInputContract(BaseModel):
    path: str


class DeleteFileContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = DeleteFileInputContract
    output_model: ClassVar[Type[BaseModel]] = WriteFileOutputContract
    status: str = ""
    path: Optional[str] = None
    error: Optional[str] = None


class CreateDirectoryInputContract(BaseModel):
    path: str


class CreateDirectoryOutputContract(WriteFileOutputContract):
    created: Optional[bool] = None
    already_exists: Optional[bool] = None


class CreateDirectoryContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = CreateDirectoryInputContract
    output_model: ClassVar[Type[BaseModel]] = CreateDirectoryOutputContract


class GenericStatusOutputContract(BaseModel):
    status: str = ""
    ok: Optional[bool] = None
    error: Optional[str] = None


class AskUserInputContract(BaseModel):
    question: str


class AskUserContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = AskUserInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class LoadSkillInputContract(BaseModel):
    name: str
    file: Optional[str] = None


class LoadSkillContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = LoadSkillInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class ReadToolOutputInputContract(BaseModel):
    handle: str


class ReadToolOutputContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = ReadToolOutputInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class FindSymbolInputContract(BaseModel):
    name: str


class FindSymbolContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = FindSymbolInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class GitReadInputContract(BaseModel):
    action: str = "status"


class GitReadContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = GitReadInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class ManageTodoInputContract(BaseModel):
    action: str


class ManageTodoContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = ManageTodoInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class ReadWebPageInputContract(BaseModel):
    url: str


class ReadWebPageContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = ReadWebPageInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class WebSearchInputContract(BaseModel):
    query: str


class WebSearchContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = WebSearchInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class LspInputContract(BaseModel):
    action: str
    path: str


class LspContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = LspInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class LspRenameInputContract(BaseModel):
    path: str
    line: int
    col: int
    new_name: str


class LspRenameContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = LspRenameInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class LoadToolGroupInputContract(BaseModel):
    group: str


class LoadToolGroupContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = LoadToolGroupInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class CheckBackgroundTaskInputContract(BaseModel):
    task_id: str


class CheckBackgroundTaskContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = CheckBackgroundTaskInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class GitCommitInputContract(BaseModel):
    message: str


class GitCommitContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = GitCommitInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class GitStashContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class GitRestoreInputContract(BaseModel):
    path: str


class GitRestoreContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = GitRestoreInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class SecurityScanInputContract(BaseModel):
    action: str = "all"
    path: str = "."
    include_external: bool = False


class SecurityScanContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = SecurityScanInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


class TestReportInputContract(BaseModel):
    source: str
    group: Optional[int] = None
    test: Optional[str] = None
    status: Optional[str] = None
    team: Optional[str] = None
    teams: Optional[bool] = None


class TestReportContract(BaseModel):
    input_model: ClassVar[Type[BaseModel]] = TestReportInputContract
    output_model: ClassVar[Type[BaseModel]] = GenericStatusOutputContract
    status: str = ""


# Register contracts for all 26 registered canonical tools
try:
    register_tool_contract("read_file", ReadFileContract)
    register_tool_contract("read_tool_output", ReadToolOutputContract)
    register_tool_contract("write_file", WriteFileContract)
    register_tool_contract("edit_file_atomic", EditFileAtomicContract)
    register_tool_contract("delete_file", DeleteFileContract)
    register_tool_contract("create_directory", CreateDirectoryContract)
    register_tool_contract("apply_patch", ApplyPatchContract)
    register_tool_contract("bash", BashContract)
    register_tool_contract("check_background_task", CheckBackgroundTaskContract)
    register_tool_contract("glob", GlobContract)
    register_tool_contract("grep", GrepContract)
    register_tool_contract("ask_user", AskUserContract)
    register_tool_contract("load_skill", LoadSkillContract)
    register_tool_contract("find_symbol", FindSymbolContract)
    register_tool_contract("manage_todo", ManageTodoContract)
    register_tool_contract("git_read", GitReadContract)
    register_tool_contract("git_commit", GitCommitContract)
    register_tool_contract("git_stash", GitStashContract)
    register_tool_contract("git_restore", GitRestoreContract)
    register_tool_contract("read_web_page", ReadWebPageContract)
    register_tool_contract("web_search", WebSearchContract)
    register_tool_contract("lsp", LspContract)
    register_tool_contract("lsp_rename", LspRenameContract)
    register_tool_contract("load_tool_group", LoadToolGroupContract)
    register_tool_contract("security_scan", SecurityScanContract)
    register_tool_contract("test_report", TestReportContract)
except Exception as _e:
    logger.warning("tool_contracts: registration failed: %s", _e)
