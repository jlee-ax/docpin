from __future__ import annotations

import os
from pathlib import Path
from typing import ClassVar, Literal

import torch
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.layout_model_specs import DOCLING_LAYOUT_HERON
from docling.datamodel.pipeline_options import LayoutOptions
from docling.models.factories import get_layout_factory
from docling.models.stages.layout.layout_model import LayoutModel


class CpuLayoutOptions(LayoutOptions):
    kind: ClassVar[str] = "docpin_cpu_layout"
    memory_format: Literal["channels_last"] = "channels_last"


class CpuLayout(LayoutModel):
    @classmethod
    def get_options_type(cls) -> type[CpuLayoutOptions]:
        return CpuLayoutOptions

    def __init__(
        self,
        artifacts_path: Path | None,
        accelerator_options: AcceleratorOptions,
        options: CpuLayoutOptions,
        enable_remote_services: bool = False,
    ) -> None:
        super().__init__(artifacts_path, accelerator_options, options, enable_remote_services)
        if self.layout_predictor._device.type == "cpu" and options.model_spec == DOCLING_LAYOUT_HERON:
            self.layout_predictor._model.to(memory_format=torch.channels_last)


os.environ.setdefault("DOCLING_SERVE_DEFAULT_LAYOUT_KIND", CpuLayoutOptions.kind)
os.environ.setdefault("DOCLING_SERVE_DEFAULT_LAYOUT_PRESET", CpuLayoutOptions.kind)

from docling_serve.settings import docling_serve_settings

get_layout_factory(allow_external_plugins=docling_serve_settings.allow_external_plugins).register(
    CpuLayout, plugin_name="docpin", plugin_module_name=__name__,
)

if __name__ == "__main__":
    from docling_serve.__main__ import main

    main()
