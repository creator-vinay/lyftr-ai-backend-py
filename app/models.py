from pydantic import BaseModel, Field, field_validator
import re
from datetime import datetime

class WebhookPayload(BaseModel):
    message_id: str = Field(..., min_length=1)
    from_: str = Field(..., alias="from") 
    to: str
    ts: str  
    text: str | None = Field(None, max_length=4096)

    # 1. Phone number validation
    @field_validator('from_', 'to')
    def validate_msisdn(cls, v):
        if not re.match(r'^\+\d+$', v):
            raise ValueError('Must be E.164 format (start with + then digits)')
        return v

    # 2. Timestamp Validation
    @field_validator('ts')
    def validate_timestamp(cls, v):
        try:
            datetime.fromisoformat(v.replace('Z', '+00:00'))
        except ValueError:
            raise ValueError('ts must be a valid ISO-8601 timestamp (e.g. 2025-01-15T10:00:00Z)')
        return v