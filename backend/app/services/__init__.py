from __future__ import annotations

from importlib import import_module


__all__ = [
    "AccountWarmupEngine",
    "WarmupConfig",
    "AIEngineError",
    "AmapPOIService",
    "DispatchRuleStore",
    "FissionCopilot",
    "FissionEngine",
    "HyperFramesRenderer",
    "HyperFramesRendererError",
    "IntentAnalyzer",
    "LeadCatcher",
    "LeadMonitor",
    "LLMConfigurationError",
    "LLMService",
    "POIServiceConfigurationError",
    "POIServiceError",
    "SmartVideoEditor",
    "TaskScheduler",
    "VoiceRenderResult",
    "VoiceRenderService",
    "VideoObfuscationError",
    "VideoObfuscator",
    "dispatch_rule_store",
]

_EXPORT_MAP = {
    "AccountWarmupEngine": ("app.services.account_warmup", "AccountWarmupEngine"),
    "WarmupConfig": ("app.services.account_warmup", "WarmupConfig"),
    "AIEngineError": ("app.services.llm_service", "AIEngineError"),
    "AmapPOIService": ("app.services.poi_service", "AmapPOIService"),
    "DispatchRuleStore": ("app.services.dispatch_rules", "DispatchRuleStore"),
    "FissionCopilot": ("app.services.fission_copilot", "FissionCopilot"),
    "FissionEngine": ("app.services.fission_engine", "FissionEngine"),
    "HyperFramesRenderer": ("app.services.hyperframes_renderer", "HyperFramesRenderer"),
    "HyperFramesRendererError": ("app.services.hyperframes_renderer", "HyperFramesRendererError"),
    "IntentAnalyzer": ("app.services.scrm_engine", "IntentAnalyzer"),
    "LeadCatcher": ("app.services.scrm_engine", "LeadCatcher"),
    "LeadMonitor": ("app.services.lead_monitor", "LeadMonitor"),
    "LLMConfigurationError": ("app.services.llm_service", "LLMConfigurationError"),
    "LLMService": ("app.services.llm_service", "LLMService"),
    "POIServiceConfigurationError": ("app.services.poi_service", "POIServiceConfigurationError"),
    "POIServiceError": ("app.services.poi_service", "POIServiceError"),
    "SmartVideoEditor": ("app.services.smart_video_editor", "SmartVideoEditor"),
    "TaskScheduler": ("app.services.scheduler", "TaskScheduler"),
    "VoiceRenderResult": ("app.services.voice_render_service", "VoiceRenderResult"),
    "VoiceRenderService": ("app.services.voice_render_service", "VoiceRenderService"),
    "VideoObfuscationError": ("app.services.video_engine", "VideoObfuscationError"),
    "VideoObfuscator": ("app.services.video_engine", "VideoObfuscator"),
    "dispatch_rule_store": ("app.services.dispatch_rules", "dispatch_rule_store"),
}


def __getattr__(name: str):
    if name not in _EXPORT_MAP:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = _EXPORT_MAP[name]
    module = import_module(module_name)
    return getattr(module, attr_name)
