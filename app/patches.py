"""Patches for compatibility issues caused by torch/torchvision version mismatch.

torch 2.12.0+cpu (nightly) is incompatible with the installed torchvision:
  torchvision._meta_registrations fails with "operator torchvision::nms does not exist"
  → transformers.modeling_utils fails to import
  → transformers.integrations.CodeCarbonCallback can't be resolved
  → sentence_transformers.model_card crashes on import
  → sentence_transformers is completely broken

Fix: inject stub classes into the relevant modules' __dict__ BEFORE
sentence_transformers is imported, so the lazy loaders never trigger the
broken import chain.
"""

import sys


def patch_transformers_integrations():
    """Inject stubs into transformers.integrations so sentence_transformers
    can import CodeCarbonCallback without triggering the torchvision chain."""
    try:
        import importlib
        ti = importlib.import_module("transformers.integrations")
        for name in ("CodeCarbonCallback",):
            if name not in ti.__dict__:
                class _Stub:
                    def __init__(self, *args, **kwargs):
                        pass
                _Stub.__name__ = name
                ti.__dict__[name] = _Stub
    except Exception:
        pass


def patch_sentence_transformers_trainer():
    """Stub sentence_transformers.trainer and training_args before they are imported.

    sentence_transformers/__init__.py imports:
      - SentenceTransformerTrainer from .trainer
      - SentenceTransformerTrainingArguments from .training_args
    Both modules do deep imports from transformers (Trainer, TrainingArguments,
    etc.) which trigger the broken torch/torchvision import chain.
    This app only uses SentenceTransformer.encode(), so stubbing these is safe.
    """
    import sys
    import types

    class _Stub:
        def __init__(self, *args, **kwargs):
            pass

    for mod_name, attrs in (
        ("sentence_transformers.trainer", ["SentenceTransformerTrainer", "ModelCardCallback"]),
        ("sentence_transformers.training_args", [
            "SentenceTransformerTrainingArguments", "BatchSamplers", "MultiDatasetBatchSamplers",
        ]),
    ):
        if mod_name not in sys.modules:
            stub = types.ModuleType(mod_name)
            for attr in attrs:
                cls = type(attr, (_Stub,), {})
                setattr(stub, attr, cls)
            sys.modules[mod_name] = stub


def patch_codecarbon():
    """Add CodeCarbonCallback stub to codecarbon module if it doesn't exist."""
    try:
        import codecarbon
        if not hasattr(codecarbon, "CodeCarbonCallback"):
            class CodeCarbonCallback:
                def __init__(self, *args, **kwargs):
                    pass

                def __call__(self, *args, **kwargs):
                    pass

            codecarbon.CodeCarbonCallback = CodeCarbonCallback
    except ImportError:
        pass


def apply_all_patches():
    patch_sentence_transformers_trainer()
    patch_transformers_integrations()
    patch_codecarbon()


apply_all_patches()
