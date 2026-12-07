from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=36)


class ChatError(BaseModel):
    code: str
    message: str


class ChatResponse(BaseModel):
    conversation_id: str
    message_id: int
    answer: str
    sources: list[dict] = Field(default_factory=list, description="Retrieved passages with citations")
    tool_calls: list[dict] = Field(default_factory=list, description="Tools the agent called this turn")
    pending_actions: list[dict] = Field(default_factory=list, description="Write actions awaiting confirmation")
    email_drafts: list[dict] = Field(default_factory=list)
    error: ChatError | None = Field(default=None, description="Set when the LLM provider failed")


class ActionResponse(BaseModel):
    action: dict
    message: str
    result: dict | None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    sources: list | None
    tool_calls: list | None
    created_at: datetime


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str | None
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
    pending_actions: list[dict] = Field(default_factory=list)


class ToolCallLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: str | None
    employee_id: int | None
    employee_code: str | None = None
    tool_name: str
    input: dict | None
    output: dict | list | None
    status: str
    error_message: str | None
    duration_ms: int | None
    created_at: datetime
