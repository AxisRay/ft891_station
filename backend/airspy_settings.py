"""Validated, host-persisted Airspy HF+ settings (never flashed to the device)."""
from pydantic import BaseModel, ConfigDict, Field


class AirspySettings(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    sample_rate: int = Field(default=768000, ge=8000, le=1000000)
    hf_agc: bool = True
    agc_threshold: int = Field(default=0, ge=0, le=1)
    hf_att: int = Field(default=0, ge=0, le=8)
    hf_lna: bool = False
    # None preserves the device's existing factory calibration.
    calibration_ppb: int | None = Field(default=None, ge=-100000, le=100000)
