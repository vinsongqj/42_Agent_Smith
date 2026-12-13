from dataclasses import dataclass, field
from typing import Literal, Dict


Role = Literal["system", "user", "assistant"]


@dataclass
class BaseMessage:
    content: str
    role: Role = "user"

    def to_dict(self) -> Dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass
class SystemMessage(BaseMessage):
    role: Role = field(default="system", init=False)


@dataclass
class HumanMessage(BaseMessage):
    role: Role = field(default="user", init=False)


@dataclass
class AIMessage(BaseMessage):
    role: Role = field(default="assistant", init=False)


Message = BaseMessage
